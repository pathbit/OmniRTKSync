# Installation

English | [Português (Brasil)](Installation-pt-BR.md) | [Español](Installation-es.md)

Two supported paths: Docker (recommended) and a local Python virtual environment.
For a complete guide covering Docker run, Compose, Headroom, Tunnel, and Tailscale, see [Docker Deployment](Docker-Deployment.md).

---

## Quick start

- For Docker deployment, install [Docker with Compose](https://docs.docker.com/compose/install/). The official images support `linux/amd64` and `linux/arm64`.
- When connecting to an existing gateway, have [OmniRoute](https://github.com/cheaper-inference/OmniRoute) running and accessible to the synchronizer.
- For local development, install [Python 3.10 or later](https://www.python.org/downloads/) and use a virtual environment. Install [Git](https://git-scm.com/downloads) to clone the repository.
- For the optional agent tools, install [Node.js 24 LTS or later](https://nodejs.org/en/download) and follow the [agent tools quick start](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.md).

1. Clone the repository with `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. From the repository root, copy [`.env.example`](https://github.com/pathbit/OmniRTKSync/blob/main/.env.example) to `.env` and fill in `INITIAL_PASSWORD` and `JWT_SECRET`. Set `DASHBOARD_PASSWORD` to define the dashboard password in `.env`. If you leave it empty, follow the [first sign-in instructions](Authentication.md).
3. Check the shared network with `docker network inspect rtk-inference-net`. If it is missing, create it once with `docker network create rtk-inference-net`.
4. Validate the configuration and start the services with the [versioned Compose file](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

The first command should exit successfully. After startup, open the dashboard at `http://127.0.0.1:9092`. The `/healthz` endpoint should return HTTP 200 once OmniRoute is ready and reachable by the synchronizer.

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
- **The port is bound to `127.0.0.1`.** The dashboard reads credential metadata; it must not be
  reachable from the internet.
- **A named volume for the logs.** Otherwise they die with the container. See [Logging](Logging.md).
- **Gateway image, encryption key and `user:`.** The official image name, where the key is read
  from and what a fork or rewrite of the gateway needs are in [Gateway Variants](Gateway-Variants.md).

---

## Local virtual environment

Install [Python 3.10 or later](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads) for the source checkout.
CI automatically tests the two latest stable Python minor releases still under support.
Each Docker release uses the older of the two. Local Docker builds default to Python 3.14.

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

`--db-path` is optional: without it the synchronizer probes the usual locations. On Linux and
macOS a native OmniRoute keeps its database in `~/.omniroute/storage.sqlite` unless told otherwise
(`DATA_DIR`); `~/.omniroute/data/storage.sqlite` is probed too, and first. See
[Configuration](Configuration.md) for the whole list.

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
docker compose --env-file .env -f docker-compose.example.yml up -d --remove-orphans
```

`pull` comes first: without it, Compose keeps running the cached `:latest`. With a tunnel, add
`--profile tunnel` to the second command. Coming from 1.1.0, also read
[Upgrading to 1.2.0](Docker-Deployment.md#upgrading-to-120).

State that survives upgrades lives in the data volume: `ui_prefs.sqlite` (interface language and
screen-set credentials) and `.dashboard_recovery` (break-glass credential). Neither is stored in
the gateway's own database.
