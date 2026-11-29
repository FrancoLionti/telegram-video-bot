"""Dispatcher ultra-liviano en standby para Peti_services.

Mantiene una única conexión long-polling con Telegram consumiendo mínimos recursos
y delega cada tarea pesada (yt-dlp, FFmpeg, QR 300 DPI, subida a Google Drive)
a un subproceso efímero (`task_worker.py`) que libera toda su RAM al terminar.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from telegram import InputFile, Message, Update
from telegram.error import BadRequest
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

BASE_DIR = Path(__file__).resolve().parent
WORKER_SCRIPT = BASE_DIR / "task_worker.py"

load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")

logger = logging.getLogger("peti_services.bot")

DOWNLOADS_DIR = Path(tempfile.gettempdir()) / "tg_video_bot"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")

DRIVE_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
    "lh3.googleusercontent.com",
}

_worker_semaphore: asyncio.Semaphore | None = None


def _get_worker_semaphore() -> asyncio.Semaphore:
    global _worker_semaphore
    if _worker_semaphore is None:
        _worker_semaphore = asyncio.Semaphore(3)
    return _worker_semaphore


def _resolve_worker_python() -> str:
    """Devuelve `python.exe` incluso si el proceso padre corre bajo `pythonw.exe`."""
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def is_drive_configured() -> bool:
    """Verifica existencia de token OAuth sin importar librerías pesadas de Google."""
    custom = os.environ.get("GOOGLE_DRIVE_TOKEN_FILE", "").strip()
    token_path = (Path(custom) if Path(custom).is_absolute() else (BASE_DIR / custom)) if custom else (BASE_DIR / "token.json")
    return token_path.exists()


def is_google_drive_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if host not in DRIVE_HOSTS:
        return False
    if host == "lh3.googleusercontent.com":
        return parsed.path.startswith("/d/")
    return True


def sanitize_qr_filename(label: str | None, default: str = "qr") -> str:
    raw = (label or "").strip()
    if raw:
        stem = Path(raw).stem if "." in raw and not raw.startswith("http") else raw
    else:
        stem = default
    cleaned = re.sub(r"[^A-Za-z0-9áéíóúÁÉÍÓÚñÑ_-]+", "_", stem).strip("_")
    if not cleaned:
        cleaned = default
    cleaned = cleaned[:45]
    if not cleaned.lower().startswith("qr_"):
        cleaned = f"QR_{cleaned}"
    return f"{cleaned}.png"


def _strip_qr_prefix(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"^/qr(?:@\w+)?\s*", "", text.strip(), flags=re.IGNORECASE).strip()


def _wants_qr_caption(caption: str | None) -> bool:
    if not caption:
        return False
    return bool(re.match(r"^/qr(?:@\w+)?(?:\s|$)", caption.strip(), flags=re.IGNORECASE))


def _build_upload_filename(label: str | None, fallback_prefix: str, ext: str) -> str:
    ext_clean = ext.lstrip(".").lower() or "bin"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if label:
        safe = re.sub(r"[^A-Za-z0-9áéíóúÁÉÍÓÚñÑ _-]+", "", label).strip()
        safe = re.sub(r"\s+", "_", safe)[:50]
        if safe:
            if not safe.lower().endswith(f".{ext_clean}"):
                return f"{safe}_{stamp}.{ext_clean}"
            return safe
    return f"{fallback_prefix}_{stamp}.{ext_clean}"


async def run_worker(*worker_args: str, timeout: int = 360) -> dict:
    """Lanza un worker efímero de `task_worker.py` sin ventana y devuelve su JSON."""
    cmd = [_resolve_worker_python(), str(WORKER_SCRIPT), *worker_args]

    async with _get_worker_semaphore():
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(BASE_DIR),
            creationflags=NO_WINDOW_FLAGS,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise RuntimeError("La tarea tardó demasiado y fue cancelada.")

    stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_b.decode("utf-8", errors="replace").strip()

    parsed = None
    for line in reversed(stdout_text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                parsed = json.loads(line)
                break
            except json.JSONDecodeError:
                continue

    if parsed is None:
        detail = stderr_text[:250] or stdout_text[:250] or f"código de salida {proc.returncode}"
        raise RuntimeError(f"Error del worker: {detail}")

    return parsed


async def send_qr_from_file(
    target_message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    png_path: Path,
    width: int,
    height: int,
    qr_payload: str,
    label: str | None = None,
    viewer_url: str | None = None,
    is_direct_image: bool = False,
    warning: str | None = None,
):
    """Envía el PNG 300 DPI generado por el worker como vista previa + archivo sin compresión."""
    await context.bot.send_chat_action(chat_id=target_message.chat_id, action="upload_photo")
    filename = sanitize_qr_filename(label)

    lines = ["✅ <b>QR persistente listo</b> (estático, no vence nunca)"]
    if is_direct_image:
        lines.append("🖼️ Abre la imagen directamente en el celular.")
    lines.append(f"🔗 {html.escape(qr_payload)}")
    if viewer_url and viewer_url != qr_payload:
        lines.append(f"📂 Drive: {html.escape(viewer_url)}")
    if warning:
        lines.append(f"\n{html.escape(warning)}")

    caption = "\n".join(lines)
    if len(caption) > 1000:
        caption = caption[:997] + "..."

    with png_path.open("rb") as fh:
        await target_message.reply_photo(
            photo=InputFile(fh, filename=filename),
            caption=caption,
            parse_mode="HTML",
        )

    with png_path.open("rb") as fh:
        await target_message.reply_document(
            document=InputFile(fh, filename=filename),
            caption=f"🖨️ PNG en alta calidad ({width}×{height} px, 300 DPI) listo para imprimir.",
        )


async def upload_media_and_send_qr(
    source_message: Message,
    reply_target: Message,
    context: ContextTypes.DEFAULT_TYPE,
    label_override: str | None = None,
):
    """Descarga adjunto de Telegram y dispara un worker efímero de Drive + QR."""
    status_msg = await reply_target.reply_text("⏳ Subiendo a Google Drive y generando QR...")
    local_path: Path | None = None
    png_path: Path | None = None

    try:
        caption_label = label_override or _strip_qr_prefix(source_message.caption)
        file_id: str
        upload_name: str
        mime_type: str = ""
        qr_label: str | None = caption_label or None

        if source_message.photo:
            photo = source_message.photo[-1]
            file_id = photo.file_id
            mime_type = "image/jpeg"
            upload_name = _build_upload_filename(caption_label, "imagen", "jpg")
            qr_label = caption_label or "imagen"
        elif source_message.document:
            doc = source_message.document
            file_id = doc.file_id
            mime_type = doc.mime_type or ""
            orig_name = doc.file_name or ""
            ext = Path(orig_name).suffix.lstrip(".") if orig_name else ""
            if not ext and mime_type:
                ext = (mimetypes.guess_extension(mime_type) or "").lstrip(".")
            upload_name = (
                _build_upload_filename(caption_label, "archivo", ext or "bin")
                if caption_label
                else (orig_name or _build_upload_filename(None, "archivo", ext or "bin"))
            )
            qr_label = caption_label or (Path(orig_name).stem if orig_name else "archivo")
        elif source_message.video:
            vid = source_message.video
            file_id = vid.file_id
            mime_type = vid.mime_type or "video/mp4"
            orig_name = vid.file_name or ""
            ext = Path(orig_name).suffix.lstrip(".") if orig_name else "mp4"
            upload_name = (
                _build_upload_filename(caption_label, "video", ext)
                if caption_label
                else (orig_name or _build_upload_filename(None, "video", ext))
            )
            qr_label = caption_label or (Path(orig_name).stem if orig_name else "video")
        elif source_message.audio:
            aud = source_message.audio
            file_id = aud.file_id
            mime_type = aud.mime_type or "audio/mpeg"
            orig_name = aud.file_name or aud.title or ""
            ext = Path(orig_name).suffix.lstrip(".") if "." in orig_name else "mp3"
            upload_name = _build_upload_filename(caption_label or orig_name, "audio", ext)
            qr_label = caption_label or (Path(orig_name).stem if orig_name else "audio")
        elif source_message.voice:
            voice = source_message.voice
            file_id = voice.file_id
            mime_type = voice.mime_type or "audio/ogg"
            upload_name = _build_upload_filename(caption_label, "nota_de_voz", "ogg")
            qr_label = caption_label or "nota_de_voz"
        else:
            await status_msg.edit_text("❌ No encontré ningún archivo para subir a Google Drive.")
            return

        if not is_drive_configured():
            await status_msg.edit_text(
                "⚠️ Todavía falta vincular Google Drive en la PC donde corre Peti_services.\n\n"
                "Cuando Fran ejecute `python setup_drive.py` (o haga clic en 'Vincular Google Drive' "
                "desde el ícono de la bandeja), vas a poder mandar fotos, PDFs y archivos para generar QRs automáticamente.\n\n"
                "Mientras tanto, si subís el archivo a Drive y me pegás el enlace, ya te armo el QR 😉"
            )
            return

        try:
            tg_file = await context.bot.get_file(file_id)
        except BadRequest as exc:
            if "too big" in str(exc).lower():
                await status_msg.edit_text(
                    "⚠️ Telegram solo permite que el bot descargue archivos de hasta 20 MB.\n"
                    "Subilo directo a Google Drive y mandame el link acá: te genero el QR al instante."
                )
                return
            raise

        temp_ext = Path(upload_name).suffix or ".bin"
        local_path = DOWNLOADS_DIR / f"qr_upload_{uuid.uuid4().hex[:10]}{temp_ext}"
        await tg_file.download_to_drive(str(local_path))

        res = await run_worker(
            "qr-upload",
            str(local_path),
            "--filename",
            upload_name,
            "--mime-type",
            mime_type,
        )
        if not res.get("ok"):
            prefix = "⚠️" if res.get("error_type") in ("drive_not_configured", "drive_auth") else "❌"
            await status_msg.edit_text(f"{prefix} {res.get('error', 'Error desconocido')[:220]}")
            return

        png_path = Path(res["png_path"])
        await send_qr_from_file(
            target_message=reply_target,
            context=context,
            png_path=png_path,
            width=res["width"],
            height=res["height"],
            qr_payload=res["qr_url"],
            label=qr_label,
            viewer_url=res.get("viewer_url"),
            is_direct_image=bool(res.get("is_direct_image")),
        )
        await status_msg.delete()

    except Exception as exc:
        logger.exception("Error subiendo archivo a Drive / generando QR")
        await status_msg.edit_text(f"❌ No pude generar el QR: {str(exc)[:220]}")
    finally:
        if local_path:
            local_path.unlink(missing_ok=True)
        if png_path:
            png_path.unlink(missing_ok=True)


async def generate_qr_for_url_or_text(
    target_message: Message,
    context: ContextTypes.DEFAULT_TYPE,
    raw_content: str,
    label: str | None = None,
):
    """Dispara un worker efímero para generar un QR estático de un enlace o texto."""
    content = raw_content.strip()
    if not content:
        await target_message.reply_text("❌ Necesito un enlace o texto para crear el QR.")
        return

    status_msg = await target_message.reply_text("⏳ Generando QR...")
    png_path: Path | None = None
    try:
        worker_args = ["qr-text", content]
        if is_google_drive_url(content):
            worker_args.append("--check-drive")
            label = label or "drive"

        res = await run_worker(*worker_args, timeout=60)
        if not res.get("ok"):
            await status_msg.edit_text(f"❌ {res.get('error', 'No se pudo generar el QR')[:200]}")
            return

        png_path = Path(res["png_path"])
        await send_qr_from_file(
            target_message=target_message,
            context=context,
            png_path=png_path,
            width=res["width"],
            height=res["height"],
            qr_payload=res["qr_url"],
            label=label,
            viewer_url=res.get("viewer_url"),
            is_direct_image=bool(res.get("is_direct_image")),
            warning=res.get("warning"),
        )
        await status_msg.delete()
    except Exception as exc:
        logger.exception("Error generando QR")
        await status_msg.edit_text(f"❌ Error al generar el QR: {str(exc)[:200]}")
    finally:
        if png_path:
            png_path.unlink(missing_ok=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    drive_badge = (
        "🟢 Google Drive conectado"
        if is_drive_configured()
        else "🟡 Google Drive pendiente de vincular (<code>setup_drive.py</code>)"
    )
    await update.message.reply_text(
        "¡Hola! Peti! Soy Peti_Services.\n\n"
        "<b>Videos a audio MP3:</b>\n"
        "• Mandame un link de YouTube, TikTok, Instagram, Facebook, X o Reddit.\n"
        "• O subime un archivo de video.\n\n"
        "<b>Códigos QR persistentes (nunca vencen):</b>\n"
        "• Mandame una <b>foto</b>, <b>PDF</b>, <b>documento</b> o <b>audio</b> (si ponés texto en el comentario, se usa como nombre) → lo subo a Google Drive y te devuelvo el QR listo para imprimir.\n"
        "• Mandame un <b>link de Google Drive</b> → te armo el QR directo.\n"
        "• Usá <code>/qr &lt;link o texto&gt;</code> (o respondé con <code>/qr</code> a cualquier mensaje o video) → te armo el QR.\n\n"
        f"{drive_badge}",
        parse_mode="HTML",
    )


async def qr_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    if not message:
        return

    arg_text = " ".join(context.args).strip() if context.args else ""
    replied = message.reply_to_message

    if replied and not arg_text:
        if any((replied.photo, replied.document, replied.video, replied.audio, replied.voice)):
            await upload_media_and_send_qr(replied, message, context)
            return
        replied_text = (replied.text or replied.caption or "").strip()
        if replied_text:
            urls = URL_PATTERN.findall(replied_text)
            target = urls[0] if urls else replied_text
            await generate_qr_for_url_or_text(message, context, target)
            return

    if replied and arg_text and any((replied.photo, replied.document, replied.video, replied.audio, replied.voice)):
        await upload_media_and_send_qr(replied, message, context, label_override=arg_text)
        return

    if not arg_text:
        await message.reply_text(
            "📱 <b>Cómo generar un QR persistente:</b>\n"
            "• Mandame directamente una <b>foto</b>, <b>PDF</b>, <b>documento</b> o <b>audio</b> (puedo subirlo a Google Drive automáticamente).\n"
            "• Pegá un <b>link de Google Drive</b>.\n"
            "• Escribí <code>/qr https://...</code> o <code>/qr tu texto</code>.\n"
            "• O respondé a un mensaje/video anterior con <code>/qr</code>.",
            parse_mode="HTML",
        )
        return

    urls = URL_PATTERN.findall(arg_text)
    if urls:
        label_part = URL_PATTERN.sub("", arg_text).strip() or None
        await generate_qr_for_url_or_text(message, context, urls[0], label=label_part)
    else:
        await generate_qr_for_url_or_text(message, context, arg_text)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    urls = URL_PATTERN.findall(text)

    if urls:
        drive_urls = [u for u in urls if is_google_drive_url(u)]
        video_urls = [u for u in urls if not is_google_drive_url(u)]

        label_part = URL_PATTERN.sub("", text).strip() or None
        for d_url in drive_urls:
            await generate_qr_for_url_or_text(update.message, context, d_url, label=label_part)

        if video_urls:
            await process_urls(update, context, video_urls)
    else:
        await update.message.reply_text(
            "Mandame un link de video para pasarlo a MP3, o una foto, archivo o link de Google Drive para generar un QR (o usá /qr)."
        )


async def process_urls(update: Update, context: ContextTypes.DEFAULT_TYPE, urls: list[str]):
    msg = await update.message.reply_text("⏳")
    chat_id = update.effective_chat.id

    success = False
    for url in urls:
        await context.bot.send_chat_action(chat_id=chat_id, action="upload_audio")
        work_dir = DOWNLOADS_DIR / f"job_{uuid.uuid4().hex[:10]}"

        try:
            res = await run_worker("audio-url", url, "--work-dir", str(work_dir), timeout=360)
            if not res.get("ok"):
                await msg.edit_text(f"❌ {res.get('error', 'No se pudo descargar el audio')[:200]}")
                return

            audio_path = Path(res["path"])
            if audio_path.exists():
                file_size = audio_path.stat().st_size
                if file_size > 50 * 1024 * 1024:
                    await msg.edit_text(f"⚠️ El archivo pesa {file_size / 1024 / 1024:.1f}MB (límite 50MB).")
                    return
                with audio_path.open("rb") as fh:
                    await update.message.reply_audio(
                        audio=fh,
                        title=res.get("title") or audio_path.stem,
                        performer="🎵 PetiBot",
                    )
                success = True
        except Exception as exc:
            await msg.edit_text(f"❌ {str(exc)[:200]}")
            return
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

    if success:
        await msg.delete()


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await upload_media_and_send_qr(update.message, update.message, context)


async def handle_document_for_qr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await upload_media_and_send_qr(update.message, update.message, context)


async def handle_audio_for_qr(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await upload_media_and_send_qr(update.message, update.message, context)


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    if _wants_qr_caption(update.message.caption):
        await upload_media_and_send_qr(update.message, update.message, context)
        return

    msg = await update.message.reply_text("⏳ Convirtiendo video a audio...")
    chat_id = update.effective_chat.id

    src = update.message.video or update.message.document
    if not src:
        await msg.edit_text("❌ No se pudo leer el archivo de video.")
        return

    token = uuid.uuid4().hex[:8]
    ext = "mp4"
    if update.message.document and update.message.document.file_name:
        ext = update.message.document.file_name.rsplit(".", 1)[-1]
    input_path = DOWNLOADS_DIR / f"input_{chat_id}_{token}.{ext}"
    output_path = DOWNLOADS_DIR / f"output_{chat_id}_{token}.mp3"

    try:
        file = await context.bot.get_file(src.file_id)
        await file.download_to_drive(str(input_path))
        await context.bot.send_chat_action(chat_id=chat_id, action="upload_audio")

        res = await run_worker("audio-file", str(input_path), str(output_path), timeout=360)
        if not res.get("ok"):
            await msg.edit_text(f"❌ Error al convertir: {res.get('error', '')[:200]}")
            return

        file_size = output_path.stat().st_size
        if file_size > 50 * 1024 * 1024:
            await msg.edit_text(f"⚠️ El audio pesa {file_size / 1024 / 1024:.1f}MB (límite 50MB).")
            return

        with output_path.open("rb") as fh:
            await update.message.reply_audio(
                audio=fh,
                title=output_path.stem,
                performer="🎵 PetiBot",
            )
        await msg.delete()
    except Exception as exc:
        await msg.edit_text(f"❌ Error al convertir: {str(exc)[:200]}")
    finally:
        input_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)


def build_application() -> Application:
    if not BOT_TOKEN:
        raise RuntimeError("Falta BOT_TOKEN en el archivo .env")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("qr", qr_command))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, handle_video))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.Document.VIDEO, handle_document_for_qr))
    app.add_handler(MessageHandler(filters.AUDIO | filters.VOICE, handle_audio_for_qr))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    return app


async def run_bot_until_stopped(
    stop_event: threading.Event,
    on_status=None,
):
    """Corre long-polling de Telegram en segundo plano hasta que `stop_event` se active."""
    global _worker_semaphore
    _worker_semaphore = asyncio.Semaphore(3)

    app = build_application()
    await app.initialize()
    await app.start()
    assert app.updater is not None
    await app.updater.start_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        timeout=30,
    )

    drive_state = "conectado" if is_drive_configured() else "sin vincular"
    logger.info("Peti_services activo (long-polling, workers efímeros) - Drive: %s", drive_state)
    if on_status:
        on_status("Activo (Standby)")

    try:
        while not stop_event.is_set():
            await asyncio.sleep(0.5)
    finally:
        if on_status:
            on_status("Deteniendo...")
        try:
            await app.updater.stop()
        except Exception:
            logger.exception("Error deteniendo updater")
        try:
            await app.stop()
            await app.shutdown()
        except Exception:
            logger.exception("Error cerrando Application")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    app = build_application()
    drive_state = "conectado" if is_drive_configured() else "sin vincular (ejecutar setup_drive.py)"
    logger.info("PetiBot iniciado en consola (workers efímeros) - Drive: %s", drive_state)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)


if __name__ == "__main__":
    main()
