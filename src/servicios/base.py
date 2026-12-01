"""
Clase base para los servicios de ARCA.

Un servicio parte de una ArcaSession ya autenticada, abre su propia pestaña
desde "Mis servicios" y define cómo esperar a que esté listo y cómo
seleccionar el representado (cada servicio lo hace de forma distinta).
"""

from abc import ABC, abstractmethod
from pathlib import Path

from playwright.sync_api import Page

from src.arca import ArcaSession, pagina


class ServicioArca(ABC):
    #: Texto de la tarjeta (h3) del servicio en "Mis servicios", ej. "PORTAL IVA"
    NOMBRE_PORTAL: str = None

    def __init__(self, session: ArcaSession):
        if not self.NOMBRE_PORTAL:
            raise TypeError(f"{type(self).__name__} debe definir NOMBRE_PORTAL")
        self.session = session
        self.page: Page = None
        # Sufijo para los archivos de debug (ej. CUIT del representado activo),
        # para no pisar los de otra empresa procesada en la misma corrida.
        self.log_suffix = ''

    def abrir(self) -> Page:
        """Abre el servicio en una pestaña nueva y espera a que esté listo."""
        self.page = self.session.abrir_servicio(self.NOMBRE_PORTAL)
        self._esperar_listo()
        return self.page

    def _requiere_abierto(self) -> None:
        if not self.page:
            raise Exception(f"El servicio {self.NOMBRE_PORTAL} no está abierto: llamar a abrir() primero")

    @abstractmethod
    def _esperar_listo(self) -> None:
        """Espera a que la pestaña del servicio termine de inicializarse."""

    @abstractmethod
    def seleccionar_representado(self, cuit: str) -> None:
        """Deja activo al representado 'cuit' dentro del servicio."""

    # ── Debug ────────────────────────────────────────────────────────
    def screenshot(self, nombre: str) -> Path:
        return pagina.screenshot(self.page, nombre, self.log_suffix)

    def dump_html(self, nombre: str) -> Path:
        return pagina.dump_html(self.page, nombre, self.log_suffix)

    def close(self) -> None:
        """Cierra la pestaña del servicio (la sesión de ARCA sigue abierta)."""
        if self.page:
            try:
                self.page.close()
            except Exception:
                pass
            self.page = None
