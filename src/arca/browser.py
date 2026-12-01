"""
Lanzamiento del navegador Chromium con la configuración común a todos los
servicios de ARCA (user agent y medidas para no ser detectado como bot).
"""

import logging

from playwright.sync_api import Browser, BrowserContext, Playwright

from src import config

logger = logging.getLogger(__name__)


def lanzar_navegador(playwright: Playwright, headless: bool = None) -> tuple[Browser, BrowserContext]:
    """
    Lanza Chromium y crea un contexto listo para navegar ARCA.

    Returns:
        (browser, context)
    """
    if headless is None:
        headless = config.BROWSER_HEADLESS

    browser = playwright.chromium.launch(
        # channel="chrome",
        headless=headless,
        args=['--disable-blink-features=AutomationControlled']
    )
    context = browser.new_context(user_agent=config.BROWSER_USER_AGENT)
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
    )
    logger.info(f"Navegador Chrome iniciado (headless={headless})")
    return browser, context
