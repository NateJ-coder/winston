#!/usr/bin/env python3
"""Restricted local service for validated, cached voice previews."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import socketserver
import subprocess
import threading
from pathlib import Path

import winston_voice_casting as casting


class VoiceError(Exception):
    pass


def selected_sink(expected_node):
    try:
        result = subprocess.run(
            ["wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VoiceError("The selected audio output is unavailable") from exc
    names = re.findall(r'^\s*\*?\s*node\.name = "([^"]+)"\s*$', result.stdout, re.MULTILINE)
    serials = re.findall(r'^\s*\*?\s*object\.serial = "(\d+)"\s*$', result.stdout, re.MULTILINE)
    if names != [expected_node] or len(serials) != 1:
        raise VoiceError("The selected audio output is not the current default sink")
    return serials[0]


class VoiceRuntime:
    def __init__(self, root, sink_node):
        if not isinstance(sink_node, str) or not sink_node.strip():
            raise ValueError("An exact PipeWire output node is required")
        self.root = Path(root)
        self.sink_node = sink_node
        self._lock = threading.RLock()
        self._processes = None
        self._generation = 0

    def status(self):
        catalog = casting.local_catalog(self.root)
        available = False
        reason = "No verified original voice previews are available"
        if catalog["playable"]:
            try:
                selected_sink(self.sink_node)
            except VoiceError as exc:
                reason = str(exc)
            else:
                available = True
                reason = None
        return {"ok": True, "catalog": catalog["voices"], "preview": available,
                "say": False, "reason": reason, "pending": catalog["pending"]}

    def prepare(self, voice_id):
        casting.cached_preview(self.root, voice_id)
        selected_sink(self.sink_node)
        return {"ok": True}

    def preview(self, voice_id):
        with self._lock:
            generation = self._generation
        clip = casting.cached_preview(self.root, voice_id)
        serial = selected_sink(self.sink_node)
        with self._lock:
            if generation != self._generation:
                raise VoiceError("Voice preview was stopped before playback")
            if self._processes is not None:
                raise VoiceError("Another voice preview is still active")
            try:
                decoder = subprocess.Popen(
                    ["ffmpeg", "-v", "error", "-i", str(clip), "-f", "s16le",
                     "-ac", "1", "-ar", "16000", "pipe:1"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                raise VoiceError("The local preview decoder is unavailable") from exc
            self._processes = (decoder,)
            try:
                player = subprocess.Popen(
                    ["pw-play", "--target", serial, "--raw", "--format", "s16",
                     "--rate", "16000", "--channels", "1", "-"],
                    stdin=decoder.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError as exc:
                decoder.stdout.close()
                self.stop(expected=(decoder,))
                raise VoiceError("The local preview player is unavailable") from exc
            decoder.stdout.close()
            self._processes = (decoder, player)
        try:
            try:
                player_code = player.wait(timeout=60)
                decoder_code = decoder.wait(timeout=5)
            except subprocess.TimeoutExpired as exc:
                self.stop(expected=(decoder, player))
                raise VoiceError("The voice preview did not finish in time") from exc
            if player_code != 0 or decoder_code != 0:
                raise VoiceError("The voice preview stopped or could not play on the selected output")
            return {"ok": True}
        finally:
            with self._lock:
                if self._processes == (decoder, player) and player.poll() is not None and decoder.poll() is not None:
                    self._processes = None

    def stop(self, expected=None):
        with self._lock:
            processes = self._processes
            if expected is not None and processes != expected:
                return {"ok": True}
            self._generation += 1
            if processes is None:
                return {"ok": True}
            for process in reversed(processes):
                if process.poll() is None:
                    process.terminate()
            for process in reversed(processes):
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired as exc:
                    raise VoiceError("Preview is still stopping; audio output remains busy") from exc
            if self._processes == processes:
                self._processes = None
            return {"ok": True}

    def handle(self, request):
        if not isinstance(request, dict):
            raise VoiceError("Voice request must be an object")
        operation = request.get("op")
        if operation == "status" and set(request) == {"op"}:
            return self.status()
        if operation == "stop" and set(request) == {"op"}:
            return self.stop()
        if operation in ("prepare", "preview") and set(request) == {"op", "voice"}:
            voice_id = request["voice"]
            if not isinstance(voice_id, str) or not voice_id or len(voice_id) > 160:
                raise VoiceError("A verified voice ID is required")
            return self.prepare(voice_id) if operation == "prepare" else self.preview(voice_id)
        raise VoiceError("Unsupported voice operation")


class VoiceHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(65)
        try:
            line = self.rfile.readline(4097)
            if len(line) > 4096 or not line.endswith(b"\n"):
                raise VoiceError("Invalid voice request")
            request = json.loads(line)
            response = self.server.runtime.handle(request)
        except (ValueError, OSError, VoiceError) as exc:
            response = {"ok": False, "error": str(exc)}
        self.wfile.write((json.dumps(response) + "\n").encode("utf-8"))


class VoiceServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    address_family = getattr(socket, "AF_UNIX", None)
    daemon_threads = True

    def __init__(self, socket_path, runtime):
        if self.address_family is None:
            raise RuntimeError("Unix sockets are unavailable on this system")
        self.runtime = runtime
        super().__init__(str(socket_path), VoiceHandler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--catalog-root", type=Path, required=True)
    parser.add_argument("--sink-node", required=True)
    args = parser.parse_args()
    if args.socket.parent.stat().st_mode & 0o007:
        raise SystemExit("Voice socket directory must not be accessible to other users")
    runtime = VoiceRuntime(args.catalog_root, args.sink_node)
    with VoiceServer(args.socket, runtime) as server:
        os.chmod(args.socket, 0o660)
        inode = args.socket.stat().st_ino
        previous_handler = signal.getsignal(signal.SIGTERM)

        def terminate(_signal, _frame):
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, terminate)
        try:
            server.serve_forever()
        finally:
            try:
                runtime.stop()
                if args.socket.exists() and args.socket.stat().st_ino == inode:
                    args.socket.unlink()
            finally:
                signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":
    main()
