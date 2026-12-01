"""
Servicio Portal IVA (siapweb.cloud.afip.gob.ar → liva.afip.gob.ar).

Flujo para descargar el Libro de Compras de un representado:
    seleccionar_representado → ingresar_nueva_declaracion → seleccionar_periodo →
    ingresar_periodo →
    ingresar_registro_declaracion → navegar_libro_compras → importar_desde_arca →
    descargar_csv_libro_compras
(encadenado en descargar_libro_compras()).
"""

import logging
import time
import zipfile
from pathlib import Path

from src import config
from src.servicios.base import ServicioArca
from src.servicios.portal_iva.api import DOMINIO_COOKIES, IVAApiClient

logger = logging.getLogger(__name__)


class DeclaracionBloqueada(Exception):
    """ARCA no deja abrir la declaración (p. ej. borrador sin presentar de otro período)."""


class PortalIVA(ServicioArca):
    NOMBRE_PORTAL = "PORTAL IVA"

    def __init__(self, session):
        super().__init__(session)
        self._api: IVAApiClient = None

    def _esperar_listo(self) -> None:
        """Espera a que la SPA del Portal IVA complete su inicialización y llegue a #/init."""
        logger.info("Esperando que la SPA navegue a #/init...")
        self.page.wait_for_url("**/iva/#/init*", timeout=config.DOWNLOAD_TIMEOUT)
        logger.info(f"SPA inicializada. URL: {self.page.url}")
        self.screenshot('iva_inicio')

    @property
    def api(self) -> IVAApiClient:
        """Cliente REST del Portal IVA con las cookies (JSESSIONID) del navegador."""
        if self._api is None:
            self._requiere_abierto()
            self._api = IVAApiClient(self.session.cookies(DOMINIO_COOKIES))
        return self._api

    # ── Representado ─────────────────────────────────────────────────
    def seleccionar_representado(self, cuit: str) -> None:
        """Selecciona el representado vía API REST y sincroniza la SPA en el navegador."""
        self._requiere_abierto()
        self.log_suffix = cuit.replace("-", "")
        self.api.seleccionar_representado(cuit)
        self._sync_post_relacion()

    def _sync_post_relacion(self) -> None:
        """
        Después de seleccionar el representado vía API REST, recarga el Portal IVA
        en Playwright para sincronizar el estado de la SPA.
        """
        try:
            logger.info("Sincronizando Portal IVA tras cambio de representado...")
            self.page.goto(config.ARCA_IVA_URL, timeout=config.BROWSER_TIMEOUT)
            self.page.wait_for_url("**/iva/#/init*", timeout=config.DOWNLOAD_TIMEOUT)
            time.sleep(1)

            self.screenshot('representado_activo')
            logger.info(f"URL sincronizada: {self.page.url}")

        except Exception as e:
            logger.error(f"Error al sincronizar Portal IVA: {str(e)}")
            self.screenshot('sync_error')
            raise

    # ── Flujo completo ───────────────────────────────────────────────
    def descargar_libro_compras(self, cuit: str, destino: Path, periodo: str) -> Path:
        """
        Selecciona 'cuit' como representado y descarga su Libro de Compras
        del 'periodo' (MM/AAAA), importando antes desde ARCA, en 'destino'.

        Returns:
            Path: ruta del CSV guardado
        """
        self.seleccionar_representado(cuit)
        self.ingresar_nueva_declaracion()
        self.seleccionar_periodo(periodo)
        self.ingresar_periodo()
        self.ingresar_registro_declaracion()
        self.navegar_libro_compras()
        self.importar_desde_arca()
        return self.descargar_csv_libro_compras(destino)

    # ── Pasos ────────────────────────────────────────────────────────
    def ingresar_nueva_declaracion(self) -> None:
        """En el Portal IVA, hace clic en el botón "Ingresar" de Nueva declaración jurada."""
        self._requiere_abierto()
        try:
            logger.info("Esperando botón 'Ingresar' de Nueva declaración jurada...")
            boton = self.page.locator('button[aria-label*="nueva.declaracion"]').first
            boton.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            logger.info("Haciendo clic en 'Ingresar'...")
            boton.click()

            logger.info("Esperando que carguen los períodos disponibles...")
            self.page.wait_for_selector(
                'text="Buscando períodos disponibles ..."',
                state="hidden",
                timeout=config.DOWNLOAD_TIMEOUT
            )
            logger.info("Períodos cargados.")

            self.screenshot('nueva_declaracion')
            logger.info(f"URL actual: {self.page.url}")

        except Exception as e:
            logger.error(f"Error al ingresar a Nueva declaración jurada: {str(e)}")
            self.screenshot('nueva_declaracion_error')
            raise

    def seleccionar_periodo(self, periodo: str) -> None:
        """
        Elige 'periodo' (MM/AAAA) en el combo "Seleccioná un período fiscal".
        El combo trae por defecto el mes en curso; si el período pedido no está
        entre las opciones (p. ej. ya presentado), falla listando las disponibles.
        """
        self._requiere_abierto()
        try:
            combo = self.page.locator('select').first
            combo.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            opciones = [t.strip() for t in combo.locator('option').all_inner_texts()]
            if periodo not in opciones:
                raise Exception(
                    f"El período {periodo} no está disponible en el Portal IVA "
                    f"(opciones: {', '.join(opciones) or 'ninguna'})"
                )

            logger.info(f"Seleccionando período fiscal {periodo}...")
            combo.select_option(label=periodo)
            self.screenshot('periodo_seleccionado')

        except Exception as e:
            logger.error(f"Error al seleccionar período: {str(e)}")
            self.screenshot('seleccionar_periodo_error')
            raise

    def ingresar_periodo(self) -> None:
        """
        Confirma el período seleccionado haciendo clic en "Ingresar" (aria-label
        validar.periodo). El resultado es el panel "Registración y declaración".
        """
        self._requiere_abierto()
        try:
            logger.info("Esperando botón 'Ingresar' para validar período...")
            boton = self.page.locator('button[aria-label*="validar.periodo"]').first
            boton.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            logger.info("Haciendo clic en 'Ingresar' (validar período)...")
            boton.click()

            logger.info("Esperando panel 'Registración y declaración'...")
            self.page.wait_for_selector(
                'button[aria-label*="home.liva"]',
                state="visible",
                timeout=config.BROWSER_TIMEOUT
            )

            self.screenshot('panel_declaracion')
            logger.info(f"URL actual: {self.page.url}")

        except Exception as e:
            logger.error(f"Error al validar período: {str(e)}")
            self.screenshot('ingresar_periodo_error')
            raise

    def ingresar_registro_declaracion(self) -> None:
        """
        Hace clic en "Ingresar" de "Registración y declaración" (aria-label home.liva).
        Navega de siapweb.cloud.afip.gob.ar al Libro IVA en liva.afip.gob.ar.
        """
        self._requiere_abierto()
        try:
            logger.info("Esperando botón 'Ingresar' de Registración y declaración...")
            boton = self.page.locator('button[aria-label*="home.liva"]').first
            boton.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            logger.info("Haciendo clic en 'Ingresar' (navegará a liva.afip.gob.ar)...")
            boton.click()
            self.page.wait_for_url("**/liva/jsp/**", timeout=config.DOWNLOAD_TIMEOUT)
            self.page.wait_for_load_state("networkidle", timeout=config.BROWSER_TIMEOUT)

            self.screenshot('libro_compras')
            logger.info(f"URL actual: {self.page.url}")

        except Exception as e:
            logger.error(f"Error al ingresar a Registración y declaración: {str(e)}")
            self.screenshot('ingresar_registro_error')
            raise

    def navegar_libro_compras(self) -> None:
        """
        En la página inicial de liva.afip.gob.ar, hace clic en el panel
        "Libro Compras" para ir a verCompras.do?t=21 con la tabla de comprobantes.
        """
        self._requiere_abierto()
        try:
            # ARCA a veces bloquea la generación de una nueva declaración si
            # hay un borrador sin presentar de otro período (panel de error
            # en mostrarMenu.do en vez del panel con 'Libro Compras'). Se
            # detecta de entrada para fallar al instante con el motivo real,
            # en vez de esperar 30s por un botón que nunca va a aparecer.
            error_panel = self.page.locator('.panel-danger .panel-body').first
            if error_panel.count() > 0 and error_panel.is_visible():
                mensaje = error_panel.inner_text().strip()
                raise DeclaracionBloqueada(f"ARCA bloqueó la generación de la declaración: {mensaje}")

            logger.info("Esperando panel 'Libro Compras'...")
            panel = self.page.locator('#btnLibroCompras').first
            panel.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            logger.info("Haciendo clic en 'Libro Compras'...")
            panel.click()
            self.page.wait_for_url("**/verCompras.do*", timeout=config.BROWSER_TIMEOUT)
            self.page.wait_for_load_state("networkidle", timeout=config.BROWSER_TIMEOUT)

            self.screenshot('ver_compras')
            logger.info(f"URL actual: {self.page.url}")

        except Exception as e:
            logger.error(f"Error al navegar a Libro Compras: {str(e)} (URL actual: {self.page.url})")
            self.screenshot('libro_compras_error')
            self.dump_html('libro_compras_error')
            raise

    def importar_desde_arca(self) -> None:
        """
        En la página del Libro Compras, importa comprobantes desde ARCA antes de la descarga:
        1. Abre el dropdown "Importar"
        2. Hace clic en "Importar desde ARCA..."
        3. Selecciona "Reemplazar el comprobante previamente incluído"
        4. Hace clic en "Importar" y espera que finalice
        5. Hace clic en "Actualizar"
        6. Cierra el modal manualmente
        """
        self._requiere_abierto()
        try:
            logger.info("Haciendo clic en el menú desplegable 'Importar'...")
            dropdown_btn = self.page.locator('#btnDropdownImportar')
            dropdown_btn.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)
            dropdown_btn.click()

            logger.info("Haciendo clic en 'Importar desde ARCA'...")
            lnk = self.page.locator('#lnkImportarAFIP')
            lnk.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)
            lnk.click()

            logger.info("Esperando apertura del modal de importación...")
            self.page.wait_for_selector('#contenidoAFIP', state="visible", timeout=config.BROWSER_TIMEOUT)
            time.sleep(1)

            # "Reemplazar el comprobante previamente incluído" (valor 2)
            logger.info("Seleccionando modo 'Reemplazar'...")
            self.page.select_option('#modoImportacionAFIP', '2')

            self.screenshot('importar_modal')

            logger.info("Iniciando importación...")
            btn_importar = self.page.locator('#btnImportarAFIPImportar')
            btn_importar.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)
            btn_importar.click()

            # El botón "Actualizar" está oculto hasta que termina la importación
            logger.info("Esperando que finalice la importación...")
            btn_actualizar = self.page.locator('#btnTareasActualizar button')
            btn_actualizar.wait_for(state="visible", timeout=config.DOWNLOAD_TIMEOUT)
            logger.info("Importación finalizada, botón 'Actualizar' visible")

            self.screenshot('importar_progreso')

            logger.info("Haciendo clic en 'Actualizar'...")
            btn_actualizar.click()
            self.page.wait_for_load_state("networkidle", timeout=config.BROWSER_TIMEOUT)
            logger.info("Actualización completada")

            logger.info("Cerrando modal...")
            close_btn = self.page.locator('#btnTareasCerrar button')
            close_btn.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)
            close_btn.click()
            self.page.wait_for_selector('.modal-backdrop', state="hidden", timeout=config.BROWSER_TIMEOUT)
            logger.info("Modal cerrado")

            self.screenshot('importar_completado')

        except Exception as e:
            logger.error(f"Error durante la importación desde ARCA: {str(e)}")
            self.screenshot('importar_error')
            raise

    def descargar_csv_libro_compras(self, filepath) -> Path:
        """
        En la página del Libro Compras (liva.afip.gob.ar), hace clic en el
        botón CSV, guarda el ZIP descargado y extrae el CSV en 'filepath'.

        Returns:
            Path: Ruta del CSV guardado
        """
        self._requiere_abierto()
        try:
            logger.info("Buscando botón de descarga CSV...")
            csv_boton = self.page.locator('button[title="Exportar como CSV"]').first
            csv_boton.wait_for(state="visible", timeout=config.BROWSER_TIMEOUT)

            logger.info("Iniciando descarga...")
            with self.page.expect_download(timeout=config.DOWNLOAD_TIMEOUT) as download_info:
                csv_boton.click()

            download = download_info.value
            save_path = Path(filepath)
            zip_path = save_path.with_suffix('.zip')
            download.save_as(str(zip_path))
            logger.info(f"Archivo descargado en: {zip_path}")

            with zipfile.ZipFile(zip_path) as zf:
                nombres = zf.namelist()
                logger.info(f"Contenido del zip: {nombres}")
                csv_nombre = next(
                    (n for n in nombres if n.lower().endswith('.csv')),
                    nombres[0]
                )
                with zf.open(csv_nombre) as src, open(str(save_path), 'wb') as dst:
                    dst.write(src.read())

            zip_path.unlink()
            logger.info(f"CSV extraído en: {save_path}")
            return save_path

        except Exception as e:
            logger.error(f"Error al descargar CSV: {str(e)}")
            self.screenshot('csv_download_error')
            raise
