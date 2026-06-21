import os
import re
import asyncio
import logging
import tempfile
import subprocess
from pathlib import Path
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import yt_dlp
import google.generativeai as genai

load_dotenv()

BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DOWNLOADS_DIR = Path(tempfile.gettempdir()) / "tg_video_bot"
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)
    gemini_model = genai.GenerativeModel(
        "gemini-2.0-flash",
        system_instruction=(
            "Eres un asistente amigable para un bot de Telegram. "
            "El bot descarga videos de YouTube/TikTok/Instagram/etc y los convierte a audio MP3. "
            "Tú solo conversas cuando el usuario te habla directamente. "
            "NO proceses enlaces de video, el bot lo hace automáticamente. "
            "Responde siempre en español, sé breve y amable. "
            "Este bot se usa en un jardín de infantes, mantén un tono apropiado."
        ),
    )
    chat_session = gemini_model.start_chat()

URL_PATTERN = re.compile(r"https?://[^\s<>\"']+")

YDL_OPTS = {
    "format": "bestaudio/best",
    "postprocessors": [{
        "key": "FFmpegExtractAudio",
        "preferredcodec": "mp3",
        "preferredquality": "192",
    }],
    "outtmpl": str(DOWNLOADS_DIR / "%(id)s.%(ext)s"),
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
        "youtube": {
            "remote_components": ["ejs:github"],
        },
        "tiktok": {
            "api_hostname": ["m.tiktok.com"],
        },
        "instagram": {
            "check_logged_in": ["basic"],
        },
    },
}

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎵 Envíame un link de video y lo convierto a audio MP3.\n\n"
        "Soporta: YouTube, TikTok, Instagram, Facebook, Twitter/X, Reddit.\n\n"
        "También puedo charlar si me preguntas algo 😊"
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text or ""
    urls = URL_PATTERN.findall(text)

    if urls:
        await process_urls(update, context, urls)
    elif GEMINI_API_KEY:
        await process_conversation(update, text)
    else:
        await update.message.reply_text("Envía un link de video para convertir a audio.")

def download_audio(url: str) -> str:
    with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
        info = ydl.extract_info(url, download=True)
        if not info:
            raise Exception("No se pudo extraer información del video")
        base = ydl.prepare_filename(info)
        base = base.rsplit(".", 1)[0]
        mp3_path = base + ".mp3"
        if Path(mp3_path).exists():
            return mp3_path
        for f in DOWNLOADS_DIR.glob("*.mp3"):
            return str(f)
        raise Exception("No se encontró el archivo de audio generado")

async def process_urls(update: Update, context: ContextTypes.DEFAULT_TYPE, urls: list):
    msg = await update.message.reply_text("⏳")
    chat_id = update.effective_chat.id

    success = False
    for url in urls:
        await context.bot.send_chat_action(chat_id=chat_id, action="upload_audio")

        loop = asyncio.get_event_loop()
        try:
            audio_path = await loop.run_in_executor(None, download_audio, url)
        except Exception as e:
            error_msg = str(e)[:200]
            await msg.edit_text(f"❌ {error_msg}")
            return

        if Path(audio_path).exists():
            file_size = Path(audio_path).stat().st_size
            if file_size > 50 * 1024 * 1024:
                await msg.edit_text(f"⚠️ El archivo pesa {file_size / 1024 / 1024:.1f}MB (límite 50MB).")
                Path(audio_path).unlink()
                return
            await update.message.reply_audio(
                audio=audio_path,
                title=Path(audio_path).stem,
                performer="🎵 VideoBot",
            )
            Path(audio_path).unlink()
            success = True

    if success:
        await msg.delete()

async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ Convirtiendo video a audio...")
    chat_id = update.effective_chat.id

    src = update.message.video or update.message.document
    if not src:
        await msg.edit_text("❌ No se pudo leer el archivo de video.")
        return

    file = await context.bot.get_file(src.file_id)
    ext = "mp4"
    if update.message.document and update.message.document.file_name:
        ext = update.message.document.file_name.rsplit(".", 1)[-1]
    input_path = str(DOWNLOADS_DIR / f"input_{chat_id}.{ext}")
    output_path = str(DOWNLOADS_DIR / f"output_{chat_id}.mp3")

    await file.download_to_drive(input_path)
    await context.bot.send_chat_action(chat_id=chat_id, action="upload_audio")

    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, convert_local_video, input_path, output_path)
    except Exception as e:
        Path(input_path).unlink(missing_ok=True)
        await msg.edit_text(f"❌ Error al convertir: {str(e)[:200]}")
        return

    file_size = Path(output_path).stat().st_size
    if file_size > 50 * 1024 * 1024:
        await msg.edit_text(f"⚠️ El audio pesa {file_size / 1024 / 1024:.1f}MB (límite 50MB).")
        Path(input_path).unlink(missing_ok=True)
        Path(output_path).unlink(missing_ok=True)
        return

    await update.message.reply_audio(
        audio=output_path,
        title=Path(output_path).stem,
        performer="🎵 VideoBot",
    )
    Path(input_path).unlink(missing_ok=True)
    Path(output_path).unlink(missing_ok=True)
    await msg.delete()

def convert_local_video(input_path: str, output_path: str):
    result = subprocess.run(
        ["ffmpeg", "-i", input_path, "-vn", "-acodec", "libmp3lame", "-ab", "192k", output_path, "-y"],
        capture_output=True, text=True, timeout=300,
    )
    if result.returncode != 0:
        raise Exception(f"FFmpeg error: {result.stderr[:200]}")

async def process_conversation(update: Update, text: str):
    try:
        resp = await chat_session.send_message_async(text)
        await update.message.reply_text(resp.text)
    except Exception as e:
        logger.exception("Gemini error")
        await update.message.reply_text("😅 No pude procesar eso ahora.")

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, handle_video))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    logger.info("Bot iniciado - esperando mensajes...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
