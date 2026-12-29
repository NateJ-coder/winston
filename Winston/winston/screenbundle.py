"""Private, short-lived screen-analysis bundles."""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import uuid
from pathlib import Path

from PIL import ImageChops, ImageGrab

from . import paths

MAX_BUNDLE_AGE = 15 * 60
LATEST = "latest-selection.json"
CLEAR = "#010203"


class SelectionCancelled(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _delete_later():
    """Pictures of his screen go when their time is up, not only when the next one is taken."""
    timer = threading.Timer(MAX_BUNDLE_AGE + 60, cleanup_expired)
    timer.daemon = True
    timer.start()


def cleanup_expired() -> int:
    root = paths.analysis_dir() / "bundles"
    if not root.exists():
        return 0
    removed = 0
    for bundle in root.iterdir():
        if bundle.is_dir() and time.time() - bundle.stat().st_mtime > MAX_BUNDLE_AGE:
            shutil.rmtree(bundle, ignore_errors=True)
            removed += 1
    return removed


def select_rectangle() -> dict:
    import tkinter as tk
    from .screencoord import virtual_bounds

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    root.overrideredirect(True)
    root.configure(cursor="crosshair", bg="#14232d")  # Winston's night blue, dimmed
    root.attributes("-alpha", 0.4)
    root.attributes("-transparentcolor", CLEAR)   # inside the box he drags, the screen shows undimmed
    start = None
    rect = None
    result = {}
    virtual = virtual_bounds()
    screen_left, screen_top = virtual.left, virtual.top
    width, height = virtual.width, virtual.height
    root.geometry(f"{width}x{height}+{screen_left}+{screen_top}")
    canvas = tk.Canvas(root, bg="#14232d", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)

    def down(event):
        nonlocal start, rect
        start = (event.x_root, event.y_root)
        rect = canvas.create_rectangle(event.x, event.y, event.x, event.y,
                                       outline="#f8c487", fill=CLEAR, width=3)  # amber, so the box shows on light and dark pages

    def move(event):
        if start and rect:
            canvas.coords(rect, start[0] - screen_left, start[1] - screen_top,
                          event.x_root - screen_left, event.y_root - screen_top)

    def up(event):
        if not start:
            return
        left, top = min(start[0], event.x_root), min(start[1], event.y_root)
        right, bottom = max(start[0], event.x_root), max(start[1], event.y_root)
        result["bounds"] = [left, top, right, bottom]
        root.destroy()

    def cancel(_event=None):
        result["cancelled"] = True
        root.destroy()

    canvas.bind("<ButtonPress-1>", down)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<ButtonRelease-1>", up)
    root.bind("<Escape>", cancel)
    root.after(30_000, cancel)
    root.deiconify()
    root.focus_force()
    root.mainloop()
    return result


def create_selection_bundle(bounds: list[int]) -> dict:
    cleanup_expired()
    if len(bounds) != 4:
        raise ValueError("A four-number screen rectangle is required")
    left, top, right, bottom = map(int, bounds)
    if right - left < 24 or bottom - top < 24:
        raise SelectionCancelled("The selected area is too small")
    root = paths.analysis_dir() / "bundles"
    root.mkdir(parents=True, exist_ok=True)
    folder = root / f"selection-{uuid.uuid4().hex[:12]}"
    folder.mkdir()
    from .screencoord import virtual_bounds

    virtual = virtual_bounds()
    whole = ImageGrab.grab(all_screens=True)
    scale_x = whole.width / max(1, virtual.width)
    scale_y = whole.height / max(1, virtual.height)
    physical_bounds = [
        round(left * scale_x), round(top * scale_y),
        round(right * scale_x), round(bottom * scale_y),
    ]
    crop_box = (
        max(0, round((left - virtual.left) * scale_x)),
        max(0, round((top - virtual.top) * scale_y)),
        min(whole.width, round((right - virtual.left) * scale_x)),
        min(whole.height, round((bottom - virtual.top) * scale_y)),
    )
    if crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
        shutil.rmtree(folder)
        raise SelectionCancelled("The selected area is outside the captured display")
    crop = whole.crop(crop_box)
    _delete_later()
    whole_path, crop_path = folder / "whole-screen.png", folder / "selection.png"
    whole.save(whole_path, "PNG", optimize=True)
    crop.save(crop_path, "PNG", optimize=True)
    metadata = {
        "kind": "screen_selection",
        "created": time.time(),
        "expires": time.time() + MAX_BUNDLE_AGE,
        "bounds": [left, top, right, bottom],
        "physical_bounds": physical_bounds,
        "display_scale": {"x": scale_x, "y": scale_y},
        "whole_screen": {
            "path": str(whole_path), "width": whole.width, "height": whole.height,
            "sha256": _sha256(whole_path),
        },
        "selection": {
            "path": str(crop_path), "width": crop.width, "height": crop.height,
            "sha256": _sha256(crop_path),
        },
    }
    (folder / "bundle.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    latest = paths.analysis_dir() / LATEST
    latest.write_text(json.dumps({"path": str(folder), "created": metadata["created"]}), encoding="utf-8")
    return metadata


def preload_selection(metadata: dict) -> dict:
    from . import ocr

    folder = Path(metadata["whole_screen"]["path"]).parent
    updated = dict(metadata)
    preload = {"ocr_available": ocr.capability()["available"], "items": []}
    for key in ("whole_screen", "selection"):
        image = Path(metadata[key]["path"])
        item = {"view": key}
        try:
            parsed = ocr.analyse_image(image)
            item.update(text=parsed["text"], chars=parsed["chars"], engine=parsed["engine"])
        except ocr.OcrUnavailable as exc:
            item.update(text="", error=str(exc))
        preload["items"].append(item)
    updated["preload"] = preload
    (folder / "bundle.json").write_text(json.dumps(updated, indent=2), encoding="utf-8")
    (paths.analysis_dir() / LATEST).write_text(
        json.dumps({"path": str(folder), "created": updated["created"]}), encoding="utf-8"
    )
    return updated


def watch_frames(*, duration=10, interval=1.0, stop=None) -> dict:
    """Take a picture each time the screen changes. `stop` (an Event) ends it early."""
    duration = max(1, min(float(duration), 30))
    interval = max(0.5, min(float(interval), 5), duration / 12)
    cleanup_expired()
    root = paths.analysis_dir() / "bundles"
    root.mkdir(parents=True, exist_ok=True)
    folder = root / f"watch-{uuid.uuid4().hex[:12]}"
    folder.mkdir()
    _delete_later()
    frames = []
    previous = None
    deadline = time.time() + duration
    while time.time() < deadline and len(frames) < 12 and not (stop and stop.is_set()):
        image = ImageGrab.grab(all_screens=True)
        changed = previous is None or ImageChops.difference(previous, image).getbbox() is not None
        previous = image.copy()
        if changed:
            target = folder / f"frame-{len(frames) + 1:02d}.png"
            image.save(target, "PNG", optimize=True)
            frames.append({
                "sequence": len(frames) + 1, "at": time.time(), "path": str(target),
                "width": image.width, "height": image.height, "sha256": _sha256(target),
            })
        pause = max(0, min(interval, deadline - time.time()))
        stop.wait(pause) if stop else time.sleep(pause)
    metadata = {
        "kind": "screen_watch", "created": time.time(), "expires": time.time() + MAX_BUNDLE_AGE,
        "duration": duration, "interval": interval, "frames": frames,
    }
    (folder / "bundle.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (paths.analysis_dir() / LATEST).write_text(
        json.dumps({"path": str(folder), "created": metadata["created"]}), encoding="utf-8"
    )
    return metadata


def forget(metadata: dict):
    """Delete the pictures at once, as when he stops Winston partway."""
    for frame in metadata.get("frames", [])[:1]:
        shutil.rmtree(Path(frame["path"]).parent, ignore_errors=True)
    (paths.analysis_dir() / LATEST).unlink(missing_ok=True)


def preload_watch(metadata: dict) -> dict:
    from . import ocr

    folder = Path(metadata["frames"][0]["path"]).parent if metadata.get("frames") else None
    updated = dict(metadata)
    items = []
    for frame in metadata.get("frames", []):
        parsed = ocr.analyse_image(Path(frame["path"]))
        items.append({
            "view": f"frame_{frame['sequence']}", "text": parsed["text"],
            "chars": parsed["chars"], "engine": parsed["engine"],
        })
    updated["preload"] = {"ocr_available": ocr.capability()["available"], "items": items}
    if folder:
        (folder / "bundle.json").write_text(json.dumps(updated, indent=2), encoding="utf-8")
    return updated


def latest() -> dict | None:
    pointer = paths.analysis_dir() / LATEST
    if not pointer.exists():
        return None
    try:
        location = json.loads(pointer.read_text(encoding="utf-8"))
        bundle = json.loads((Path(location["path"]) / "bundle.json").read_text(encoding="utf-8"))
        if bundle.get("expires", 0) < time.time():
            shutil.rmtree(location["path"], ignore_errors=True)
            pointer.unlink(missing_ok=True)
            return None
        return bundle
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None
