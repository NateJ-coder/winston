"""Private, disposable OCR staging with no network access."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from . import paths


class OcrUnavailable(RuntimeError):
    pass


def _tesseract() -> str | None:
    found = shutil.which("tesseract")
    if found:
        return found
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Tesseract-OCR" / "tesseract.exe",
    ]
    return str(next((p for p in candidates if p.is_file()), "")) or None


def _pdftoppm() -> str | None:
    found = shutil.which("pdftoppm")
    if found:
        return found
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "pdftoppm.exe",
    ]
    return str(next((p for p in candidates if p.is_file()), "")) or None


def capability() -> dict:
    executable = _tesseract()
    return {
        "available": bool(executable),
        "executable": executable,
        "pdf_renderer": _pdftoppm(),
    }


def analyse_document(path: Path, *, language="eng") -> dict:
    source = Path(path)
    renderer = _pdftoppm()
    if source.suffix.casefold() == ".pdf":
        if not renderer:
            raise OcrUnavailable("PDF OCR is unavailable: pdftoppm is not installed")
        stage = Path(tempfile.mkdtemp(prefix="pdf-ocr-", dir=paths.analysis_dir()))
        try:
            prefix = stage / "page"
            proc = subprocess.run(
                [renderer, "-r", "200", "-png", str(source), str(prefix)],
                capture_output=True, text=True, encoding="utf-8", timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode:
                raise OcrUnavailable(f"PDF rendering failed: {proc.stderr.strip() or proc.returncode}")
            pages = sorted(stage.glob("page-*.png"))
            if not pages:
                raise OcrUnavailable("PDF rendering produced no pages")
            results = [analyse_image(page, language=language) for page in pages]
            return {
                "engine": "tesseract",
                "pages": len(results),
                "text": "\n\n".join(item["text"] for item in results),
                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "chars": sum(item["chars"] for item in results),
            }
        finally:
            shutil.rmtree(stage)
    return analyse_image(source, language=language)


def analyse_image(path: Path, *, language="eng", retain=False) -> dict:
    executable = _tesseract()
    if not executable:
        raise OcrUnavailable("Local OCR is unavailable: tesseract is not installed")
    source = Path(path)
    if not source.is_file():
        raise OcrUnavailable(f"File is not available for OCR: {source}")
    stage = Path(tempfile.mkdtemp(prefix="ocr-", dir=paths.analysis_dir()))
    staged = stage / source.name
    try:
        shutil.copyfile(source, staged)
        with Image.open(staged) as image:
            image.verify()
        proc = subprocess.run(
            [executable, str(staged), "stdout", "-l", language],
            capture_output=True, text=True, encoding="utf-8", timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode:
            raise OcrUnavailable(f"Local OCR failed: {proc.stderr.strip() or proc.returncode}")
        text = proc.stdout.strip()
        return {
            "engine": "tesseract",
            "text": text,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "stage_path": str(staged) if retain else None,
            "chars": len(text),
        }
    finally:
        if not retain:
            shutil.rmtree(stage)

