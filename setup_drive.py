"""Asistente de configuración única para vincular Google Drive con PetiBot.

Uso:
    python setup_drive.py
"""

from __future__ import annotations

import sys
from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

from drive_service import (
    SCOPES,
    ensure_qr_folder,
    get_credentials_path,
    get_folder_name,
    get_token_path,
)


def print_missing_credentials_help(credentials_path):
    print("\n❌ No se encontró el archivo de credenciales OAuth:")
    print(f"   {credentials_path}\n")
    print("Seguí estos pasos (se hace una sola vez, ~3 minutos):")
    print("  1. Abrí https://console.cloud.google.com/ y creá o elegí un proyecto.")
    print("  2. En 'APIs y servicios > Biblioteca', buscá 'Google Drive API' y hacé clic en HABILITAR.")
    print("  3. En 'Google Auth Platform / Pantalla de consentimiento OAuth':")
    print("     - Elegí tipo 'Externo' y completá el nombre de la app (ej: PetiBot).")
    print("     - IMPORTANTE: en 'Público / Audience', hacé clic en 'Publicar aplicación'")
    print("       (Publish App). Si la dejás en 'Prueba / Testing', el token vence cada 7 días.")
    print("  4. En 'Clientes / Credenciales > Crear credenciales > ID de cliente de OAuth':")
    print("     - Tipo de aplicación: 'App de escritorio' (Desktop app).")
    print("     - Descargá el JSON y guardalo como:")
    print(f"       {credentials_path}")
    print("  5. Volvé a ejecutar: python setup_drive.py\n")


def main() -> int:
    load_dotenv()
    credentials_path = get_credentials_path()
    token_path = get_token_path()

    print("==========================================")
    print(" PetiBot - Vinculación con Google Drive")
    print("==========================================")

    if not credentials_path.exists():
        print_missing_credentials_help(credentials_path)
        return 1

    print(f"\nUsando credenciales: {credentials_path}")
    print("Se abrirá el navegador para autorizar acceso a Google Drive (solo carpeta de PetiBot)...")
    print("Tip: si Google muestra una pantalla de app no verificada, hacé clic en")
    print("     'Configuración avanzada' -> 'Ir a PetiBot (no seguro)' -> 'Continuar'.\n")

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )

    token_path.write_text(creds.to_json(), encoding="utf-8")
    print(f"✅ Token guardado en: {token_path}")

    folder_id, folder_url = ensure_qr_folder()
    print(f"✅ Carpeta lista en Drive ('{get_folder_name()}'): {folder_url}")
    print(f"   ID: {folder_id}")
    print("\n¡Listo! Ya podés iniciar PetiBot con Peti_Bot.bat y mandarle fotos, PDFs o links para generar QRs persistentes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

