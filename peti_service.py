"""Peti_services - Host silencioso en segundo plano con ícono en la bandeja de Windows.

Ejecutar sin consola con:
    pythonw.exe peti_service.py
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image, ImageDraw
import pystray

import bot

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "logs"
LOG_FILE = LOGS_DIR / "peti_services.log"
ASSETS_DIR = BASE_DIR / "assets"
TRAY_ICON_PNG = ASSETS_DIR / "peti_icon.png"

MUTEX_NAME = "Local\\PetiServices_TelegramBot_Singleton_v1"
ERROR_ALREADY_EXISTS = 183


def setup_logging() -> logging.Logger:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s - %(message)s")
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()
    root.addHandler(handler)

    # Evitar loguear URLs con BOT_TOKEN ni spam cada 30s de long-polling
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    return logging.getLogger("peti_services")


def acquire_singleton_mutex():
    """Garantiza una única instancia de Peti_services en Windows."""
    if os.name != "nt":
        return True
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return None
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return None
    return handle


def load_tray_icon() -> Image.Image:
    if TRAY_ICON_PNG.exists():
        try:
            with Image.open(TRAY_ICON_PNG) as img:
                return img.convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
        except Exception:
            pass

    # Fallback mínimo en caso de que falte el PNG
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((6, 6, 58, 58), radius=14, fill=(37, 99, 235, 255))
    draw.ellipse((20, 20, 44, 44), fill=(255, 255, 255, 255))
    return img


class PetiServiceApp:
    def __init__(self, logger: logging.Logger):
        self.logger = logger
        self.shutdown_event = threading.Event()
        self.bot_stop_event = threading.Event()
        self.status_text = "Iniciando..."
        self.tray: pystray.Icon | None = None
        self.worker_thread = threading.Thread(
            target=self._supervisor_loop,
            name="PetiBotSupervisor",
            daemon=True,
        )

    def _set_status(self, text: str):
        self.status_text = text
        if self.tray:
            self.tray.title = f"Peti_services - {text}"
            try:
                self.tray.update_menu()
            except Exception:
                pass

    def _supervisor_loop(self):
        while not self.shutdown_event.is_set():
            self.bot_stop_event.clear()
            try:
                self._set_status("Conectando...")
                asyncio.run(
                    bot.run_bot_until_stopped(
                        self.bot_stop_event,
                        on_status=self._set_status,
                    )
                )
            except Exception:
                self.logger.exception("Fallo inesperado en Peti_services; reintentando en 5s")
                self._set_status("Reconectando en 5s...")
                self.shutdown_event.wait(5.0)
                continue

            if not self.shutdown_event.is_set():
                # Reinicio manual solicitado desde la bandeja
                self.logger.info("Reiniciando Peti_services a pedido del usuario...")
                self._set_status("Reiniciando...")
                self.shutdown_event.wait(1.0)

        self._set_status("Detenido")

    def _open_logs(self, _icon=None, _item=None):
        target = LOG_FILE if LOG_FILE.exists() else LOGS_DIR
        os.startfile(str(target))

    def _open_folder(self, _icon=None, _item=None):
        os.startfile(str(BASE_DIR))

    def _launch_drive_setup(self, _icon=None, _item=None):
        py_exe = bot._resolve_worker_python()
        subprocess.Popen(
            ["cmd", "/k", py_exe, str(BASE_DIR / "setup_drive.py")],
            cwd=str(BASE_DIR),
        )

    def _restart_bot(self, _icon=None, _item=None):
        self.logger.info("Solicitud de reinicio desde la bandeja")
        self.bot_stop_event.set()

    def _quit(self, icon, _item=None):
        self.logger.info("Cerrando Peti_services desde la bandeja")
        self.shutdown_event.set()
        self.bot_stop_event.set()
        icon.stop()

    def _build_menu(self) -> pystray.Menu:
        return pystray.Menu(
            pystray.MenuItem(lambda _: f"Estado: {self.status_text}", None, enabled=False),
            pystray.MenuItem(
                lambda _: "Google Drive: Conectado" if bot.is_drive_configured() else "Google Drive: Sin vincular",
                None,
                enabled=False,
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Vincular Google Drive...", self._launch_drive_setup),
            pystray.MenuItem("Abrir logs", self._open_logs),
            pystray.MenuItem("Abrir carpeta Peti_services", self._open_folder),
            pystray.MenuItem("Reiniciar bot", self._restart_bot),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Salir", self._quit),
        )

    def run(self):
        self.logger.info("=== Iniciando Peti_services (PID %s) ===", os.getpid())
        self.worker_thread.start()

        self.tray = pystray.Icon(
            name="Peti_services",
            icon=load_tray_icon(),
            title=f"Peti_services - {self.status_text}",
            menu=self._build_menu(),
        )
        self.tray.run()

        self.shutdown_event.set()
        self.bot_stop_event.set()
        self.worker_thread.join(timeout=8.0)
        self.logger.info("=== Peti_services detenido ===")


def main() -> int:
    mutex = acquire_singleton_mutex()
    if not mutex:
        # Ya hay una instancia corriendo
        return 0

    logger = setup_logging()
    try:
        app = PetiServiceApp(logger)
        app.run()
        return 0
    except Exception:
        logger.exception("Error fatal en Peti_services")
        return 1
    finally:
        if os.name == "nt" and mutex is not True:
            ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    sys.exit(main())

