"""Generación de códigos QR estáticos en alta resolución y normalización de enlaces de Google Drive."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

import qrcode

logger = logging.getLogger(__name__)

# Parámetros validados en generar_qr.py para impresión nítida (300 DPI).
DEFAULT_BOX_SIZE = 40
DEFAULT_BORDER = 4
DEFAULT_DPI = (300, 300)
MAX_QR_PIXELS = 4000

MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Mobile Safari/537.36"
)

DRIVE_HOSTS = {
    "drive.google.com",
    "docs.google.com",
    "drive.usercontent.google.com",
    "lh3.googleusercontent.com",
}

_DRIVE_FILE_PATTERNS = (
    re.compile(r"https?://drive\.google\.com/file/d/([A-Za-z0-9_-]{10,})"),
    re.compile(r"https?://drive\.google\.com/open\?[^#]*\bid=([A-Za-z0-9_-]{10,})"),
    re.compile(r"https?://drive\.google\.com/uc\?[^#]*\bid=([A-Za-z0-9_-]{10,})"),
    re.compile(r"https?://drive\.usercontent\.google\.com/download\?[^#]*\bid=([A-Za-z0-9_-]{10,})"),
    re.compile(r"https?://lh3\.googleusercontent\.com/d/([A-Za-z0-9_-]{10,})"),
)


@dataclass(frozen=True)
class DriveUrlResolution:
    qr_url: str
    viewer_url: str
    file_id: str | None = None
    is_direct_image: bool = False
    access_warning: str | None = None


def is_google_drive_url(url: str) -> bool:
    """Devuelve True si el enlace pertenece a Google Drive / Docs / Forms / Sheets / Slides."""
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


def extract_drive_file_id(url: str) -> str | None:
    """Extrae el ID de archivo de un enlace de Google Drive, o None si es carpeta/Doc/otro."""
    cleaned = url.strip()
    for pattern in _DRIVE_FILE_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            return match.group(1)
    return None


def _strip_sharing_noise(url: str) -> str:
    """Quita parámetros cosméticos como usp=sharing para que el QR sea más compacto."""
    parsed = urlparse(url.strip())
    query = parse_qs(parsed.query, keep_blank_values=False)
    query.pop("usp", None)
    new_query = urlencode(query, doseq=True)
    return urlunparse(parsed._replace(query=new_query))


def _probe_url(url: str, timeout: int = 8) -> tuple[int, str, str] | None:
    """Hace una consulta ligera para detectar tipo de contenido y si redirige a login."""
    req = Request(url, headers={"User-Agent": MOBILE_UA, "Range": "bytes=0-1024"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            content_type = (resp.headers.get_content_type() or "").lower()
            final_url = resp.geturl()
            return status, content_type, final_url
    except Exception as exc:
        logger.debug("No se pudo verificar %s: %s", url, exc)
        return None


def resolve_drive_qr_target(url: str, check_public: bool = True) -> DriveUrlResolution:
    """Normaliza un enlace de Google Drive para generar un QR estático y persistente.

    - Si es una imagen pública de Drive, usa el enlace directo `lh3.googleusercontent.com/d/<ID>=s0`
      (abre la imagen directamente en Android/iOS sin interfaz extra ni descarga forzada).
    - Si es un PDF u otro archivo, usa el enlace canónico `https://drive.google.com/file/d/<ID>/view`.
    - Si detecta que el archivo exige inicio de sesión, incluye una advertencia clara.
    """
    cleaned = _strip_sharing_noise(url)
    file_id = extract_drive_file_id(cleaned)

    if not file_id:
        return DriveUrlResolution(qr_url=cleaned, viewer_url=cleaned)

    viewer_url = f"https://drive.google.com/file/d/{file_id}/view"
    direct_image_url = f"https://lh3.googleusercontent.com/d/{file_id}=s0"

    if not check_public:
        if "lh3.googleusercontent.com/d/" in cleaned:
            return DriveUrlResolution(
                qr_url=direct_image_url,
                viewer_url=viewer_url,
                file_id=file_id,
                is_direct_image=True,
            )
        return DriveUrlResolution(qr_url=viewer_url, viewer_url=viewer_url, file_id=file_id)

    # 1. Probar si es una imagen pública accesible directamente
    probe_img = _probe_url(direct_image_url)
    if probe_img:
        status, content_type, final_url = probe_img
        if status in (200, 206) and content_type.startswith("image/") and "accounts.google.com" not in final_url:
            return DriveUrlResolution(
                qr_url=direct_image_url,
                viewer_url=viewer_url,
                file_id=file_id,
                is_direct_image=True,
            )

    # 2. Verificar si el visor es público o requiere login
    access_warning = None
    probe_viewer = _probe_url(viewer_url)
    if probe_viewer:
        status, _content_type, final_url = probe_viewer
        if status in (401, 403) or "accounts.google.com" in final_url:
            access_warning = (
                "⚠️ Este archivo de Google Drive parece privado. "
                "En Drive, ponelo en «Cualquier persona con el enlace (Lector)» para que puedan abrirlo al escanear."
            )

    return DriveUrlResolution(
        qr_url=viewer_url,
        viewer_url=viewer_url,
        file_id=file_id,
        is_direct_image=False,
        access_warning=access_warning,
    )


def generate_qr_bytes(content: str) -> tuple[bytes, tuple[int, int]]:
    """Genera un PNG estático de alta calidad (300 DPI) listo para pantalla e impresión."""
    payload = content.strip()
    if not payload:
        raise ValueError("El contenido para el QR está vacío.")

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=DEFAULT_BOX_SIZE,
        border=DEFAULT_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)

    # Ajustar box_size solo si el contenido es muy largo para evitar imágenes enormes (>4000 px)
    total_modules = qr.modules_count + (DEFAULT_BORDER * 2)
    if total_modules * DEFAULT_BOX_SIZE > MAX_QR_PIXELS:
        qr.box_size = max(10, MAX_QR_PIXELS // total_modules)

    image = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    image.save(buffer, format="PNG", dpi=DEFAULT_DPI)
    return buffer.getvalue(), image.size


def generate_qr_file(content: str, output_path: Path) -> tuple[Path, tuple[int, int]]:
    """Guarda el QR en disco en formato PNG (300 DPI)."""
    png_bytes, size = generate_qr_bytes(content)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(png_bytes)
    return output_path, size


def sanitize_qr_filename(label: str | None, default: str = "qr") -> str:
    """Construye un nombre de archivo seguro tipo `QR_cronograma.png`."""
    raw = (label or "").strip()
    if raw:
        # Quitar extensión si venía de un archivo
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

