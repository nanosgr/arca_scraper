"""
ARCA Scraper - entry point histórico.

Se mantiene por compatibilidad (systemd/cron ejecutan `python -m src.scraper`).
Delega en el servicio Portal IVA; el equivalente directo es:

    python -m src.servicios.portal_iva
"""

import sys

from src.servicios.portal_iva.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
