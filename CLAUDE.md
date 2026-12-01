# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**arca_scraper** is a Python-based web scraper that automates downloading tax receipts (comprobantes recibidos) from the ARCA website (formerly AFIP - Agencia Federal de Ingresos Públicos, Argentina's federal tax agency).

The scraper uses Playwright to:
1. Authenticate with CUIT (tax ID) and password (shared ARCA session)
2. Open an ARCA service from "Mis servicios" (currently: Portal IVA)
3. For each represented company: select it, import receipts from ARCA and download the Libro de Compras CSV
4. Optionally upload the CSV to Odoo (`l10n_ar_import_arca_excel`)

## Technology Stack

- **Python 3.12** (venv in `env/`)
- **Playwright**: Browser automation for handling login and navigation
- **python-dotenv**: Secure credential management via .env files
- **requests + certifi**: REST calls reusing the browser session cookies, Odoo upload
- **pandas**: CSV data processing (installed but not yet actively used)

## Architecture

The ARCA access (login → home → open a service) is separated from the
service-specific logic, so new services reuse the same login.

### Core Modules

- **src/config.py**: URLs, credentials (.env), directories, Playwright settings, `EMPRESAS` (config/empresas.json)
- **src/arca/** — common ARCA access:
  - `session.py`: `ArcaSession` (context manager). `login()`, `abrir_servicio(nombre_portal) -> Page` (Ver todos → `h3` card → new tab), `cookies(filtro_dominio)`
  - `browser.py`: `lanzar_navegador()` (Chromium + anti-detection)
  - `pagina.py`: `screenshot`, `dump_html`, `esperar_red_best_effort`, `primer_visible` (receive a `Page`)
  - `http.py`: `crear_sesion_http(cookies, headers)` with CA bundle (certifi + `src/certs/` intermediate)
- **src/servicios/base.py**: `ServicioArca` ABC — `NOMBRE_PORTAL`, `abrir()`, abstract `_esperar_listo()` and `seleccionar_representado(cuit)`, debug helpers with `log_suffix`
- **src/servicios/portal_iva/**: `PortalIVA` service (`servicio.py`), `IVAApiClient` REST client (`api.py`), entry point (`__main__.py`: per-company loop, Odoo upload, summary, exit codes)
- **src/odoo_uploader.py**: uploads the CSV to Odoo
- **src/scraper.py**: backward-compatible entry point (systemd/cron), delegates to `portal_iva`
- **src/downloader.py**: legacy "Mis Comprobantes" downloader, not used

### Data Flow (Portal IVA)

1. `ArcaSession.__enter__` launches Chromium and runs `login()`
2. `PortalIVA(arca).abrir()` opens "PORTAL IVA" in a new tab and waits for `#/init`
3. Períodos fiscales (`portal_iva/periodo.py`): up to day `IVA_DIA_CORTE` (default 10) both previous and current month, then only the current one; `IVA_PERIODO=MM/AAAA[,MM/AAAA]` forces them
4. Per company and período (chronological): `descargar_libro_compras(cuit, destino, periodo)` → `seleccionar_representado` (REST `token/relacion/{cuit}` + SPA reload) → nueva declaración → select período in the combo → Registración → Libro Compras → importar desde ARCA → CSV (ZIP extracted)
5. Upload to Odoo if configured; CSV in `data/libro_compras_<cuit>_<AAAAMM>_<ts>.csv`, logs in `logs/`
6. Exit code: 0 OK · 1 some download failed · 2 download OK but Odoo failed. A período blocked by ARCA (`DeclaracionBloqueada`: open draft of another período, ARCA allows one per company) is a warning if that company downloaded another período, a failure otherwise

### Adding a new service

```python
from src.servicios.base import ServicioArca

class MiServicio(ServicioArca):
    NOMBRE_PORTAL = "TEXTO DE LA TARJETA EN MIS SERVICIOS"
    def _esperar_listo(self): self.page.wait_for_load_state("load")
    def seleccionar_representado(self, cuit): ...
```

Put it in `src/servicios/<nombre>/` with its own `__main__.py`. Several services can share one login:

```python
with ArcaSession() as arca:
    iva = PortalIVA(arca); iva.abrir()
    otro = MiServicio(arca); otro.abrir()   # same session, new tab
```

## Development Commands

### Initial Setup

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or
venv\Scripts\activate  # Windows

# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers
playwright install chromium

# Configure credentials
cp .env.example .env
# Edit .env with real CUIT and password
```

### Running the Scraper

```bash
# Portal IVA: Libro de Compras of every company in config/empresas.json
python -m src.servicios.portal_iva

# Backward-compatible alias (used by systemd/cron)
python -m src.scraper

# Run from project root
cd /home/sebastian/Documentos/Proyectos/varios/arca_scraper
python -m src.scraper
```

### Testing and Debugging

- **Headless mode**: `BROWSER_HEADLESS=true` in `.env` (or environment) for execution without UI
- **Visual debugging**: Default is `BROWSER_HEADLESS=false` to watch the browser navigate
- **Error screenshots**: Automatically saved to `logs/` when operations fail
- **Logs**: All execution logs saved to `logs/arca_scraper_YYYYMMDD_HHMMSS.log`

## Important Files and Directories

- **.env**: Contains ARCA credentials (NEVER commit this file - protected by .gitignore)
- **data/**: Downloaded CSV files stored here with timestamp naming
- **logs/**: Execution logs and error screenshots
- **src/config.py**: Modify timeouts, URLs, or toggle headless mode here

## Configuration Notes

### Credentials Security

- Credentials stored in `.env` file (git-ignored)
- Format: `ARCA_CUIT=20123456789` and `ARCA_PASSWORD=password`
- Loaded via python-dotenv at runtime
- Never hardcode credentials in source files

### URLs (as of implementation)

- Login: `https://auth.afip.gob.ar/contribuyente_/login.xhtml`
- Portal IVA: `https://siapweb.cloud.afip.gob.ar/iva/` (REST API under `/iva/api`), Libro IVA at `liva.afip.gob.ar`
- Mis Comprobantes (legacy downloader.py): `https://fes.afip.gob.ar/mcmp/jsp/setearContribuyente.do?idContribuyente=0`
- Comprobantes Recibidos: `https://fes.afip.gob.ar/mcmp/jsp/comprobantesRecibidos.do`

### HTML Selectors

The scraper uses CSS selectors to locate page elements. If ARCA updates their website structure, selectors may need adjustment in:
- `src/arca/session.py`: login form fields/buttons (`*_SELECTORES` lists), "Ver todos" link
- `src/servicios/portal_iva/servicio.py`: Portal IVA / Libro Compras buttons and modals

Check error screenshots in `logs/` to debug selector issues.

## Common Modifications

### Adjust Timeouts

In `src/config.py`:
```python
BROWSER_TIMEOUT = 30000  # milliseconds
DOWNLOAD_TIMEOUT = 60000  # milliseconds
```

## Maintenance Considerations

1. **Website Changes**: ARCA may update their site structure, requiring selector updates
2. **Authentication Flow**: Multi-factor auth or captcha would require architectural changes
3. **Rate Limiting**: Currently no delay between requests - add if needed
4. **Error Handling**: Screenshots saved automatically for debugging failed operations
