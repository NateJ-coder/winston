"""Windows capture-device selection and short, explicitly started input sessions."""
from __future__ import annotations

import logging
import queue
import threading
import time

import numpy as np
import pythoncom
import sounddevice as sd
from pycaw.utils import AudioUtilities

log = logging.getLogger("winston")


MODE_FOLLOW = "follow"
MODE_PINNED = "pinned"


def _capture_endpoints():
    pythoncom.CoInitialize()
    try:
        devices = [_device_from_wrapper(device) for device in AudioUtilities.GetAllDevices(1, 1)]
        default_id = str(AudioUtilities.GetMicrophone().GetId() or "")
        default = next((device for device in devices if device["id"] == default_id), {
            "id": default_id, "name": "Windows default input",
        })
        return default, devices
    finally:
        pythoncom.CoUninitialize()


def _device_from_wrapper(device):
    return {
        "id": str(getattr(device, "id", "") or ""),
        "name": str(getattr(device, "FriendlyName", "") or "Microphone"),
    }


def devices():
    """List active capture endpoints by stable Windows ID, plus their executable WASAPI index."""
    try:
        default, endpoints = _capture_endpoints()
    except Exception:
        endpoints = []
        default = {"id": "", "name": ""}
    try:
        queried = sd.query_devices()
        wasapi = sd.query_hostapis(sd.default.hostapi)["name"] == "Windows WASAPI"
    except Exception:
        queried = []
        wasapi = False
    if not wasapi:
        try:
            wasapi_index = next(
                index for index, host in enumerate(sd.query_hostapis())
                if host["name"] == "Windows WASAPI"
            )
        except (StopIteration, Exception):
            wasapi_index = None
    else:
        wasapi_index = sd.default.hostapi
    candidates = []
    if wasapi_index is not None:
        for item in queried:
            if item["hostapi"] == wasapi_index and int(item["max_input_channels"]) > 0:
                candidates.append(item)
    same_name_counts = {}
    used_indexes = set()
    result = []
    for endpoint in endpoints:
        name = endpoint["name"]
        occurrence = same_name_counts.get(name, 0)
        same_name_counts[name] = occurrence + 1
        matching = [item for item in candidates if item["name"] == name]
        stream_device = matching[occurrence] if occurrence < len(matching) else None
        result.append({
            **endpoint,
            "stream_index": int(stream_device["index"]) if stream_device else None,
            "channels": int(stream_device["max_input_channels"]) if stream_device else 0,
            "default": endpoint["id"] == default.get("id"),
            "duplicated_name": sum(x["name"] == name for x in endpoints) > 1,
        })
        if stream_device:
            used_indexes.add(int(stream_device["index"]))
    return result


def device_by_id(endpoint_id, listed=None):
    listed = listed if listed is not None else devices()
    return next((item for item in listed if item["id"] == endpoint_id), None)


class CaptureError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Audio:
    """Own the only active Winston input stream and apply one routing preference."""

    def __init__(self, cfg, event=None):
        self.cfg = cfg
        self.event = event or (lambda *_: None)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._state = {
            "active": False,
            "purpose": "",
            "capturing": False,
            "mode": MODE_FOLLOW,
            "configured_device": None,
            "device_id": "",
            "device_name": "",
            "level": 0.0,
            "peak": 0.0,
            "state": "idle",
            "reason": "No microphone capture is running.",
            "interrupted": False,
            "waiting": False,
            "samples": 0,
            "started_at": None,
        }

    def _preference(self):
        mode = self.cfg.get("audio_input_mode", MODE_FOLLOW)
        if mode not in (MODE_FOLLOW, MODE_PINNED):
            mode = MODE_FOLLOW
        return {
            "mode": mode,
            "device_id": str(self.cfg.get("audio_input_device_id", "") or ""),
            "device_name": str(self.cfg.get("audio_input_device_name", "") or ""),
        }

    def status(self):
        with self._lock:
            state = dict(self._state)
        preference = self._preference()
        listed = devices()
        selected = device_by_id(preference["device_id"], listed) if preference["mode"] == MODE_PINNED else None
        default = next((item for item in listed if item["default"]), None)
        return {
            **state,
            "mode": preference["mode"],
            "configured_device": {
                "id": preference["device_id"],
                "name": preference["device_name"],
                "available": bool(selected),
            } if preference["mode"] == MODE_PINNED else None,
            "default_device": default,
            "devices": listed,
            "role": "Windows System > Sound > Input (main/multimedia default; not the communications default)",
            "listener": {
                "implemented": False,
                "note": "The test meter uses this capture router; conversation listening is not wired in this build.",
            },
        }

    def busy(self):
        with self._lock:
            return bool(self._thread and self._thread.is_alive())

    def configure(self, mode, endpoint_id=""):
        mode = str(mode or MODE_FOLLOW)
        if mode not in (MODE_FOLLOW, MODE_PINNED):
            raise CaptureError("invalid_mode", "Choose Follow Windows input or Use a specific microphone.")
        listed = devices()
        name = ""
        endpoint_id = str(endpoint_id or "")
        if mode == MODE_PINNED:
            endpoint = device_by_id(endpoint_id, listed)
            if not endpoint:
                raise CaptureError(
                    "device_unavailable",
                    "That microphone is no longer available. Wait for it to reconnect or choose another.",
                )
            name = endpoint["name"]
        self.cfg.set("audio_input_mode", mode)
        self.cfg.set("audio_input_device_id", endpoint_id if mode == MODE_PINNED else "")
        self.cfg.set("audio_input_device_name", name)
        self.event(
            f"Microphone set to {'the Windows input default' if mode == MODE_FOLLOW else name}",
        )
        return self.status()

    def start(self, purpose="mic_test", frames=None):
        purpose = str(purpose or "capture")
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise CaptureError("already_active", "A microphone session is already active. Stop it first.")
            self._stop.clear()
            self._state.update({
                "active": True, "purpose": purpose, "capturing": False, "level": 0.0,
                "peak": 0.0, "samples": 0, "started_at": time.time(),
                "state": "starting", "reason": "Opening the selected Windows microphone.",
                "interrupted": False, "waiting": False,
            })
            self._thread = threading.Thread(
                target=self._run, args=(purpose, frames), name="winston-audio-input", daemon=True,
            )
            self._thread.start()
        self.event(f"Explicit {purpose.replace('_', ' ')} capture started")
        return self.status()

    def stop(self, reason="Stopped by the user"):
        with self._lock:
            thread = self._thread
            self._stop.set()
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2)
        with self._lock:
            if thread and thread.is_alive():
                self._state.update(
                    active=True, state="stopping",
                    reason="Microphone capture is still stopping. Please wait before starting another session.",
                )
                raise CaptureError("stop_timeout", self._state["reason"])
            self._state.update({
                "active": False, "capturing": False, "state": "idle", "reason": reason,
                "waiting": False,
            })
        self.event("Microphone capture stopped")
        return self.status()

    def shutdown(self):
        return self.stop("Winston stopped")

    def _resolve(self):
        preference = self._preference()
        listed = devices()
        endpoint = (
            device_by_id(preference["device_id"], listed)
            if preference["mode"] == MODE_PINNED
            else next((item for item in listed if item["default"]), None)
        )
        if not endpoint:
            if preference["mode"] == MODE_PINNED:
                raise CaptureError(
                    "device_missing",
                    f"{preference['device_name'] or 'The pinned microphone'} is missing. Waiting for it to reconnect.",
                )
            raise CaptureError("no_input", "Windows reports no available input device. Choose one in Windows Sound settings.")
        if endpoint["stream_index"] is None:
            raise CaptureError(
                "device_unavailable",
                f"{endpoint['name']} is available to Windows but cannot be opened for capture.",
            )
        return endpoint

    def _report(self, **values):
        with self._lock:
            self._state.update(values)

    @staticmethod
    def _capture_error(exc):
        text = str(exc).lower()
        if "access" in text or "permission" in text:
            return "privacy_denied", "Windows microphone permission is denied. Allow desktop apps to use the microphone, then retry."
        if "busy" in text or "exclusive" in text or "in use" in text:
            return "device_busy", "This microphone is busy. Close the app using it, then retry."
        if "unavailable" in text or "invalid device" in text:
            return "device_unavailable", "The selected microphone became unavailable."
        return "capture_failed", f"Could not capture from the selected microphone: {type(exc).__name__}."

    def _run(self, purpose, frames):
        pythoncom.CoInitialize()
        current_id = ""
        try:
            while not self._stop.is_set():
                try:
                    endpoint = self._resolve()
                    current_id = endpoint["id"]
                    self._report(
                        capturing=True, state="listening", device_id=current_id,
                        device_name=endpoint["name"], reason=f"Capturing from {endpoint['name']}.",
                        waiting=False, interrupted=False,
                    )
                    self._consume(endpoint, purpose, frames)
                except CaptureError as exc:
                    waiting = exc.code == "device_missing"
                    self._report(
                        capturing=False, state="waiting" if waiting else "error",
                        reason=str(exc), waiting=waiting, interrupted=bool(current_id),
                    )
                    if waiting:
                        self._stop.wait(1)
                        continue
                    break
                except Exception as exc:
                    log.exception("Windows microphone capture failed")
                    code, reason = self._capture_error(exc)
                    waiting = code in ("device_unavailable", "capture_failed") and self._preference()["mode"] == MODE_PINNED
                    self._report(
                        capturing=False, state="waiting" if waiting else "error",
                        reason=reason, waiting=waiting, interrupted=True,
                    )
                    if waiting:
                        self._stop.wait(1)
                        continue
                    break
        finally:
            pythoncom.CoUninitialize()
            with self._lock:
                if not self._stop.is_set() and self._state["state"] == "listening":
                    self._state.update(state="idle", capturing=False, reason="Capture ended.")
                self._state["active"] = False

    def _consume(self, endpoint, purpose, frames):
        samplerate = 48000
        blocksize = 2400
        audio_queue = queue.Queue(maxsize=4)

        def callback(data, count, timing, status):
            del count, timing
            if status:
                self._report(reason=f"Microphone stream reported: {status}")
            try:
                audio_queue.put_nowait(np.array(data, copy=True))
            except queue.Full:
                pass

        with sd.InputStream(
            device=endpoint["stream_index"], samplerate=samplerate, channels=1,
            dtype="float32", blocksize=blocksize, callback=callback,
        ):
            while not self._stop.is_set():
                try:
                    chunk = audio_queue.get(timeout=0.25)
                except queue.Empty:
                    chunk = None
                if chunk is not None:
                    level = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
                    peak = float(np.max(np.abs(chunk))) if chunk.size else 0.0
                    with self._lock:
                        self._state["level"] = round(min(1.0, level * 5), 4)
                        self._state["peak"] = round(min(1.0, peak), 4)
                        self._state["samples"] += len(chunk)
                    if frames is not None:
                        frames(chunk, {"purpose": purpose, "device_id": endpoint["id"]})
                if self._preference()["mode"] == MODE_FOLLOW:
                    default = _capture_endpoints()[0]["id"]
                    if default and default != endpoint["id"]:
                        self._report(
                            state="retrying", reason="Windows changed the input default; reopening capture.",
                            interrupted=True, capturing=False,
                        )
                        self.event("Microphone input changed; capture interrupted and is reopening")
                        return
