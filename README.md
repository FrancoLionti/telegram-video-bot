# Telegram Video Bot 🎵

Bot de Telegram que descarga videos desde enlaces y los convierte a audio MP3. Soporta YouTube, TikTok, Instagram, Facebook, Twitter/X, Reddit y URLs directas de video.

## Stack

- **Python** + **python-telegram-bot** (polling mode)
- **yt-dlp** + **FFmpeg** — descarga y conversión a MP3
- **Google Gemini 2.0 Flash** — modo conversacional opcional (gratis, 1500 req/día)

---

## Requisitos

| Recurso | Dónde obtenerlo | Costo |
|---|---|---|
| Python 3.11+ | [python.org](https://python.org) | Gratis |
| Token de bot de Telegram | [@BotFather](https://t.me/BotFather) | Gratis |
| API key de Gemini | [Google AI Studio](https://aistudio.google.com/) | Gratis (opcional) |
| yt-dlp | `pip install yt-dlp` | Gratis |
| FFmpeg | [ffmpeg.org](https://ffmpeg.org/) | Gratis |

---

## Instalación y uso (local)

### 1️ Crear el bot en Telegram

1. Abrí [@BotFather](https://t.me/BotFather) en Telegram
2. Enviá `/newbot`
3. Elegí un nombre (ej: `Mi Video Bot`)
4. Elegí un username (ej: `mivideobot`)
5. BotFather te da un token. **Guardalo.** Es el `BOT_TOKEN`.

### 2️ Obtener API key de Gemini (opcional)

Si querés que el bot también pueda charlar:

1. Andá a [Google AI Studio](https://aistudio.google.com/)
2. **Get API key** → Create API key
3. Copiá la key. Es la `GEMINI_API_KEY`.

Sin esta key, el bot igual funciona — solo convierte links a audio.

### 3️ Instalar dependencias

```bash
cd telegram-video-bot
pip install -r requirements.txt
```

Asegurate de tener **ffmpeg** instalado. En Windows:

```powershell
winget install ffmpeg
```

O descargalo de [ffmpeg.org](https://ffmpeg.org/) y agregalo al PATH.

### 4️ Correr el bot

```powershell
set BOT_TOKEN=eltokenquetediobotfather
set GEMINI_API_KEY=tukeydegemini      # opcional
python bot.py
```

En Linux/Mac:
```bash
export BOT_TOKEN=eltokenquetediobotfather
export GEMINI_API_KEY=tukeydegemini   # opcional
python bot.py
```

✅ **El bot ya está corriendo.** Mandale un mensaje desde Telegram.

---

## Cómo usarlo

| Acción | Ejemplo | Respuesta del bot |
|---|---|---|
| Enviar un link de video | `https://youtube.com/watch?v=...` | Audio MP3 descargado |
| Enviar un link de TikTok | `https://vm.tiktok.com/...` | Audio MP3 descargado |
| Enviar un link de Instagram | `https://instagram.com/p/...` | Audio MP3 descargado |
| Escribir un mensaje | `Hola, ¿cómo estás?` | Respuesta con Gemini AI |
| /start | `/start` | Mensaje de bienvenida |

Cualquier persona en Telegram puede hablar con tu bot buscando el username que elegiste en BotFather (ej: `@mivideobot`).

---

## Notas

- Usa **polling** (no webhook), no necesita dominio ni servidor externo
- Mientras la terminal esté abierta, el bot responde
- Límite de archivo: 50MB (límite de Telegram)
- Los archivos se borran después de enviarse
- Sin fines comerciales — uso educativo
