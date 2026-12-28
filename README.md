# OmniRTKSync · OmniRoute Universal Token & Connection Synchronizer

[![CI](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Fomnirtksync-blue)](https://github.com/pathbit/OmniRTKSync/pkgs/container/omnirtksync)

**`OmniRTKSync`** (*OmniRoute Universal Token & Connection Synchronizer*) is the dedicated connection synchronizer and guardian for the [OmniRoute](https://github.com/cheaper-inference/OmniRoute) gateway. It manages relational credential persistence, proactive OAuth token renewal, and prevents routing outages in artificial intelligence workloads.

If you are running the original 9Router, use the sibling project [9RTKSync](https://github.com/pathbit/9RTKSync), configured for the [9Router](https://github.com/decolua/9router) architecture.


## Início rápido

[English](docs/wiki/Installation.md#quick-start) · [Español](docs/wiki/Installation.md#inicio-rápido)

### Pré-requisitos

Instale [Docker com Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads) para clonar o repositório. Para desenvolver fora do contêiner, instale [Python 3.10 ou posterior](https://www.python.org/downloads/) e use um ambiente virtual.

### Executar e conferir

1. Clone o repositório com `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. Na raiz do repositório, copie [`.env.example`](.env.example) para `.env` e preencha `INITIAL_PASSWORD` e `JWT_SECRET`. Configure `DASHBOARD_PASSWORD` se quiser definir a senha do painel no `.env`. Com a senha vazia, siga o [primeiro acesso](docs/wiki/Authentication.md).
3. Confira a rede compartilhada com `docker network inspect rtk-inference-net`. Se ela ainda não existir, crie-a uma vez com `docker network create rtk-inference-net`.
4. Valide a configuração e suba os serviços com o [Compose versionado](docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

O primeiro comando deve terminar sem erros. Após a inicialização, abra o painel em `http://127.0.0.1:9092`. O endpoint `/healthz` deve responder com HTTP 200 quando o OmniRoute estiver pronto e acessível ao sincronizador.

**Outro gateway da família?** [Gateway Variants](docs/wiki/Gateway-Variants.md) diz quais forks e reescritas do OmniRoute funcionam, o nome oficial da imagem e de onde a chave de cifra é lida.

**Guias dos kits de agentes.** [Português (Brasil)](docs/agent-tools.md) · [English](docs/agent-tools.en.md) · [Español](docs/agent-tools.es.md)

Os detalhes técnicos deste README seguem em inglês.

## Documentation

The [project documentation](docs/wiki/Home.md) covers installation, the complete
environment-variable contract, the dashboard, authentication and break-glass recovery,
persistent logging, architecture, troubleshooting, and the upstream gateway fixes.
[Gateway Variants](docs/wiki/Gateway-Variants.md) says which forks and rewrites of the gateway
work, the official image name and where the encryption key is read from.

Edit the files in `docs/wiki/` and open a pull request to update the documentation.

---

## Core Features

* **OmniRoute Relational Schema Compatibility**
  * Direct synchronization with the SQLite `provider_connections` table (`storage.sqlite`), handling native fields such as `access_token`, `refresh_token`, `expires_at`, and `test_status`.
* **Continuous OAuth Token Renewal**
  * Proactive renewal of Google Antigravity accounts before expiration, with an adjustable safety margin. Gemini CLI accounts kept from an older gateway are renewed too; OmniRoute 3.8.56 no longer offers that login.
* **Database Auto-Detection**
  * Automatic detection between the standard container path (`/app/data/storage.sqlite`) and local installations (`~/.omniroute/data/storage.sqlite`).
* **Built-in Web Dashboard**
  * Control panel on port `9090` (published on `9092`) for monitoring the state of every registered connection and triggering synchronization on demand.

---

## 🔑 Signing in to the dashboard

| | |
| :--- | :--- |
| **Address** | `http://localhost:9092` |
| **User** | `admin` — or whatever you set in `DASHBOARD_USER` |
| **Password** | the value of `DASHBOARD_PASSWORD` in your `.env` |

There is **no factory password**. With `DASHBOARD_PASSWORD` empty, sign in as `admin` with the
recovery credential generated on first boot, then set a password on the screen
([Authentication](docs/wiki/Authentication.md)):

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

> **Português:** o painel pede usuário e senha. O usuário é `admin` (ou o que
> estiver em `DASHBOARD_USER`) e a senha é a que **você** definir em
> `DASHBOARD_PASSWORD` no `.env` — não existe senha de fábrica, porque um valor
> fixo publicado na imagem é uma credencial pública. Se subiu sem definir senha,
> use o comando acima para ler a credencial de recuperação e entre com ela.

## Running with Docker

`make setup` creates `.env` from [`.env.example`](.env.example);
[Installation](docs/wiki/Installation.md) lists the ports.

GitHub Actions publishes the official GHCR images from a version tag whose commit is on `main` and whose number matches `pyproject.toml`. The workflow tests the package, checks the installed CLI and version on both architectures, and checks the dashboard in the release container. It promotes the verified digest to `:latest` after publishing the newest stable GitHub Release. Use a numeric tag to pin a release or `:latest` to follow the newest stable release. The [latest GitHub Release](https://github.com/pathbit/OmniRTKSync/releases/latest) lists the current version and image digest. See the [Docker Deployment Guide](docs/wiki/Docker-Deployment.md) for commands.

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.1.0
docker pull ghcr.io/pathbit/omnirtksync:latest
```

[`docker-compose.example.yml`](docker-compose.example.yml) is the stack to copy. To add the
synchronizer to a gateway you already run, copy its `omnirtk-sync` service:
it needs the gateway's data volume, the same `user:`, `DB_PATH`, `OMNIROUTE_URL` and the
gateway's `STORAGE_ENCRYPTION_KEY`.

---

## Local Development in Virtual Environment

Use a virtual environment for local runs. The package requires Python 3.10 or later. CI tests Python 3.10 through 3.14, and the Docker image uses Python 3.14.

### 1. Clone the Repository

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync
```

### 2. Create and Activate the Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### 3. Configure Environment Variables (.env)

Copy the official template to create your local `.env` file (the `.env` file is strictly ignored by git):

```bash
cp .env.example .env
```

The example is written for the container. For a local run, point `OMNIROUTE_URL` at your gateway,
set `WEB_HOST=127.0.0.1`, and remove `DB_PATH`, `HOST_HOME` and `LOG_DIR`.

### 4. Available CLI Commands

```bash
# View current status of OmniRoute connections
OmniRTKSync --status --db-path /path/to/storage.sqlite

# Run an immediate one-shot synchronization pass
OmniRTKSync --once --db-path /path/to/storage.sqlite

# Run continuous background daemon with web dashboard on port 9090
OmniRTKSync --daemon --db-path /path/to/storage.sqlite
```

`--status` and `--once` exit `1` and print the reason when the path holds no database this
synchronizer can use; see [Gateway Variants](docs/wiki/Gateway-Variants.md).

---

## Environment Variables

[Configuration](docs/wiki/Configuration.md) lists every variable; [`.env.example`](.env.example) is
the template.

---

## Web Dashboard

When running with `ENABLE_WEB_DASHBOARD=1`, access the dashboard in your browser:

👉 **http://localhost:9092**

Dashboard capabilities:
* Operational metrics (Total Connections, OAuth Accounts, API Keys, Resilience Combos).
* Six domain cards, in the same order as the sibling panels: gateway connection, scheduler, monitored connections, virtual keys, registered models, resilience combos.
* Activation state of API keys and OAuth 2.0 accounts, with the remaining validity of every connection.
* Gateway diagnostic card with millisecond latency testing, behind the **Test connection** button.
* Password change modal for credential rotation.
* The page is rendered on the server, and every button is a real request that redirects back to the freshly rendered page (POST-Redirect-GET, through `/acoes/`). The JSON endpoints are kept for automation: `POST /api/sync` and `POST /api/cron-run` trigger a pass, `GET /api/status` and `GET /api/cron-status` report state.

---

## Unit and Integration Testing

You can run the test suite inside your virtual environment, or bring up the live
bench to check the whole stack end to end.

### Option 1. Local Virtual Environment

```bash
source .venv/bin/activate
make test
# Or directly
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```

### Option 2. Live Bench with Docker

`docker-compose.test.yml` has no test-runner service: it is a live bench (a real
OmniRoute gateway plus this synchronizer) on its own ports and container names,
so it coexists with any other stack on the same machine.

```bash
docker compose -f docker-compose.test.yml up -d
docker compose -f docker-compose.test.yml down -v
```

### Option 3. Automated Docker Image Validation with Testcontainers

Validates that the generated Docker image boots cleanly, exposes the web dashboard on port 9090, responds on `/login` (200 OK) and `/healthz`, and executes CLI commands:

```bash
# Install package with test dependencies
pip install ".[test]"

docker build -t omnirtksync:test .

# Run Testcontainers against the image you built
TEST_DOCKER_IMAGE=omnirtksync:test python3 -m unittest tests/test_container.py -v
```

A passing run reports `OK`. The smoke test requires a running Docker daemon and the named image. It checks the installed CLI and expects HTTP 200 from `/login`. Without a mounted gateway database, expect HTTP 503 with `DATABASE_NOT_READY`.

---

## AgentDevKit and AgentModelKit

The repository tracks the [shared AgentDevKit resources](.pbai4devs/README.md)
and the [project’s agent selection](.pbai4devs/project.json). Use the quick start
to restore the local Codex references and configure models for OpenCode.

[Português do Brasil](docs/agent-tools.md) · [English](docs/agent-tools.en.md) · [Español](docs/agent-tools.es.md)

---

## Contributing and Branch Protection

* This repository keeps only the protected `main` branch. Open pull requests from a fork and wait for the required CI checks.
* Commits use the human contributor's identity. Coding agents never sign commits or add agent attribution. If a cryptographic signature is required, the human contributor signs.
* For bug reports or new provider requests, please open an issue in [GitHub Issues](https://github.com/pathbit/OmniRTKSync/issues).
* Official upstream gateway: [OmniRoute on GitHub](https://github.com/cheaper-inference/OmniRoute).

---

## 📄 License

Distributed under the MIT License. The full text is available in [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

In practice: use, copy, modify, and distribute freely, including commercially, provided that copyright and license notices accompany copies. The software is provided as is, without warranty.

---

Developed with ❤️ by [Pathbit](https://www.pathbit.com.br/)
