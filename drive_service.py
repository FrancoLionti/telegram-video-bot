"""Subida automática de archivos a Google Drive con enlace público y persistente."""

from __future__ import annotations

import logging
import mimetypes
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

logger = logging.getLogger(__name__)

# Scope mínimo: solo accede a la carpeta y archivos que crea PetiBot.
SCOPES = ["https://www.googleapis.com/auth/drive.file"]

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CREDENTIALS_FILE = BASE_DIR / "credentials.json"
DEFAULT_TOKEN_FILE = BASE_DIR / "token.json"
DEFAULT_FOLDER_NAME = "PetiBot QRs"

_auth_lock = threading.Lock()
_folder_lock = threading.Lock()
_cached_folder_id: str | None = None


class DriveNotConfiguredError(RuntimeError):
    """Se lanza cuando aún no se vinculó Google Drive (falta token.json)."""


class DriveAuthError(RuntimeError):
    """Se lanza cuando el token de Google Drive expiró o fue revocado."""


@dataclass(frozen=True)
class DriveUploadResult:
    file_id: str
    filename: str
    mime_type: str
    qr_url: str
    viewer_url: str
    is_direct_image: bool


def get_credentials_path() -> Path:
    custom = os.environ.get("GOOGLE_DRIVE_CREDENTIALS_FILE", "").strip()
    if not custom:
        return DEFAULT_CREDENTIALS_FILE
    path = Path(custom)
    return path if path.is_absolute() else (BASE_DIR / path)


def get_token_path() -> Path:
    custom = os.environ.get("GOOGLE_DRIVE_TOKEN_FILE", "").strip()
    if not custom:
        return DEFAULT_TOKEN_FILE
    path = Path(custom)
    return path if path.is_absolute() else (BASE_DIR / path)


def get_folder_name() -> str:
    return os.environ.get("GOOGLE_DRIVE_FOLDER_NAME", DEFAULT_FOLDER_NAME).strip() or DEFAULT_FOLDER_NAME


def get_configured_folder_id() -> str | None:
    folder_id = os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    return folder_id or None


def is_drive_configured() -> bool:
    """Indica si ya existe el token OAuth para subir archivos a Google Drive."""
    return get_token_path().exists()


def _load_credentials() -> Credentials:
    token_path = get_token_path()
    if not token_path.exists():
        raise DriveNotConfiguredError(
            "Google Drive todavía no está vinculado en la PC del bot. "
            "Ejecutá `python setup_drive.py` una única vez para conectarlo."
        )

    with _auth_lock:
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds.valid:
            return creds

        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                token_path.write_text(creds.to_json(), encoding="utf-8")
                return creds
            except Exception as exc:
                logger.exception("Error refrescando token de Google Drive")
                raise DriveAuthError(
                    "La sesión de Google Drive venció o fue revocada. "
                    "Volvé a ejecutar `python setup_drive.py` en la PC del bot."
                ) from exc

        raise DriveAuthError(
            "El token de Google Drive no es válido. "
            "Ejecutá `python setup_drive.py` en la PC del bot para renovarlo."
        )


def _build_drive_service():
    creds = _load_credentials()
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def ensure_qr_folder(service=None) -> tuple[str, str]:
    """Obtiene o crea la carpeta donde PetiBot guarda los archivos para QRs.

    Devuelve `(folder_id, folder_url)`.
    """
    global _cached_folder_id

    configured_id = get_configured_folder_id()
    if configured_id:
        return configured_id, f"https://drive.google.com/drive/folders/{configured_id}"

    with _folder_lock:
        if _cached_folder_id:
            return _cached_folder_id, f"https://drive.google.com/drive/folders/{_cached_folder_id}"

        svc = service or _build_drive_service()
        folder_name = get_folder_name()
        escaped_name = folder_name.replace("'", "\\'")
        query = (
            f"name = '{escaped_name}' "
            "and mimeType = 'application/vnd.google-apps.folder' "
            "and trashed = false"
        )
        result = svc.files().list(
            q=query,
            spaces="drive",
            fields="files(id, name)",
            pageSize=1,
        ).execute()
        files = result.get("files", [])
        if files:
            folder_id = files[0]["id"]
        else:
            created = svc.files().create(
                body={
                    "name": folder_name,
                    "mimeType": "application/vnd.google-apps.folder",
                },
                fields="id",
            ).execute()
            folder_id = created["id"]
            logger.info("Carpeta creada en Google Drive: %s (%s)", folder_name, folder_id)

        _cached_folder_id = folder_id
        return folder_id, f"https://drive.google.com/drive/folders/{folder_id}"


def upload_file_for_qr(
    local_path: Path,
    filename: str | None = None,
    mime_type: str | None = None,
) -> DriveUploadResult:
    """Sube un archivo a Google Drive, lo hace público (solo lectura) y devuelve sus enlaces."""
    path = Path(local_path)
    if not path.exists():
        raise FileNotFoundError(f"No se encontró el archivo local: {path}")

    final_name = (filename or path.name).strip() or path.name
    resolved_mime = mime_type or mimetypes.guess_type(final_name)[0] or "application/octet-stream"

    service = _build_drive_service()
    folder_id, _folder_url = ensure_qr_folder(service=service)

    metadata = {
        "name": final_name,
        "parents": [folder_id],
    }
    with path.open("rb") as file_handle:
        media = MediaIoBaseUpload(file_handle, mimetype=resolved_mime, resumable=True)
        uploaded = service.files().create(
            body=metadata,
            media_body=media,
            fields="id, name, mimeType",
        ).execute()

    file_id = uploaded["id"]

    # Permiso público de solo lectura para que cualquiera que escanee el QR pueda abrirlo
    service.permissions().create(
        fileId=file_id,
        body={"type": "anyone", "role": "reader"},
        fields="id",
    ).execute()

    viewer_url = f"https://drive.google.com/file/d/{file_id}/view"
    is_image = resolved_mime.lower().startswith("image/")
    qr_url = f"https://lh3.googleusercontent.com/d/{file_id}=s0" if is_image else viewer_url

    logger.info("Archivo subido a Google Drive: %s -> %s", final_name, qr_url)

    return DriveUploadResult(
        file_id=file_id,
        filename=final_name,
        mime_type=resolved_mime,
        qr_url=qr_url,
        viewer_url=viewer_url,
        is_direct_image=is_image,
    )
