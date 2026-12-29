"""A pretend camera for the face-step tests. What it sees is written in <root>/scene.json, which a test may change while it runs:
{"faces": 1, "alike": 1.0}. It keeps no picture; what it "saves" is a small JSON file where the real template would go."""
import base64
import json
from pathlib import Path

JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABQODxIPDRQSEBIXFRQYHjIhHhwcHj0sLiQySUBMS0dARkVQWnNiUFVtVkVGZIhlbXd7gYKBTmCNl4x9lnN+gXz/2wBDARUXFx4aHjshITt8U0ZTfHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHx8fHz/wAARCAAYACADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCtRRRWpkFFFFABRRRQAUUUUAf/2Q==")
BOX = [0.3, 0.25, 0.4, 0.45]


class Engine:
    def __init__(self, root, profile):
        self.root, self.profile, self.n = Path(root), profile, 0

    def scene(self):
        try:
            return json.loads((self.root / "scene.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"faces": 1}

    def read(self):
        if self.scene().get("unplugged"):
            return None
        self.n += 1
        return self.n

    def faces(self, frame):
        return [list(BOX) for _ in range(int(self.scene().get("faces", 1)))]

    def feature(self, frame, face):
        alike = float(self.scene().get("alike", 1.0))          # 1.0: the same face as before; 0.0: nothing like it
        return [alike, (1 - alike * alike) ** 0.5, 0.0, 0.0]

    def jpeg(self, frame):
        return JPEG

    def save(self, template):
        private = self.root / "private"
        private.mkdir(exist_ok=True)
        (private / f"{self.profile}.npy").write_text(json.dumps({"template": template}), encoding="utf-8")
        (private / "camera-consent.json").write_text(json.dumps({"enabled": True, "version": 1}), encoding="utf-8")

    def close(self):
        (self.root / "closed").write_text("released", encoding="utf-8")


def make(root, profile):
    if (Path(root) / "no-camera").exists():
        raise OSError("Could not open capture device /dev/video0")
    return Engine(root, profile)
