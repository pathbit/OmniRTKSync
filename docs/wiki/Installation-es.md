# Instalación

[English](Installation.md) | [Português (Brasil)](Installation-pt-BR.md) | Español

Hay dos vías admitidas: Docker (recomendada) y un entorno virtual local de Python.
Para una guía completa sobre Docker run, Compose, Headroom, túnel y Tailscale, vea [Despliegue con Docker](Docker-Deployment-es.md).

---

## Inicio rápido

- Para el despliegue con Docker, instale [Docker con Compose](https://docs.docker.com/compose/install/). Las imágenes oficiales admiten `linux/amd64` y `linux/arm64`.
- Al conectar con un gateway existente, tenga [OmniRoute](https://github.com/cheaper-inference/OmniRoute) en marcha y accesible para el sincronizador.
- Para desarrollo local, instale [Python 3.10 o posterior](https://www.python.org/downloads/) y use un entorno virtual. Instale [Git](https://git-scm.com/downloads) para clonar el repositorio.
- Para las herramientas de agentes opcionales, instale [Node.js 24 LTS o posterior](https://nodejs.org/en/download) y siga el [inicio rápido de las herramientas para agentes](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.es.md).

1. Clone el repositorio con `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. Desde la raíz del repositorio, copie [`.env.example`](https://github.com/pathbit/OmniRTKSync/blob/main/.env.example) a `.env` y complete `INITIAL_PASSWORD` y `JWT_SECRET`. Defina `DASHBOARD_PASSWORD` para fijar la contraseña del panel en `.env`. Si la deja vacía, siga las [instrucciones del primer inicio de sesión](Authentication-es.md).
3. Compruebe la red compartida con `docker network inspect rtk-inference-net`. Si no existe, créela una vez con `docker network create rtk-inference-net`.
4. Valide la configuración e inicie los servicios con el [archivo Compose versionado](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

El primer comando debe terminar sin errores. Tras el arranque, abra el panel en `http://127.0.0.1:9092`. El endpoint `/healthz` debe devolver HTTP 200 cuando OmniRoute esté listo y sea accesible para el sincronizador.

## Docker Compose

[`docker-compose.example.yml`](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml)
es el stack para copiar; el [Inicio rápido](#inicio-rápido) lo levanta, y el panel responde en
**http://localhost:9092**. Para añadir el sincronizador a un gateway que ya tiene en marcha, copie su
servicio `omnirtk-sync` y dele el volumen de datos y la dirección de su gateway;
[Por qué importan estos detalles](#por-qué-importan-estos-detalles) dice qué debe coincidir.

GitHub Actions publica la imagen oficial en GHCR:

```bash
docker pull ghcr.io/pathbit/omnirtksync:latest
```

### Por qué importan estos detalles

- **`omniroute_data` es compartido.** El sincronizador lee y escribe el mismo archivo SQLite que usa
  el gateway; sin el volumen compartido no tiene nada que reparar.
- **`${HOME}` se monta en solo lectura.** Las credenciales de Antigravity y Gemini CLI viven en el
  home del host (`~/.gemini/`, `~/.config/antigravity/`). Con solo lectura basta: el sincronizador
  nunca escribe allí.
- **El puerto está ligado a `127.0.0.1`.** El panel lee metadatos de credenciales; no debe ser
  accesible desde internet.
- **Un volumen con nombre para los logs.** Si no, mueren con el contenedor. Vea [Logs](Logging-es.md).
- **Imagen del gateway, clave de cifrado y `user:`.** El nombre de la imagen oficial, de dónde se lee
  la clave y lo que necesita un fork o una reescritura del gateway están en
  [Variantes del gateway](Gateway-Variants-es.md).

---

## Entorno virtual local

Instale [Python 3.10 o posterior](https://www.python.org/downloads/) y [Git](https://git-scm.com/downloads) para el checkout del código.
La CI prueba automáticamente las dos versiones menores estables más recientes de Python que aún tienen soporte.
La imagen Docker publicada usa la más antigua de las dos. Al crear la imagen localmente, la versión predeterminada es Python 3.14.

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### Comandos

```bash
# Estado de conexiones y combos; no se escribe en la base de datos del gateway
OmniRTKSync --status --db-path ~/.omniroute/storage.sqlite

# Una pasada de sincronización inmediata
OmniRTKSync --once --db-path ~/.omniroute/storage.sqlite

# Daemon continuo con el panel
OmniRTKSync --daemon --db-path ~/.omniroute/storage.sqlite

# Daemon sin el servidor web
OmniRTKSync --daemon --no-web
```

`--db-path` es opcional: sin ella, el sincronizador prueba las ubicaciones habituales. En Linux y
macOS, un OmniRoute nativo guarda su base de datos en `~/.omniroute/storage.sqlite`, salvo que se
le indique otra cosa (`DATA_DIR`); `~/.omniroute/data/storage.sqlite` también se prueba, y antes.
La lista completa está en [Configuración](Configuration-es.md).

`--status` y `--once` salen con `1`, con el motivo, cuando la ruta no contiene una base de datos que
este sincronizador pueda usar (no existe, es de otro proyecto, ilegible, de solo lectura). Solo el
daemon espera a que el gateway la cree. Los motivos están en
[Variantes del gateway](Gateway-Variants-es.md).

---

## Ejecutar las pruebas

```bash
source .venv/bin/activate
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```

O sin instalar nada en local; el Makefile crea el virtualenv por usted:

```bash
make venv && make test
```

---

## Actualización

```bash
docker compose --env-file .env -f docker-compose.example.yml pull omnirtk-sync
docker compose --env-file .env -f docker-compose.example.yml up -d --remove-orphans
```

El `pull` va primero: sin él, Compose sigue ejecutando el `:latest` en caché. Si usa el túnel,
añada `--profile tunnel` al segundo comando. Si actualiza desde la 1.1.0, lea también
[Actualización a 1.2.0](Docker-Deployment-es.md#actualización-a-120).

El estado que sobrevive a las actualizaciones vive en el volumen de datos: `ui_prefs.sqlite` (idioma
de la interfaz y credenciales definidas en la pantalla) y `.dashboard_recovery` (credencial de
emergencia). Ninguno se guarda en la base de datos del propio gateway.
