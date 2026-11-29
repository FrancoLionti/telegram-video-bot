"""Workers efímeros para Peti_services.

Cada invocación ejecuta una única tarea pesada (descarga yt-dlp, conversión FFmpeg,
generación de QR en 300 DPI o subida a Google Drive) en un proceso independiente
que finaliza al terminar y devuelve toda la RAM al sistema operativo.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from dotenv import load_dotenv

DOWNLOADS_DIR = Path(tempfile.gettempdir()) / "tg_video_bot"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _emit(payload: dict, exit_code: int = 0) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return exit_code


def _handle_audio_url(args: argparse.Namespace) -> int:
    import yt_dlp

    work_dir = Path(args.work_dir) if args.work_dir else (DOWNLOADS_DIR / f"job_{uuid.uuid4().hex[:10]}")
    work_dir.mkdir(parents=True, exist_ok=True)

    ydl_opts = {
        "format": "bestaudio/best",
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "outtmpl": str(work_dir / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "no_check_certificate": True,
        "ignore_errors": True,
        "geo_bypass": True,
        "geo_bypass_country": "US",
        "extractor_retries": 3,
        "fragment_retries": 3,
        "js_runtimes": {"node": {}},
        "user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "extractor_args": {
            "youtube": {"remote_components": ["ejs:github"]},
            "tiktok": {"api_hostname": ["m.tiktok.com"]},
            "instagram": {"check_logged_in": ["basic"]},
        },
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(args.url, download=True)
        if not info:
            raise RuntimeError("No se pudo extraer información del video")
        base = ydl.prepare_filename(info).rsplit(".", 1)[0]
        mp3_path = Path(base + ".mp3")
        if not mp3_path.exists():
            matches = list(work_dir.glob("*.mp3"))
            if not matches:
                raise RuntimeError("No se encontró el archivo de audio generado")
            mp3_path = matches[0]
        title = info.get("title") or mp3_path.stem

    return _emit({"ok": True, "path": str(mp3_path), "title": str(title), "work_dir": str(work_dir)})


def _handle_audio_file(args: argparse.Namespace) -> int:
    input_path = Path(args.input_path)
    output_path = Path(args.output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        ["ffmpeg", "-i", str(input_path), "-vn", "-acodec", "libmp3lame", "-ab", "192k", str(output_path), "-y"],
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=NO_WINDOW_FLAGS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg error: {result.stderr[:200]}")

    return _emit({"ok": True, "path": str(output_path), "title": output_path.stem})


def _handle_qr_text(args: argparse.Namespace) -> int:
    from qr_service import generate_qr_file, is_google_drive_url, resolve_drive_qr_target

    payload = args.content.strip()
    viewer_url = None
    is_direct_image = False
    warning = None
    qr_payload = payload

    if args.check_drive and is_google_drive_url(payload):
        res = resolve_drive_qr_target(payload, check_public=True)
        qr_payload = res.qr_url
        viewer_url = res.viewer_url
        is_direct_image = res.is_direct_image
        warning = res.access_warning

    out_path = Path(args.output_path) if args.output_path else (DOWNLOADS_DIR / f"qr_{uuid.uuid4().hex[:10]}.png")
    _, size = generate_qr_file(qr_payload, out_path)

    return _emit({
        "ok": True,
        "png_path": str(out_path),
        "width": size[0],
        "height": size[1],
        "qr_url": qr_payload,
        "viewer_url": viewer_url,
        "is_direct_image": is_direct_image,
        "warning": warning,
    })


def _handle_qr_upload(args: argparse.Namespace) -> int:
    from drive_service import DriveAuthError, DriveNotConfiguredError, upload_file_for_qr
    from qr_service import generate_qr_file

    try:
        upload = upload_file_for_qr(
            local_path=Path(args.local_path),
            filename=args.filename or None,
            mime_type=args.mime_type or None,
        )
    except DriveNotConfiguredError as exc:
        return _emit({"ok": False, "error_type": "drive_not_configured", "error": str(exc)}, exit_code=2)
    except DriveAuthError as exc:
        return _emit({"ok": False, "error_type": "drive_auth", "error": str(exc)}, exit_code=2)

    out_path = Path(args.output_path) if args.output_path else (DOWNLOADS_DIR / f"qr_{uuid.uuid4().hex[:10]}.png")
    _, size = generate_qr_file(upload.qr_url, out_path)

    return _emit({
        "ok": True,
        "png_path": str(out_path),
        "width": size[0],
        "height": size[1],
        "qr_url": upload.qr_url,
        "viewer_url": upload.viewer_url,
        "is_direct_image": upload.is_direct_image,
        "filename": upload.filename,
    })


def main() -> int:
    load_dotenv()

    parser = argparse.ArgumentParser(description="Peti_services ephemeral task worker")
    sub = parser.add_subparsers(dest="task", required=True)

    p_url = sub.add_parser("audio-url")
    p_url.add_argument("url")
    p_url.add_argument("--work-dir", default="")

    p_file = sub.add_parser("audio-file")
    p_file.add_argument("input_path")
    p_file.add_argument("output_path")

    p_qr = sub.add_parser("qr-text")
    p_qr.add_argument("content")
    p_qr.add_argument("--check-drive", action="store_true")
    p_qr.add_argument("--output-path", default="")

    p_up = sub.add_parser("qr-upload")
    p_up.add_argument("local_path")
    p_up.add_argument("--filename", default="")
    p_up.add_argument("--mime-type", default="")
    p_up.add_argument("--output-path", default="")

    args = parser.parse_args()

    try:
        if args.task == "audio-url":
            return _handle_audio_url(args)
        if args.task == "audio-file":
            return _handle_audio_file(args)
        if args.task == "qr-text":
            return _handle_qr_text(args)
        if args.task == "qr-upload":
            return _handle_qr_upload(args)
        return _emit({"ok": False, "error_type": "invalid_task", "error": f"Tarea desconocida: {args.task}"}, exit_code=1)
    except Exception as exc:
        return _emit({"ok": False, "error_type": type(exc).__name__, "error": str(exc)}, exit_code=1)


if __name__ == "__main__":
    sys.exit(main())

