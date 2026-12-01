"""
Entry point del servicio Portal IVA:
descarga el Libro de Compras de cada empresa de config/empresas.json, para
cada período a procesar (ver periodo.py), y si está configurado lo sube a Odoo.

    python -m src.servicios.portal_iva

Códigos de salida: 0 todo OK · 1 algún proceso falló · 2 descarga OK pero falló Odoo.
Un período bloqueado por ARCA (borrador abierto de otro período; ARCA admite
uno solo por empresa) es aviso si la empresa descargó otro período, y falla
si no descargó ninguno.
"""

import logging
import sys
from datetime import datetime
from pathlib import Path

from src import config
from src import odoo_uploader
from src.arca import ArcaSession
from src.servicios.portal_iva import PortalIVA
from src.servicios.portal_iva.periodo import calcular_periodos, compacto, validar_periodos
from src.servicios.portal_iva.servicio import DeclaracionBloqueada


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


def resolver_periodos() -> list:
    """Períodos a procesar: IVA_PERIODO si se forzó, si no según el día de corte."""
    if config.IVA_PERIODO:
        return validar_periodos(config.IVA_PERIODO)
    return calcular_periodos(dia_corte=config.IVA_DIA_CORTE)


def procesar(iva: PortalIVA, empresa, periodo: str, logger):
    """
    Descarga el Libro de Compras de 'empresa' para 'periodo' y, si Odoo está
    configurado, lo sube. No propaga excepciones: main() debe seguir con lo
    que resta si algo falla acá. Devuelve un dict con el resultado para el
    resumen final.

    Si ARCA bloquea la declaración (borrador abierto de otro período) queda
    como 'bloqueado'; main() decide después si es aviso o falla.
    """
    nombre = empresa['nombre']
    cuit = empresa['cuit']
    resultado = {'empresa': nombre, 'cuit': cuit, 'periodo': periodo, 'estado': 'error', 'detalle': None}

    try:
        logger.info(f"--- Procesando: {nombre} ({cuit}) · período {periodo} ---")
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        cuit_limpio = cuit.replace("-", "")
        csv_path = config.DATA_DIR / f"libro_compras_{cuit_limpio}_{compacto(periodo)}_{timestamp}.csv"

        archivo = iva.descargar_libro_compras(cuit, csv_path, periodo)
        logger.info(f"Descarga completada para {nombre} ({periodo}): {archivo}")
        resultado['estado'] = 'descargado'

        if odoo_uploader.is_configured():
            try:
                odoo_uploader.upload_libro_compras(Path(archivo), empresa['odoo_company_id'])
                resultado['estado'] = 'ok'
            except Exception as e:
                logger.error(f"Descarga OK para {nombre} ({periodo}), pero falló la subida a Odoo: {e}")
                resultado['estado'] = 'odoo_error'
                resultado['detalle'] = str(e)
        else:
            resultado['estado'] = 'ok'

    except DeclaracionBloqueada as e:
        logger.warning(f"{nombre} ({cuit}) · {periodo}: bloqueado por ARCA. {e}")
        resultado['estado'] = 'bloqueado'
        resultado['detalle'] = str(e)

    except Exception as e:
        logger.error(f"Error procesando {nombre} ({cuit}) · {periodo}: {e}")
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
        periodos = resolver_periodos()
        origen = "forzado por IVA_PERIODO" if config.IVA_PERIODO else f"día de corte {config.IVA_DIA_CORTE}"
        logger.info(f"Períodos fiscales a procesar: {', '.join(periodos)} ({origen})")

        with ArcaSession() as arca:
            iva = PortalIVA(arca)
            iva.abrir()

            empresas = config.EMPRESAS
            logger.info(f"Empresas a procesar: {len(empresas)}")
            if not odoo_uploader.is_configured():
                logger.info("Integración con Odoo no configurada (ODOO_UPLOAD_URL/ODOO_API_TOKEN); se omite la subida para todas las empresas.")

            # Por empresa, los períodos en orden cronológico (el anterior primero)
            resultados = [
                procesar(iva, empresa, periodo, logger)
                for empresa in empresas
                for periodo in periodos
            ]
            iva.close()

        # ARCA admite un solo borrador abierto por empresa: con dos períodos,
        # que uno quede bloqueado por el borrador del otro es esperable. Solo
        # es falla si la empresa no pudo descargar ningún período.
        descargaron = {r['cuit'] for r in resultados if r['estado'] in ('ok', 'descargado', 'odoo_error')}
        for r in resultados:
            if r['estado'] == 'bloqueado' and r['cuit'] not in descargaron:
                r['estado'] = 'error'

        # ── Resumen final ────────────────────────────────────────────
        ok = [r for r in resultados if r['estado'] == 'ok']
        odoo_error = [r for r in resultados if r['estado'] in ('descargado', 'odoo_error')]
        bloqueados = [r for r in resultados if r['estado'] == 'bloqueado']
        fallidas = [r for r in resultados if r['estado'] == 'error']

        logger.info("=" * 60)
        logger.info(f"Resumen: {len(ok)}/{len(resultados)} descargas OK ({len(empresas)} empresas × {len(periodos)} períodos)")
        for r in odoo_error:
            logger.warning(f"  - {r['empresa']} ({r['cuit']}) · {r['periodo']}: descarga OK, falló Odoo")
        for r in bloqueados:
            logger.warning(f"  - {r['empresa']} ({r['cuit']}) · {r['periodo']}: OMITIDO - {r['detalle']}")
        for r in fallidas:
            logger.error(f"  - {r['empresa']} ({r['cuit']}) · {r['periodo']}: FALLÓ - {r['detalle']}")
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
