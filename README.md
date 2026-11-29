# Peti_services (PetiBot - MP3 & Persistent Google Drive QRs) 🎵📱

Servicio silencioso para Windows (bandeja del sistema) que corre el bot de Telegram **PetiBot** en standby con consumo mínimo de recursos y delega cada tarea pesada a **workers efímeros** (`task_worker.py`) que liberan su memoria al terminar.

## Qué hace

| Acción en Telegram | Resultado |
|---|---|
| Enviar un link de video (YouTube, TikTok, Instagram, etc.) | Audio MP3 descargado (worker efímero `yt-dlp`) |
| Subir un archivo de video | Audio MP3 convertido (worker efímero `ffmpeg`) |
| Enviar una foto, PDF, documento o audio | Sube a Google Drive (`PetiBot QRs`), lo hace público y devuelve el QR (vista previa + PNG 300 DPI) |
| Enviar un link de Google Drive | Genera QR directo (si es imagen pública, usa enlace directo sin interfaz de Drive) |
| `/qr <link o texto>` | Genera QR estático para cualquier enlace o texto |
| Responder a un mensaje/video con `/qr` | Genera QR de ese mensaje o sube ese video a Drive y arma el QR |
| Subir un video con comentario `/qr Nombre` | Sube el video a Google Drive y genera QR (en vez de convertirlo a MP3) |

## Arquitectura `Peti_services`

- **`peti_service.py`**: Host silencioso (`pythonw.exe`) con ícono en la bandeja del sistema, mutex de instancia única, logs rotados (`logs/peti_services.log`) y auto-reinicio ante caídas.
- **`bot.py`**: Dispatcher liviano en standby (long-polling de Telegram, `drop_pending_updates=False` para procesar mensajes pendientes apenas prende la PC).
- **`task_worker.py`**: Subprocesos efímeros sin ventana (`CREATE_NO_WINDOW`) para `yt-dlp`, `ffmpeg`, `qrcode`/`Pillow` y `Google Drive`. Al terminar la tarea, el proceso muere y devuelve toda la RAM a Windows.

## Inicio automático en Windows

Registrar la tarea programada `Peti_services` (arranca al iniciar sesión sin consola) y el acceso directo en `Escritorio\MySoftware\Peti_services.lnk`:

```powershell
powershell -ExecutionPolicy Bypass -File .\install_peti_services.ps1
```

Para quitar el inicio automático:

```powershell
powershell -ExecutionPolicy Bypass -File .\uninstall_peti_services.ps1
```

## Vincular Google Drive (una sola vez)

Para que PetiBot suba fotos, PDFs y archivos automáticamente a Google Drive:

1. Abrí [Google Cloud Console](https://console.cloud.google.com/) y habilitá **Google Drive API**.
2. En **Google Auth Platform / Pantalla de consentimiento OAuth** (tipo **Externo**), hacé clic en **Publicar aplicación (Publish App)** para que el token **no venza cada 7 días**.
3. Creá un **ID de cliente de OAuth → App de escritorio (Desktop app)**, descargá el JSON y guardalo en esta carpeta como `credentials.json`.
4. Hacé clic derecho en el ícono de **Peti_services** en la bandeja → **Vincular Google Drive...** (o corré `python setup_drive.py`).

> **Nota:** Aunque todavía no hayas vinculado Google Drive, el bot ya genera QRs al instante si le mandan enlaces de Google Drive o usan `/qr <link o texto>`.
