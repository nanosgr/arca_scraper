"""
Entry point del servicio Portal IVA:
descarga el Libro de Compras de cada empresa de config/empresas.json y,
si está configurado, lo sube a Odoo.

    python -m src.servicios.portal_iva

Códigos de salida: 0 todo OK · 1 alguna empresa falló · 2 descarga OK pero falló Odoo.
"""

import logging
import sys
from datetime import datetime
from pathlib import Path

from src import config
from src import odoo_uploader
from src.arca import ArcaSession
from src.servicios.portal_iva import PortalIVA


def setup_logging():
    """Configura el sistema de logging (archivo con timestamp en logs/ + consola)"""
    config.LOGS_DIR.mkdir(exist_ok=True)
    log_filename = config.LOGS_DIR / f"arca_scraper_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.FileHandler(log_filename),
            logging.StreamHandler(sys.stdout)
        ]
    )
    return logging.getLogger(__name__)


def procesar_empresa(iva: PortalIVA, empresa, logger):
    """
    Selecciona 'empresa' como representado activo, descarga su Libro de
    Compras y, si Odoo está configurado, lo sube. No propaga excepciones:
    main() debe seguir con la próxima empresa si algo falla acá. Devuelve
    un dict con el resultado para el resumen final.
    """
    nombre = empresa['nombre']
    cuit = empresa['cuit']
    resultado = {'empresa': nombre, 'cuit': cuit, 'estado': 'error', 'detalle': None}

    try:
        logger.info(f"--- Procesando representado: {nombre} ({cuit}) ---")
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        cuit_limpio = cuit.replace("-", "")
        csv_path = config.DATA_DIR / f"libro_compras_{cuit_limpio}_{timestamp}.csv"

        archivo = iva.descargar_libro_compras(cuit, csv_path)
        logger.info(f"Descarga completada para {nombre}: {archivo}")
        resultado['estado'] = 'descargado'

        if odoo_uploader.is_configured():
            try:
                odoo_uploader.upload_libro_compras(Path(archivo), empresa['odoo_company_id'])
                resultado['estado'] = 'ok'
            except Exception as e:
                logger.error(f"Descarga OK para {nombre}, pero falló la subida a Odoo: {e}")
                resultado['estado'] = 'odoo_error'
                resultado['detalle'] = str(e)
        else:
            resultado['estado'] = 'ok'

    except Exception as e:
        logger.error(f"Error procesando {nombre} ({cuit}): {e}")
        resultado['detalle'] = str(e)

    return resultado


def main():
    """Descarga el Libro de Compras de todas las empresas representadas"""
    logger = setup_logging()
    logger.info("=" * 60)
    logger.info("Iniciando ARCA Scraper - Portal IVA")
    logger.info("=" * 60)

    config.DATA_DIR.mkdir(exist_ok=True)

    try:
        with ArcaSession() as arca:
            iva = PortalIVA(arca)
            iva.abrir()

            empresas = config.EMPRESAS
            logger.info(f"Empresas a procesar: {len(empresas)}")
            if not odoo_uploader.is_configured():
                logger.info("Integración con Odoo no configurada (ODOO_UPLOAD_URL/ODOO_API_TOKEN); se omite la subida para todas las empresas.")

            resultados = [procesar_empresa(iva, empresa, logger) for empresa in empresas]
            iva.close()

        # ── Resumen final ────────────────────────────────────────────
        ok = [r for r in resultados if r['estado'] == 'ok']
        odoo_error = [r for r in resultados if r['estado'] in ('descargado', 'odoo_error')]
        fallidas = [r for r in resultados if r['estado'] == 'error']

        logger.info("=" * 60)
        logger.info(f"Resumen: {len(ok)}/{len(resultados)} empresas OK")
        for r in odoo_error:
            logger.warning(f"  - {r['empresa']} ({r['cuit']}): descarga OK, falló Odoo")
        for r in fallidas:
            logger.error(f"  - {r['empresa']} ({r['cuit']}): FALLÓ - {r['detalle']}")
        logger.info("=" * 60)

        if fallidas:
            return 1
        if odoo_error:
            return 2
        return 0

    except Exception as e:
        logger.error("=" * 60)
        logger.error(f"Error durante la ejecución: {str(e)}")
        logger.error("=" * 60)
        return 1


if __name__ == "__main__":
    sys.exit(main())
