"""
Sesiones HTTP (requests) que reutilizan la autenticación del navegador,
para servicios de ARCA que exponen una API REST (ej. Portal IVA).
"""

from pathlib import Path

import certifi
import requests

# Algunos servidores de ARCA (ej. siapweb) no envían el certificado intermedio de
# Sectigo (cadena incompleta). Los navegadores lo resuelven solos vía AIA, pero
# requests no: armamos un bundle certifi + intermedio para poder validar SSL sin
# desactivar la verificación.
CERTS_DIR = Path(__file__).parent.parent / "certs"
INTERMEDIATE_CERTS = [CERTS_DIR / "sectigo_ov_r36.pem"]
CA_BUNDLE = CERTS_DIR / "ca_bundle.pem"


def get_ca_bundle() -> str:
    """Genera (si hace falta) y devuelve la ruta al bundle CA con los intermedios agregados."""
    sources = [Path(certifi.where()), *INTERMEDIATE_CERTS]
    if not CA_BUNDLE.exists() or any(
        s.stat().st_mtime > CA_BUNDLE.stat().st_mtime for s in sources
    ):
        CA_BUNDLE.write_text("\n".join(s.read_text() for s in sources))
    return str(CA_BUNDLE)


def crear_sesion_http(cookies: dict, headers: dict = None) -> requests.Session:
    """
    Crea una requests.Session con las cookies del navegador (ver
    ArcaSession.cookies()), headers base y validación SSL con el bundle CA.
    """
    session = requests.Session()
    session.verify = get_ca_bundle()
    session.cookies.update(cookies)
    if headers:
        session.headers.update(headers)
    return session
