# Telegram Video Bot 🎵

Bot de Telegram que descarga videos desde enlaces (YouTube, TikTok, Instagram, etc.) y los convierte a audio MP3. También acepta **videos subidos directamente** y los convierte.

## Cómo usarlo

| Acción | Resultado |
|---|---|
| Enviar un link de video | Audio MP3 descargado |
| Subir un archivo de video | Audio MP3 convertido |
| Escribir un mensaje | Respuesta con Gemini AI (si configurado) |

## Inicio rápido

### 1️ Crear el bot en Telegram
[@BotFather](https://t.me/BotFather) → `/newbot` → te da el `BOT_TOKEN`

### 2️ Configurar

Editá el archivo `.env` y poné tu token:

```
BOT_TOKEN=el_token_que_te_dio_botfather
GEMINI_API_KEY=opcional_si_quieres_chat
```

### 3️ Correr

Hacé doble clic en **`start_bot.bat`**

O desde terminal:

```powershell
pip install -r requirements.txt
python bot.py
```

### 4️ Auto-inicio (opcional)

Hacé doble clic en **`install_startup.bat`** para que el bot arranque solo cada vez que inicies Windows.

Para sacarlo: borrá `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\VideoBot.bat`

## Requisitos

- Python 3.11+
- FFmpeg ([descargar](https://ffmpeg.org/))
- Node.js (para YouTube, [descargar](https://nodejs.org/))

## Licencia

Uso educativo y personal. Sin fines comerciales.
