"""Temporary loopback MJPEG preview for webcam placement; not a background service."""
from __future__ import annotations

import argparse
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument(
        "--once",
        action="store_true",
        help="stop the temporary server when the first preview client disconnects",
    )
    args = parser.parse_args()

    import cv2

    active = 0
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path != "/stream":
                body = b"""<!doctype html><meta charset=utf-8>
<title>Winston camera preview</title>
<style>body{margin:0;background:#151515;display:grid;place-items:center;min-height:100vh}
img{max-width:100vw;max-height:100vh}p{position:fixed;top:8px;left:12px;color:white;
font:16px sans-serif;background:#0009;padding:8px 12px;border-radius:8px}</style>
<p>Temporary local preview - close this page when framing is ready.</p>
<img src="/stream" alt="USB webcam live preview">"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            nonlocal active
            capture = cv2.VideoCapture(args.camera, cv2.CAP_V4L2)
            if not capture.isOpened():
                self.send_error(503, "Camera unavailable")
                capture.release()
                return
            with lock:
                if active:
                    capture.release()
                    self.send_error(409, "Preview already connected")
                    return
                active = 1
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.end_headers()
            try:
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        break
                    ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if not ok:
                        continue
                    data = encoded.tobytes()
                    self.wfile.write(
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(data)).encode()
                        + b"\r\n\r\n"
                        + data
                        + b"\r\n"
                    )
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                capture.release()
                with lock:
                    active = 0
                if args.once:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
