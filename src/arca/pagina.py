"""
Helpers de Playwright reutilizables por la sesión de ARCA y por los servicios:
screenshots/HTML de debug, esperas tolerantes y búsqueda por selectores alternativos.
"""

import logging
from pathlib import Path

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from src import config

logger = logging.getLogger(__name__)


def _ruta_log(nombre: str, sufijo: str, extension: str) -> Path:
    config.LOGS_DIR.mkdir(exist_ok=True)
    sufijo = f"_{sufijo}" if sufijo else ""
    return config.LOGS_DIR / f"{nombre}{sufijo}.{extension}"


def screenshot(page: Page, nombre: str, sufijo: str = '') -> Path:
    """Guarda un screenshot de debug en logs/ (con sufijo opcional, ej. el CUIT de la empresa)."""
    path = _ruta_log(nombre, sufijo, 'png')
    page.screenshot(path=str(path))
    logger.info(f"Screenshot guardado en: {path}")
    return path


def dump_html(page: Page, nombre: str, sufijo: str = '') -> Path:
    """Guarda el HTML actual de la página en logs/, con el mismo esquema de nombres que screenshot()."""
    path = _ruta_log(nombre, sufijo, 'html')
    path.write_text(page.content(), encoding='utf-8')
    logger.info(f"HTML guardado en: {path}")
    return path


def esperar_red_best_effort(page: Page, timeout: int = 10000) -> None:
    """
    Espera 'load' y luego intenta 'networkidle' sin abortar si no llega.
    El portal de ARCA hace requests periódicos después del login, por lo
    que 'networkidle' a veces nunca se alcanza aunque la página esté lista.
    """
    page.wait_for_load_state("load", timeout=config.BROWSER_TIMEOUT)
    try:
        page.wait_for_load_state("networkidle", timeout=timeout)
    except PlaywrightTimeoutError:
        logger.info(f"'networkidle' no alcanzado en {timeout}ms; se continúa (URL: {page.url})")


def primer_visible(page: Page, selectores: list[str], timeout: int = 2000) -> Locator | None:
    """
    Devuelve el primer locator visible entre varios selectores alternativos,
    o None si ninguno aparece. Hace al código más tolerante a cambios del sitio.
    """
    for selector in selectores:
        try:
            locator = page.locator(selector).first
            if locator.is_visible(timeout=timeout):
                logger.info(f"Elemento encontrado con selector: {selector}")
                return locator
        except Exception:
            continue
    return None
