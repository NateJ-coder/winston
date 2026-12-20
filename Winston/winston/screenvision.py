"""Screen capture and local-only analysis for the signed-in Windows session."""
from __future__ import annotations

import hashlib
import base64
import json
import shutil
import tempfile
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PIL import ImageGrab

from . import ocr, paths


class ScreenAnalysisError(RuntimeError):
    pass


def inspect_screen(*, display=0, foreground=False, language="eng", retain=False,
                   question="", vision_provider_url="") -> dict:
    geometry = None
    window_title = ""
    if foreground:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            raise ScreenAnalysisError("There is no foreground window to analyse")
        geometry = win32gui.GetWindowRect(hwnd)
        window_title = win32gui.GetWindowText(hwnd)
    elif display:
        import win32api
        monitors = list(win32api.EnumDisplayMonitors(None, None))
        if display < 1 or display > len(monitors):
            raise ScreenAnalysisError(f"Display {display} does not exist; {len(monitors)} display(s) available")
        geometry = monitors[display - 1][2]
    stage = Path(tempfile.mkdtemp(prefix="screen-", dir=paths.analysis_dir()))
    image_path = stage / "capture.png"
    try:
        from . import screenoverlay

        with screenoverlay.out_of_sight():  # Winston's activity card is not part of what he sees
            image = ImageGrab.grab(bbox=geometry, all_screens=not display and not foreground)
        image.save(image_path, "PNG")
        sha256 = hashlib.sha256(image_path.read_bytes()).hexdigest()
        vision = None
        vision_error = ""
        provider = local_vision_provider(vision_provider_url)
        if provider and question:
            try:
                vision = vision_analyse(image_path, question, provider)
            except ScreenAnalysisError as exc:
                vision_error = str(exc)
        if not ocr.capability()["available"]:
            return {
                "capture": str(image_path) if retain else None,
                "sha256": sha256,
                "width": image.width,
                "height": image.height,
                "window_title": window_title,
                "text": "",
                "ocr": {"available": False, "reason": "tesseract is not installed"},
                "vision": vision,
                "vision_error": vision_error,
            }
        result = ocr.analyse_image(image_path, language=language, retain=False)
        return {
            "capture": str(image_path) if retain else None,
            "sha256": sha256,
            "width": image.width,
            "height": image.height,
            "window_title": window_title,
            "text": result["text"],
            "ocr": {"available": True, "engine": result["engine"], "chars": result["chars"]},
            "vision": vision,
            "vision_error": vision_error,
        }
    finally:
        if not retain:
            shutil.rmtree(stage)


def local_vision_provider(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ScreenAnalysisError("AI vision must use an explicitly configured loopback provider")
    return url


def vision_analyse(image_path: Path, question: str, url: str) -> dict:
    provider = local_vision_provider(url)
    payload = json.dumps({
        "question": question,
        "image_base64": base64.b64encode(Path(image_path).read_bytes()).decode("ascii"),
        "mime_type": "image/png",
    }).encode("utf-8")
    request = urllib.request.Request(
        provider, data=payload, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.loads(response.read(1_000_001))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ScreenAnalysisError(f"Local AI vision provider failed: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("answer", ""), str):
        raise ScreenAnalysisError("Local AI vision provider returned an invalid response")
    return {"answer": data["answer"], "confidence": data.get("confidence"),
            "provider": "loopback"}


def vision_analyse_bundle(bundle: dict, question: str, url: str) -> dict:
    provider = local_vision_provider(url)
    images = []
    if bundle.get("whole_screen"):
        images.append(("whole_screen", Path(bundle["whole_screen"]["path"])))
    if bundle.get("selection"):
        images.append(("selection", Path(bundle["selection"]["path"])))
    for frame in bundle.get("frames", []):
        images.append((f"frame_{frame['sequence']}", Path(frame["path"])))
    payload = json.dumps({
        "question": question,
        "preload": bundle.get("preload"),
        "images": [
            {
                "name": name,
                "image_base64": base64.b64encode(path.read_bytes()).decode("ascii"),
                "mime_type": "image/png",
            }
            for name, path in images if path.is_file()
        ],
    }).encode("utf-8")
    request = urllib.request.Request(
        provider, data=payload, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.loads(response.read(2_000_001))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ScreenAnalysisError(f"Local AI vision provider failed: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("answer", ""), str):
        raise ScreenAnalysisError("Local AI vision provider returned an invalid response")
    return {
        "answer": data["answer"], "confidence": data.get("confidence"),
        "provider": "loopback", "images": [name for name, _ in images],
    }
