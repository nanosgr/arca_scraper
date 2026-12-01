"""
Sesión autenticada en ARCA (ex-AFIP).

Encapsula lo común a todos los servicios: lanzar el navegador, hacer el
login con CUIT y clave, y abrir un servicio desde "Mis servicios". Cada
servicio (ver src/servicios/) parte de una ArcaSession y sigue su propio flujo.

Uso:
    with ArcaSession() as arca:
        page = arca.abrir_servicio("PORTAL IVA")
"""

import logging
import time

from playwright.sync_api import BrowserContext, Page, sync_playwright

from src import config
from src.arca import pagina
from src.arca.browser import lanzar_navegador

logger = logging.getLogger(__name__)

CUIT_SELECTORES = [
    'input[id*="username"]',
    'input[name*="username"]',
    'input[type="text"]',
    'input[placeholder*="CUIT"]',
    'input[placeholder*="usuario"]',
    '#F1\\:username',
    'input.form-control',
]

PASSWORD_SELECTORES = [
    'input[type="password"]',
    'input[id*="password"]',
    'input[name*="password"]',
    '#F1\\:password',
    'input[placeholder*="clave"]',
    'input[placeholder*="contraseña"]',
    'input[placeholder*="Clave"]',
]

BOTON_INGRESAR_SELECTORES = [
    'button:has-text("Ingresar")',
    'input[type="submit"]',
    'button[type="submit"]',
    'input[value*="Ingresar"]',
    'button.btn-primary',
    'button.btn',
]

BOTON_LOGIN_FINAL_SELECTORES = [
    'button:has-text("Ingresar")',
    'input[type="submit"]',
    'button[type="submit"]',
    'input[value*="Ingresar"]',
    'button:has-text("Entrar")',
    'button.btn-primary',
    'button.btn',
]

MIS_SERVICIOS_LINK = 'a[href="/portal/app/mis-servicios"]'


class ArcaSession:
    """Navegador autenticado en ARCA, compartible entre varios servicios."""

    def __init__(self, cuit: str = None, password: str = None, headless: bool = None):
        self.cuit = cuit or config.ARCA_CUIT
        self.password = password or config.ARCA_PASSWORD
        self.headless = config.BROWSER_HEADLESS if headless is None else headless

        self._playwright_cm = None
        self.playwright = None
        self.browser = None
        self.context: BrowserContext = None
        self.home: Page = None          # pestaña principal (portal de servicios)
        self._url_home: str = None      # URL del portal tras el login

    # ── Ciclo de vida ────────────────────────────────────────────────
    def __enter__(self) -> "ArcaSession":
        self.iniciar()
        try:
            self.login()
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def iniciar(self) -> None:
        """Arranca Playwright y el navegador (sin hacer login)."""
        logger.info("Iniciando navegador con Playwright...")
        config.LOGS_DIR.mkdir(exist_ok=True)
        self._playwright_cm = sync_playwright()
        self.playwright = self._playwright_cm.__enter__()
        self.browser, self.context = lanzar_navegador(self.playwright, self.headless)

    def close(self) -> None:
        """Cierra pestañas, contexto, navegador y Playwright, ignorando errores de cierre."""
        for nombre, accion in (
            ("contexto", lambda: self.context and self.context.close()),
            ("navegador", lambda: self.browser and self.browser.close()),
            ("playwright", lambda: self._playwright_cm and self._playwright_cm.__exit__(None, None, None)),
        ):
            try:
                accion()
            except Exception as e:
                logger.debug(f"Error al cerrar {nombre} (puede ser ignorado): {e}")
        if self.browser:
            logger.info("Navegador cerrado")
        self.context = self.browser = self.playwright = self._playwright_cm = None
        self.home = None

    # ── Login ────────────────────────────────────────────────────────
    def login(self) -> Page:
        """
        Realiza el login en dos pasos (CUIT → Ingresar → clave → Ingresar).
        Deja self.home en el portal de servicios de ARCA.

        Raises:
            Exception: si el login falla
        """
        if not self.context:
            raise Exception("El navegador no está iniciado: usar 'with ArcaSession()' o llamar a iniciar()")

        logger.info("Iniciando proceso de login en ARCA...")
        page = self.context.new_page()
        self.home = page

        try:
            logger.info(f"Navegando a {config.ARCA_LOGIN_URL}")
            page.goto(config.ARCA_LOGIN_URL, timeout=config.BROWSER_TIMEOUT)

            logger.info("Esperando formulario de login...")
            page.wait_for_load_state("networkidle")
            # Esperar un momento adicional para que el modal se muestre completamente
            time.sleep(2)
            pagina.screenshot(page, 'login_initial')

            # PASO 1: CUIT
            logger.info("Buscando campo de CUIT...")
            cuit_input = pagina.primer_visible(page, CUIT_SELECTORES)
            if not cuit_input:
                raise Exception("No se pudo encontrar el campo de CUIT")

            logger.info(f"Ingresando CUIT: {self.cuit}")
            cuit_input.click()
            cuit_input.fill(self.cuit)
            pagina.screenshot(page, 'login_after_cuit')

            logger.info("Buscando primer botón Ingresar (para enviar CUIT)...")
            first_button = pagina.primer_visible(page, BOTON_INGRESAR_SELECTORES)
            if not first_button:
                raise Exception("No se pudo encontrar el primer botón Ingresar")
            logger.info("Haciendo clic en primer botón Ingresar...")
            first_button.click()

            # PASO 2: clave
            logger.info("Esperando que aparezca el campo de password...")
            time.sleep(3)
            page.wait_for_load_state("networkidle", timeout=config.BROWSER_TIMEOUT)
            pagina.screenshot(page, 'login_password_screen')

            logger.info("Buscando campo de password...")
            password_input = pagina.primer_visible(page, PASSWORD_SELECTORES, timeout=5000)
            if not password_input:
                raise Exception("No se pudo encontrar el campo de password después de enviar el CUIT")

            logger.info("Ingresando password...")
            password_input.click()
            password_input.fill(self.password)
            pagina.screenshot(page, 'login_before_final_click')

            # PASO 3: botón final
            logger.info("Buscando botón final de login...")
            final_button = pagina.primer_visible(page, BOTON_LOGIN_FINAL_SELECTORES)
            if not final_button:
                raise Exception("No se pudo encontrar el botón final de login")
            logger.info("Haciendo clic en botón final de login...")
            final_button.click()

            logger.info("Esperando respuesta de autenticación...")
            pagina.esperar_red_best_effort(page)
            time.sleep(2)
            pagina.screenshot(page, 'login_after')

            current_url = page.url
            logger.info(f"URL actual después del login: {current_url}")
            if config.ARCA_LOGIN_URL in current_url:
                raise Exception("Login fallido: la página no redirigió fuera del formulario de login")

            self._url_home = current_url
            logger.info("Login exitoso!")
            return page

        except Exception as e:
            logger.error(f"Error durante el login: {str(e)}")
            try:
                pagina.screenshot(page, 'login_error')
            except Exception:
                pass
            raise

    # ── Servicios ────────────────────────────────────────────────────
    def abrir_servicio(self, nombre_portal: str) -> Page:
        """
        Abre un servicio desde "Mis servicios" y devuelve su pestaña nueva.

        Flujo: (volver a la home si hace falta) → "Ver todos" →
        clic en la tarjeta cuyo h3 contiene 'nombre_portal' → pestaña nueva.

        Args:
            nombre_portal: texto de la tarjeta del servicio, ej. "PORTAL IVA"
        """
        if not self.home or not self._url_home:
            raise Exception("Debe realizar login primero")

        page = self.home
        try:
            # Si un servicio anterior dejó la home en otra URL, volver al portal
            if not page.locator(MIS_SERVICIOS_LINK).first.is_visible():
                logger.info(f"Volviendo a la home del portal: {self._url_home}")
                page.goto(self._url_home, timeout=config.BROWSER_TIMEOUT)
                pagina.esperar_red_best_effort(page)

            logger.info("Buscando link 'Ver todos' para ir a mis-servicios...")
            ver_todos = page.locator(MIS_SERVICIOS_LINK).first
            ver_todos.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)
            ver_todos.click()
            pagina.esperar_red_best_effort(page)
            time.sleep(2)
            pagina.screenshot(page, 'mis_servicios')
            logger.info(f"URL actual: {page.url}")

            logger.info(f"Buscando servicio '{nombre_portal}'...")
            tarjeta = page.locator(f'h3:has-text("{nombre_portal}")').first
            tarjeta.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            with self.context.expect_page() as new_page_info:
                tarjeta.click()
                logger.info(f"Clic en '{nombre_portal}' realizado")

            nueva = new_page_info.value
            logger.info(f"[{nombre_portal}] URL inicial capturada: {nueva.url}")
            self._registrar_listeners(nueva, nombre_portal)
            return nueva

        except Exception as e:
            logger.error(f"Error al abrir el servicio '{nombre_portal}': {str(e)}")
            pagina.screenshot(page, 'navigation_error')
            raise

    @staticmethod
    def _registrar_listeners(page: Page, etiqueta: str) -> None:
        """Loguea navegaciones, errores JS y requests fallidos de la pestaña del servicio."""
        page.on(
            "framenavigated",
            lambda frame: logger.info(f"[{etiqueta} NAVIGATE] {frame.url}") if frame == page.main_frame else None
        )
        page.on("pageerror", lambda err: logger.error(f"[{etiqueta} JS ERROR] {err}"))
        page.on("requestfailed", lambda req: logger.error(
            f"[{etiqueta} REQUEST FAILED] {req.method} {req.url} — {req.failure}"))

    def cookies(self, filtro_dominio: str = None) -> dict:
        """
        Cookies del contexto del navegador como dict {nombre: valor}, opcionalmente
        filtradas por dominio (ej. "siapweb"). Sirven para crear_sesion_http().
        """
        resultado = {
            c["name"]: c["value"]
            for c in self.context.cookies()
            if not filtro_dominio or filtro_dominio in c.get("domain", "")
        }
        logger.info(f"Cookies extraídas ({filtro_dominio or 'todas'}): {list(resultado.keys())}")
        return resultado
