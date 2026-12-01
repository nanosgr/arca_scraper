# Guía de bibliotecas Python del ARCA Scraper

Esta guía resume las bibliotecas que usa `arca_scraper` para autenticarse en ARCA (ex-AFIP), recorrer el sitio y descargar el Libro de Compras. Cada sección indica para qué sirve la biblioteca, dónde se usa en el proyecto y trae un ejemplo mínimo.

## Resumen

| Biblioteca | Versión | Rol en el proyecto | Dónde se usa |
|---|---|---|---|
| **playwright** | 1.41.1 | Abre un navegador real: login, navegación y descargas | `src/arca/`, `src/servicios/portal_iva/servicio.py` |
| **python-dotenv** | 1.0.0 | Lee las credenciales del archivo `.env` | `src/config.py` |
| **requests** | 2.31.0 | Llama a la API REST del Portal IVA reutilizando la sesión del navegador, y sube el CSV a Odoo | `src/arca/http.py`, `src/servicios/portal_iva/api.py`, `src/odoo_uploader.py` |
| **certifi** | (sin fijar) | Provee el bundle de CA para validar SSL | `src/arca/http.py` |
| pandas | 2.2.0 | Está instalada pero **el código no la usa** | — |

Además se usan módulos de la biblioteca estándar: `json` (para `config/empresas.json`), `zipfile` (para extraer el CSV), `logging` y `pathlib`.

**Flujo general:**

```
.env ──dotenv──▶ config.py ──▶ Playwright (login + Portal IVA)
                                  │ cookies (JSESSIONID)
                                  ▼
                         requests (API REST: cambiar de representado)
                                  │
                                  ▼
                 Playwright (Libro Compras → descarga del ZIP/CSV)
                                  │
                                  ▼
                         requests (subida a Odoo, opcional)
```

---

## Estructura: acceso común + servicios

El login y la apertura de servicios están en `ArcaSession` (`src/arca/`). Cada servicio hereda de `ServicioArca` (`src/servicios/base.py`) y parte de esa sesión:

```python
from pathlib import Path
from src.arca import ArcaSession
from src.servicios.portal_iva import PortalIVA

with ArcaSession() as arca:                  # lanza Chromium y hace el login
    iva = PortalIVA(arca)
    iva.abrir()                              # Ver todos → "PORTAL IVA" → pestaña nueva
    iva.descargar_libro_compras("30-12345678-9", Path("data/libro.csv"))
```

---

## 1. Playwright: automatización del navegador

Es la biblioteca principal. Maneja Chromium para hacer lo mismo que haría una persona: completar el login en dos pasos (primero el CUIT, después la clave), hacer clic en los botones, esperar a que cargue la SPA y capturar descargas.

**Características principales**
- API síncrona (`playwright.sync_api`), sin necesidad de `asyncio`.
- Los **locators** esperan solos a que el elemento esté listo y admiten selectores CSS y de texto, por ejemplo `button:has-text("Ingresar")`.
- Ofrece esperas explícitas: `wait_for_load_state`, `wait_for_url` y `wait_for_selector`.
- `context.expect_page()` captura las pestañas nuevas (el Portal IVA se abre en una).
- `page.expect_download()` y `download.save_as()` capturan y guardan archivos.
- `context.cookies()` sirve para pasar la sesión autenticada a `requests`.
- `page.screenshot()` y `page.content()` se usan para depurar errores (se guardan en `logs/`).
- Para reducir la detección del bot se usan un *user agent* propio, `--disable-blink-features=AutomationControlled` y la ocultación de `navigator.webdriver`.

**Instalación**
```bash
pip install playwright==1.41.1
playwright install chromium
```

**Ejemplo: login y descarga**
```python
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False,
                                args=["--disable-blink-features=AutomationControlled"])
    context = browser.new_context(user_agent="Mozilla/5.0 ... Chrome/124.0.0.0 Safari/537.36")
    context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    page = context.new_page()

    # Login en dos pasos
    page.goto("https://auth.afip.gob.ar/contribuyente_/login.xhtml")
    page.locator('input[id*="username"]').first.fill(CUIT)
    page.locator('button:has-text("Ingresar")').first.click()
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button:has-text("Ingresar")').first.click()
    page.wait_for_load_state("load")

    # Servicio que se abre en una pestaña nueva
    with context.expect_page() as info:
        page.locator('h3:has-text("PORTAL IVA")').first.click()
    iva = info.value
    iva.wait_for_url("**/iva/#/init*", timeout=60000)

    # Descarga de un archivo
    with iva.expect_download(timeout=60000) as dl:
        iva.locator('button[title="Exportar como CSV"]').click()
    dl.value.save_as("data/libro_compras.zip")

    browser.close()
```

**Consejos**
- El portal hace peticiones periódicas, así que `networkidle` puede no llegar nunca. Conviene esperar primero `load` y tratar `networkidle` como opcional, atrapando `TimeoutError` (es lo que hace `esperar_red_best_effort` en `src/arca/pagina.py`).
- Probar varios selectores alternativos (`primer_visible` en `src/arca/pagina.py`) hace que el código resista mejor los cambios del sitio.

---

## 2. python-dotenv: credenciales

Carga las variables de `.env` en `os.environ`, de modo que la clave no aparece en el código. `.env` está en `.gitignore`.

**Variables del proyecto:** `ARCA_CUIT` y `ARCA_PASSWORD` (cuenta gestora o apoderada), `ODOO_UPLOAD_URL` y `ODOO_API_TOKEN` (opcionales) y `BROWSER_HEADLESS`.

```python
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")
ARCA_CUIT = os.getenv("ARCA_CUIT")
ARCA_PASSWORD = os.getenv("ARCA_PASSWORD")
if not ARCA_CUIT or not ARCA_PASSWORD:
    raise ValueError("Completar ARCA_CUIT y ARCA_PASSWORD en .env")
```

Las empresas representadas (CUIT, nombre y `odoo_company_id`) no van en `.env`: se leen de `config/empresas.json` con `json`.

---

## 3. requests: API REST y subida de archivos

El proyecto usa un **enfoque híbrido**. Playwright hace el login y `requests` reutiliza las cookies de esa sesión para llamar directamente a la API del Portal IVA. Así se cambia de representado (empresa) con una sola llamada HTTP, sin recorrer menús.

**Características principales**
- `requests.Session()` mantiene las cookies y los headers entre una llamada y otra.
- `raise_for_status()` lanza una excepción ante respuestas HTTP con error.
- El parámetro `files=` permite subir archivos con `multipart/form-data`.

**Ejemplo: reutilizar la sesión del navegador**
```python
import requests

cookies = {c["name"]: c["value"] for c in context.cookies()
           if "siapweb" in c.get("domain", "")}

s = requests.Session()
s.cookies.update(cookies)
s.headers.update({
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://siapweb.cloud.afip.gob.ar/iva/",
    "Origin": "https://siapweb.cloud.afip.gob.ar",
})
s.verify = "src/certs/ca_bundle.pem"   # ver sección 4

base = "https://siapweb.cloud.afip.gob.ar/iva/api"
s.post(f"{base}/token/relacion/30123456789", data="").raise_for_status()
estado = s.get(f"{base}/app/contribuyente/estado").json()
```

**Ejemplo: subir el CSV a Odoo**
```python
with open(csv_path, "rb") as f:
    r = requests.post(ODOO_UPLOAD_URL,
                      data={"token": ODOO_API_TOKEN, "company_id": 3},
                      files={"file": (csv_path.name, f, "text/csv")},
                      timeout=180)
r.raise_for_status()
print(r.json().get("summary"))
```

Después de cambiar de representado por la API, hay que recargar la SPA en Playwright (lo hace `PortalIVA.seleccionar_representado()`) para que el navegador quede con el mismo estado.

---

## 4. certifi: validación SSL

El servidor `siapweb.cloud.afip.gob.ar` no envía el certificado intermedio de Sectigo. Los navegadores lo consiguen por su cuenta, pero `requests` no. Para validar SSL **sin desactivar la verificación**, el proyecto arma un bundle con las CA de `certifi` más el certificado intermedio.

```python
from pathlib import Path
import certifi

bundle = Path("src/certs/ca_bundle.pem")
bundle.write_text(Path(certifi.where()).read_text() + "\n" +
                  Path("src/certs/sectigo_ov_r36.pem").read_text())
session.verify = str(bundle)
```

No uses `verify=False`: deja la conexión expuesta a ataques de intermediario (MITM).

---

## 5. Biblioteca estándar complementaria

```python
import zipfile
# ARCA entrega el CSV comprimido en un ZIP
with zipfile.ZipFile("data/libro.zip") as zf:
    nombre = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
    Path("data/libro.csv").write_bytes(zf.read(nombre))
```

`logging` escribe a la vez en consola y en `logs/arca_scraper_YYYYMMDD_HHMMSS.log`.

---

## 6. pandas (opcional, no se usa todavía)

Está en `requirements.txt` pero el código no la usa. Sirve para procesar el CSV descargado:

```python
import pandas as pd
df = pd.read_csv("data/libro_compras.csv", sep=";", encoding="latin-1")  # revisar separador y encoding reales
print(df.head())
```

---

## Ejecución

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env          # completar las credenciales
python -m src.servicios.portal_iva   # BROWSER_HEADLESS=true para correr sin interfaz
```

**Códigos de salida:** `0` todo OK · `1` alguna empresa falló · `2` la descarga funcionó pero falló la subida a Odoo.
