# Guía de despliegue en producción con Systemd Timer

Las secciones 1 a 12 describen el despliegue en **Ubuntu 22.04**. Para
**Arch Linux**, ver la [sección 13](#13-despliegue-en-arch-linux), que indica
solo lo que cambia respecto de Ubuntu.

## Índice
1. [Requisitos previos en el servidor](#1-requisitos-previos-en-el-servidor)
2. [Crear usuario dedicado](#2-crear-usuario-dedicado)
3. [Preparar el directorio del proyecto](#3-preparar-el-directorio-del-proyecto)
4. [Clonar e instalar el proyecto](#4-clonar-e-instalar-el-proyecto)
5. [Instalar Playwright y Chromium](#5-instalar-playwright-y-chromium)
6. [Configurar credenciales](#6-configurar-credenciales)
7. [Verificar ejecución manual](#7-verificar-ejecución-manual)
8. [Crear el servicio systemd](#8-crear-el-servicio-systemd)
9. [Crear el timer systemd](#9-crear-el-timer-systemd)
10. [Activar y verificar](#10-activar-y-verificar)
11. [Monitoreo y logs](#11-monitoreo-y-logs)
12. [Mantenimiento](#12-mantenimiento)
13. [Despliegue en Arch Linux](#13-despliegue-en-arch-linux)

---

## 1. Requisitos previos en el servidor

Actualizar el sistema e instalar dependencias base:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-pip python3-venv git
```

Verificar versión de Python (debe ser 3.8 o superior):

```bash
python3 --version
```

---

## 2. Crear usuario dedicado

Crear un usuario sin shell de login para aislar la ejecución del scraper:

```bash
sudo useradd -r -m -d /opt/arca_scraper -s /usr/sbin/nologin arca
```

> `-r`: usuario del sistema | `-m`: crea el home | `-d /opt/arca_scraper`: el home será el directorio del proyecto | `-s /usr/sbin/nologin`: sin acceso interactivo

---

## 3. Preparar el directorio del proyecto

El home del usuario `arca` ya es `/opt/arca_scraper`, pero verificar permisos y crear subdirectorios necesarios:

```bash
sudo mkdir -p /opt/arca_scraper/data
sudo mkdir -p /opt/arca_scraper/logs
sudo chown -R arca:arca /opt/arca_scraper
```

---

## 4. Clonar e instalar el proyecto

Ejecutar como usuario `arca` mediante `sudo -u arca`:

```bash
# Clonar el repositorio en el directorio del proyecto
sudo -u arca git clone <URL_DEL_REPOSITORIO> /opt/arca_scraper

# Crear el entorno virtual
sudo -u arca python3 -m venv /opt/arca_scraper/venv

# Instalar dependencias Python
sudo -u arca /opt/arca_scraper/venv/bin/pip install --upgrade pip
sudo -u arca /opt/arca_scraper/venv/bin/pip install -r /opt/arca_scraper/requirements.txt
```

> Si no usás Git, copiá la carpeta del proyecto con `scp` o `rsync` y luego ajustá los permisos con `sudo chown -R arca:arca /opt/arca_scraper`.

---

## 5. Instalar Playwright y Chromium

Instalar el navegador Chromium dentro del entorno del usuario `arca`:

```bash
# Instalar Chromium para Playwright (como usuario arca)
sudo -u arca /opt/arca_scraper/venv/bin/playwright install chromium

# Instalar dependencias del sistema para Chromium (como root)
sudo /opt/arca_scraper/venv/bin/playwright install-deps chromium
```

> En Ubuntu 22.04, `playwright install-deps` funciona directamente. Si en el futuro migrás a Ubuntu 24.04, revisá la sección de instalación manual en el README.

Verificar que Chromium funciona en modo headless:

```bash
sudo -u arca /opt/arca_scraper/venv/bin/python -c \
  "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); b = p.chromium.launch(headless=True); print('Chromium OK'); b.close(); p.stop()"
```

Debe imprimir `Chromium OK`.

---

## 6. Configurar credenciales

Crear el archivo `.env` a partir del ejemplo:

```bash
sudo -u arca cp /opt/arca_scraper/.env.example /opt/arca_scraper/.env
sudo -u arca nano /opt/arca_scraper/.env
```

Contenido del archivo `.env`:

```env
ARCA_CUIT=20123456789
ARCA_PASSWORD=tu_password_real
BROWSER_HEADLESS=true
```

> `BROWSER_HEADLESS=true` es **obligatorio** en servidor sin entorno gráfico.

Además, crear/editar `config/empresas.json` con la lista de empresas
representadas a procesar en cada corrida (CUIT, nombre y `odoo_company_id`
de cada una). Este archivo no se versiona (está en `.gitignore`); se crea
a partir de la plantilla:

```bash
sudo -u arca cp /opt/arca_scraper/config/empresas.example.json /opt/arca_scraper/config/empresas.json
sudo -u arca nano /opt/arca_scraper/config/empresas.json
```

Proteger el archivo de credenciales:

```bash
sudo chmod 600 /opt/arca_scraper/.env
sudo chown arca:arca /opt/arca_scraper/.env
```

---

## 7. Verificar ejecución manual

Antes de configurar el timer, confirmar que el scraper funciona correctamente de forma manual:

```bash
sudo -u arca bash -c "cd /opt/arca_scraper && /opt/arca_scraper/venv/bin/python -m src.scraper"
```

Verificar que se crearon archivos en `data/` y `logs/`:

```bash
ls -la /opt/arca_scraper/data/
ls -la /opt/arca_scraper/logs/
```

---

## 8. Crear el servicio systemd

El **service** define *qué* ejecutar. Crear el archivo:

```bash
sudo nano /etc/systemd/system/arca-scraper.service
```

Contenido:

```ini
[Unit]
Description=ARCA Scraper - Descarga automática de comprobantes
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=arca
Group=arca
WorkingDirectory=/opt/arca_scraper
ExecStart=/opt/arca_scraper/venv/bin/python -m src.scraper
StandardOutput=journal
StandardError=journal
SyslogIdentifier=arca-scraper

# Seguridad adicional
NoNewPrivileges=true
PrivateTmp=true
```

> `Type=oneshot` indica que el servicio termina cuando el proceso finaliza — correcto para scripts que se ejecutan y terminan.

---

## 9. Crear el timer systemd

El **timer** define *cuándo* ejecutar el servicio. Crear el archivo:

```bash
sudo nano /etc/systemd/system/arca-scraper.timer
```

Contenido (ejemplo: todos los días hábiles a las 8:00 AM):

```ini
[Unit]
Description=Timer para ARCA Scraper - Ejecución diaria
Requires=arca-scraper.service

[Timer]
OnCalendar=Mon..Fri 08:00:00
AccuracySec=1min
Persistent=true

[Install]
WantedBy=timers.target
```

**Opciones de frecuencia** — ajustar `OnCalendar` según necesidad:

```ini
# Todos los días a las 8:00 AM
OnCalendar=*-*-* 08:00:00

# Lunes a viernes a las 8:00 AM
OnCalendar=Mon..Fri 08:00:00

# Todos los lunes a las 7:30 AM
OnCalendar=Mon 07:30:00

# El primer día de cada mes a las 6:00 AM
OnCalendar=*-*-1 06:00:00
```

> `Persistent=true`: si el servidor estuvo apagado en el horario programado, ejecuta la tarea al encender.

---

## 10. Activar y verificar

Recargar systemd para detectar los nuevos archivos:

```bash
sudo systemctl daemon-reload
```

Habilitar e iniciar el timer:

```bash
sudo systemctl enable arca-scraper.timer
sudo systemctl start arca-scraper.timer
```

Verificar que el timer está activo:

```bash
sudo systemctl status arca-scraper.timer
```

Ver todos los timers activos y cuándo se ejecutarán:

```bash
systemctl list-timers --all | grep arca
```

Probar el servicio manualmente (sin esperar al timer):

```bash
sudo systemctl start arca-scraper.service
sudo systemctl status arca-scraper.service
```

---

## 11. Monitoreo y logs

Ver logs en tiempo real del scraper:

```bash
sudo journalctl -u arca-scraper.service -f
```

Ver los últimos logs de la última ejecución:

```bash
sudo journalctl -u arca-scraper.service -n 100
```

Ver logs del timer (ejecuciones programadas):

```bash
sudo journalctl -u arca-scraper.timer
```

Ver logs de todas las ejecuciones desde el inicio:

```bash
sudo journalctl -u arca-scraper.service --since "7 days ago"
```

Ver archivos de log propios del scraper:

```bash
ls -la /opt/arca_scraper/logs/
tail -f /opt/arca_scraper/logs/arca_scraper_*.log
```

---

## 12. Mantenimiento

### Actualizar el código

```bash
sudo -u arca bash -c "cd /opt/arca_scraper && git pull"
sudo systemctl restart arca-scraper.timer
```

> Si el servidor no tiene acceso a GitHub, desplegá con `./scripts/deploy_bundle.sh`
> desde la máquina de desarrollo. Ver [DEPLOY_BUNDLE.md](DEPLOY_BUNDLE.md).

### Cambiar la frecuencia del timer

```bash
sudo nano /etc/systemd/system/arca-scraper.timer
sudo systemctl daemon-reload
sudo systemctl restart arca-scraper.timer
```

### Desactivar temporalmente

```bash
sudo systemctl stop arca-scraper.timer
sudo systemctl disable arca-scraper.timer
```

### Verificar permisos de directorios

```bash
ls -la /opt/arca_scraper/data/
ls -la /opt/arca_scraper/logs/
# Deben ser propiedad del usuario arca
```

---

> **Resumen de archivos creados en el servidor:**
> - `/opt/arca_scraper/` — directorio del proyecto
> - `/opt/arca_scraper/.env` — credenciales (permisos 600)
> - `/etc/systemd/system/arca-scraper.service` — definición del servicio
> - `/etc/systemd/system/arca-scraper.timer` — programación de ejecución

---

## 13. Despliegue en Arch Linux

Arch difiere de Ubuntu en cuatro puntos:

- **Python:** Arch trae Python 3.13 o posterior, y `pandas==2.2.0` no tiene
  wheels para esas versiones. Se usa `uv` para crear el venv con Python 3.12.
- **Dependencias de Chromium:** `playwright install-deps` solo soporta
  Debian/Ubuntu. En Arch se instalan con `pacman`.
- **Ruta de `nologin`:** es `/usr/bin/nologin`, no `/usr/sbin/nologin`.
- **Home del usuario `arca`:** se usa `/var/lib/arca`, separado del proyecto.
  Así la caché de Playwright (`~/.cache/ms-playwright`) y el Python que
  descarga `uv` (`~/.local/share/uv`) no quedan dentro del repo.

Los archivos `.service` y `.timer` (secciones 8 y 9) y los comandos de
activación, monitoreo y mantenimiento (secciones 10 a 12) son **idénticos**.

### 13.1 Verificar conectividad

Antes de instalar, confirmar que el servidor llega a ARCA y a Odoo:

```bash
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --max-time 30 -A "$UA" https://auth.afip.gob.ar
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --max-time 30 -A "$UA" https://fes.afip.gob.ar/mcmp/jsp/setearContribuyente.do
curl -s -o /dev/null -w "%{http_code} %{time_total}s\n" --max-time 30 https://aerotec.odoo.com/web/login
```

Respuestas esperadas:

| Destino | Respuesta |
|---------|-----------|
| `auth` | `200` |
| `fes` | `403`, que es normal sin sesión |
| Odoo | `200` |

> Usar siempre el `-A` con User-Agent de navegador. ARCA deja colgados sin
> respuesta los pedidos con `User-Agent: curl`, y eso parece un bloqueo de red
> aunque no lo sea.

### 13.2 Preparar el sistema (servidor 24/7)

```bash
# Zona horaria: OnCalendar usa la hora local
sudo timedatectl set-timezone America/Argentina/Buenos_Aires

# Evitar que el equipo se suspenda
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Para que `After=network-online.target` del servicio espere de verdad a la red,
tiene que estar habilitado el servicio *wait-online* del gestor de red en uso:

```bash
# Si usás NetworkManager
sudo systemctl enable NetworkManager-wait-online.service
# Si usás systemd-networkd
sudo systemctl enable systemd-networkd-wait-online.service
```

### 13.3 Paquetes base y dependencias de Chromium

```bash
sudo pacman -Syu --needed git python uv \
  nss at-spi2-core libcups libdrm libxkbcommon libxcomposite libxdamage \
  libxrandr libxfixes libxext mesa pango cairo alsa-lib
```

### 13.4 Usuario y directorio del proyecto

```bash
sudo useradd -r -m -d /var/lib/arca -s /usr/bin/nologin arca
sudo mkdir /opt/arca_scraper
sudo chown arca:arca /opt/arca_scraper
```

> El directorio queda **vacío** a propósito, porque `git clone` falla si el
> destino tiene contenido. `data/` y `logs/` ya vienen en el repo.

### 13.5 Clonar e instalar

```bash
sudo -u arca -H git clone https://github.com/nanosgr/arca_scraper.git /opt/arca_scraper

# Ejecutar desde el proyecto: sudo conserva el directorio actual, y uv busca su
# uv.toml desde ahí hacia arriba. Desde tu home falla con
# "failed to open file `/home/<usuario>/uv.toml`: Permission denied".
cd /opt/arca_scraper

# venv con Python 3.12. --seed incluye pip para que funcionen
# venv/bin/pip y scripts/deploy_bundle.sh
sudo -u arca -H uv venv --seed --python 3.12 /opt/arca_scraper/venv

sudo -u arca -H /opt/arca_scraper/venv/bin/pip install -r /opt/arca_scraper/requirements.txt
```

### 13.6 Chromium de Playwright

```bash
sudo -u arca -H /opt/arca_scraper/venv/bin/playwright install chromium
```

**No** ejecutar `playwright install-deps`: las dependencias ya se instalaron en
el paso 13.3. Verificar con el mismo comando de la sección 5, que debe imprimir
`Chromium OK`:

```bash
sudo -u arca -H /opt/arca_scraper/venv/bin/python -c \
  "from playwright.sync_api import sync_playwright; p = sync_playwright().start(); b = p.chromium.launch(headless=True); print('Chromium OK'); b.close(); p.stop()"
```

Si falla con `error while loading shared libraries: libXXX.so`, buscar qué
paquete provee esa librería e instalarlo:

```bash
pacman -F libXXX.so     # requiere 'sudo pacman -Fy' la primera vez
```

### 13.7 Credenciales, prueba manual y timer

Seguir las secciones 6 a 10 sin cambios:

1. **Credenciales:** crear `.env` con `BROWSER_HEADLESS=true` y las variables
   `ODOO_*`. Si se migra desde otro servidor, copiarlo con `scp` en lugar de
   reescribirlo. Después aplicar `chmod 600` y `chown arca:arca`.
2. **Prueba manual:**
   `sudo -u arca -H bash -c "cd /opt/arca_scraper && venv/bin/python -m src.scraper"`
3. **Servicio y timer:** crear `arca-scraper.service` y `arca-scraper.timer`
   tal cual las secciones 8 y 9.
4. **Activación:** `sudo systemctl daemon-reload && sudo systemctl enable --now arca-scraper.timer`

### 13.8 Limpieza automática de `data/` y `logs/` (opcional)

Sin limpieza, ambos directorios crecen indefinidamente. En Arch,
`systemd-tmpfiles-clean.timer` ya corre a diario, así que alcanza con crear
`/etc/tmpfiles.d/arca-scraper.conf`:

```ini
# Borra archivos con más de 90 días, conservando los .gitkeep versionados
e /opt/arca_scraper/data - - - 90d
e /opt/arca_scraper/logs - - - 90d
x /opt/arca_scraper/data/.gitkeep
x /opt/arca_scraper/logs/.gitkeep
```

Para probarlo de inmediato:

```bash
sudo systemd-tmpfiles --clean
```

### 13.9 Si se migra desde otro servidor

- **Desactivar el timer en el servidor anterior**, para no subir dos veces a
  Odoo: `sudo systemctl disable --now arca-scraper.timer`.
- **Actualizar el destino del despliegue:** `scripts/deploy_bundle.sh` usa por
  defecto el servidor anterior. Si el nuevo tiene acceso a GitHub, alcanza con
  `git pull` (sección 12). Si no, pasarle el destino:
  `./scripts/deploy_bundle.sh usuario@nuevo-servidor`.
