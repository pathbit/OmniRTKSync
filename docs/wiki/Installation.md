# Installation

Two supported paths: Docker (recommended) and a local Python virtual environment.
For a complete guide covering Docker run, Compose, Headroom, Caveman, Tunnel, and Tailscale, see [Docker Deployment](Docker-Deployment.md).

---

## Quick start

[Português (Brasil)](https://github.com/pathbit/OmniRTKSync/blob/main/README.md#início-rápido) · [Español](#inicio-rápido)

- For Docker deployment, install [Docker with Compose](https://docs.docker.com/compose/install/). The official images support `linux/amd64` and `linux/arm64`.
- When connecting to an existing gateway, have [OmniRoute](https://github.com/cheaper-inference/OmniRoute) running and accessible to the synchronizer.
- For local development, install [Python 3.10 or later](https://www.python.org/downloads/) and use a virtual environment. Install [Git](https://git-scm.com/downloads) to clone the repository.
- For the optional agent tools, install [Node.js 24 LTS or later](https://nodejs.org/en/download) and follow the [agent tools quick start](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.en.md).

1. Clone the repository with `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. From the repository root, copy [`.env.example`](https://github.com/pathbit/OmniRTKSync/blob/main/.env.example) to `.env` and fill in `INITIAL_PASSWORD` and `JWT_SECRET`. Set `DASHBOARD_PASSWORD` to define the dashboard password in `.env`. If you leave it empty, follow the [first sign-in instructions](Authentication.md).
3. Check the shared network with `docker network inspect rtk-inference-net`. If it is missing, create it once with `docker network create rtk-inference-net`.
4. Validate the configuration and start the services with the [versioned Compose file](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

The first command should exit successfully. After startup, open the dashboard at `http://127.0.0.1:9092`. The `/healthz` endpoint should return HTTP 200 once OmniRoute is ready and reachable by the synchronizer.

**Agent tools guides.** [English](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.en.md) · [Português (Brasil)](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.md) · [Español](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.es.md)

## Inicio rápido

[Português (Brasil)](https://github.com/pathbit/OmniRTKSync/blob/main/README.md#início-rápido) · [English](#quick-start)

- Para desplegar con Docker, instala [Docker con Compose](https://docs.docker.com/compose/install/). Las imágenes oficiales admiten `linux/amd64` y `linux/arm64`.
- Si te conectas a un gateway existente, mantén OmniRoute en ejecución y accesible para el sincronizador.
- Para desarrollar en local, instala [Python 3.10 o posterior](https://www.python.org/downloads/) y usa un entorno virtual. Instala [Git](https://git-scm.com/downloads) para clonar el repositorio.
- Para las herramientas opcionales de agentes, instala [Node.js 24 LTS o posterior](https://nodejs.org/es/download) y sigue la [guía de inicio para agentes](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.es.md).

1. Clona el repositorio con `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. Desde la raíz del repositorio, copia [`.env.example`](https://github.com/pathbit/OmniRTKSync/blob/main/.env.example) a `.env` y completa `INITIAL_PASSWORD` y `JWT_SECRET`. Configura `DASHBOARD_PASSWORD` para definir la contraseña del panel en `.env`. Si la dejas vacía, sigue las [instrucciones de primer acceso](Authentication.md).
3. Comprueba la red compartida con `docker network inspect rtk-inference-net`. Si todavía no existe, créala una vez con `docker network create rtk-inference-net`.
4. Valida la configuración e inicia los servicios con el [archivo Compose versionado](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

El primer comando debe terminar correctamente. Después del inicio, abre el panel en `http://127.0.0.1:9092`. El endpoint `/healthz` debe responder con HTTP 200 cuando OmniRoute esté listo y accesible para el sincronizador.

**Guías de herramientas para agentes.** [Español](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.es.md) · [Português (Brasil)](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.md) · [English](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.en.md)

## Docker Compose

[`docker-compose.example.yml`](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml)
is the stack to copy; [Quick start](#quick-start) brings it up, and the dashboard answers on
**http://localhost:9092**. To add the synchronizer to a gateway you already run, copy its
`omnirtk-sync` service and give it your gateway's data volume and address;
[Why these details matter](#why-these-details-matter) says what must match.

The official image is published to GHCR by GitHub Actions:

```bash
docker pull ghcr.io/pathbit/omnirtksync:latest
```

### Why these details matter

- **`omniroute_data` is shared.** The synchronizer reads and writes the same SQLite file the
  gateway uses; without the shared volume it has nothing to heal.
- **`${HOME}` is mounted read-only.** Antigravity and Gemini CLI credentials live in the host
  home (`~/.gemini/`, `~/.config/antigravity/`). Read-only is enough — the synchronizer never
  writes there.
- **The port is bound to `127.0.0.1`.** The panel reads credential metadata; it must not be
  reachable from the internet.
- **A named volume for the logs.** Otherwise they die with the container. See [Logging](Logging.md).
- **Gateway image, encryption key and `user:`.** The official image name, where the key is read
  from and what a fork or rewrite of the gateway needs are in [Gateway Variants](Gateway-Variants.md).

---

## Local virtual environment

Install [Python 3.10 or later](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads) for the source checkout. CI tests Python 3.10 through 3.14, and the official Docker image uses Python 3.14.

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### Commands

```bash
# Connection and combo status; the gateway's database is not written
OmniRTKSync --status --db-path ~/.omniroute/storage.sqlite

# One immediate synchronization pass
OmniRTKSync --once --db-path ~/.omniroute/storage.sqlite

# Continuous daemon with the dashboard
OmniRTKSync --daemon --db-path ~/.omniroute/storage.sqlite

# Daemon without the web server
OmniRTKSync --daemon --no-web
```

`--db-path` is optional: without it the synchronizer probes the usual locations. See
[Configuration](Configuration.md).

`--status` and `--once` exit `1`, with the reason, when the path holds no database this
synchronizer can use (missing, another project's, unreadable, read-only). Only the daemon waits for the
gateway to create it. The reasons are in [Gateway Variants](Gateway-Variants.md).

---

## Running the tests

```bash
source .venv/bin/activate
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```

Or with no local install at all — the Makefile creates the virtualenv for you:

```bash
make venv && make test
```

---

## Upgrading

```bash
docker compose --env-file .env -f docker-compose.example.yml pull omnirtk-sync
docker compose --env-file .env -f docker-compose.example.yml up -d omnirtk-sync
```

State that survives upgrades lives in the data volume: `ui_prefs.sqlite` (interface language and
screen-set credentials) and `.dashboard_recovery` (break-glass credential). Neither is stored in
the gateway's own database.

## Configuration: `.env` from the example

Everything is configured by environment variable, read from a `.env` next to the
compose file — Compose finds it on its own, with no flag.

```bash
make setup      # creates .env from .env.example, never overwriting an existing one
```

The target then lists the blank variables; only `INITIAL_PASSWORD` and `JWT_SECRET` must have a value.

`.env` is never versioned, and `.env.example` carries no secret value — a value
published in an example file is a public credential by definition.

## Ports

The three synchronizers listen on the **same port inside the container**
(`9090`) and publish on different host ports, so all three can run side by side.
Same for the gateways.

| Service | Inside | Published |
| :--- | :--- | :--- |
| 9Router | `20128` | `8081` |
| OmniRoute | `20128` | `8082` |
| LiteLLM | `4000` | `8083` |
| 9RTKSync panel | `9090` | `9091` |
| OmniRTKSync panel | `9090` | `9092` |
| LiteLlmRTKSync panel | `9090` | `9093` |

The article stack (`claudegravity`) keeps **`20128`**, 9Router's default port.
The repository stacks stay out of that range on purpose, so you can run the
article and all three synchronizers at once without a conflict.

All bound to `127.0.0.1`: the gateway holds real credentials and should not be
reachable from the local network.
