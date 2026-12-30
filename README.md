# OmniRTKSync · OmniRoute Universal Token & Connection Synchronizer

English | [Português (Brasil)](README.pt-BR.md) | [Español](README.es.md)

[![CI](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Fomnirtksync-blue)](https://github.com/pathbit/OmniRTKSync/pkgs/container/omnirtksync)

**OmniRTKSync** keeps the accounts of an [OmniRoute](https://github.com/cheaper-inference/OmniRoute)
gateway working. It renews OAuth tokens before they expire, rewrites expiry values the gateway
cannot read, clears expired rate-limit locks and shows why each account was or was not renewed.

Sibling projects: [9RTKSync](https://github.com/pathbit/9RTKSync) for 9Router and
[LiteLlmRTKSync](https://github.com/pathbit/LiteLlmRTKSync) for LiteLLM.

## Features

- **Native schema.** Works directly on the gateway's `provider_connections` table in
  `storage.sqlite`, including credentials the gateway encrypts (`enc:v1`). The path is detected
  when `DB_PATH` is unset.
- **OAuth renewal.** Google Antigravity accounts, and Gemini CLI ones kept from an older gateway,
  are renewed 15 minutes before expiry (`REFRESH_MARGIN`). Host API keys are compared, never
  written.
- **Rate-limit locks.** An expired `rate_limited_until` is cleared; a running limit is left alone.
- **Dashboard.** Rendered on the server, on port `9090` in the container, published on
  `127.0.0.1:9092`.

## Quick start

You need [Docker with Compose](https://docs.docker.com/compose/install/) and [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync
cp .env.example .env    # fill in INITIAL_PASSWORD and JWT_SECRET
docker network create rtk-inference-net    # once; skip if it exists
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Open `http://127.0.0.1:9092`. `/healthz` answers 200 when OmniRoute is ready and reachable.

Which forks and rewrites of OmniRoute work, the image name and where the encryption key comes
from: [Gateway Variants](docs/wiki/Gateway-Variants.md).

## Signing in

User `admin` (or `DASHBOARD_USER`), password `DASHBOARD_PASSWORD` from `.env`. There is no factory
password: with it empty, read the recovery credential and set a password on the screen
([Authentication](docs/wiki/Authentication.md)):

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

## Images

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.2.2
docker pull ghcr.io/pathbit/omnirtksync:latest
```

A numeric tag pins a release; `:latest` follows the newest stable one. The
[latest GitHub Release](https://github.com/pathbit/OmniRTKSync/releases/latest) lists the version and the
digest. [`docker-compose.example.yml`](docker-compose.example.yml) is the stack to copy. To add the
synchronizer to a gateway you already run, copy its `omnirtk-sync` service: same data volume and `user:`, `DB_PATH`, `OMNIROUTE_URL` and the gateway's `STORAGE_ENCRYPTION_KEY`.

## Documentation

Start at the [wiki home](docs/wiki/Home.md): installation, every environment variable, the
dashboard, sign-in, logging and troubleshooting. Upgrading from 1.1.0: `pull` the new image before
`up -d --remove-orphans`, and read
[Upgrading to 1.2.0](docs/wiki/Docker-Deployment.md#upgrading-to-120).

## Development

Requires Python 3.10 or later. CI automatically tests the two latest stable Python minor releases still under support.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

For a local run, point `OMNIROUTE_URL` at your gateway, set `WEB_HOST=127.0.0.1` and remove `DB_PATH`, `HOST_HOME` and `LOG_DIR`. Then:

```bash
OmniRTKSync --status --db-path /path/to/storage.sqlite
OmniRTKSync --once --db-path /path/to/storage.sqlite
OmniRTKSync --daemon --db-path /path/to/storage.sqlite
```

`docker-compose.test.yml` is a live bench (a real gateway plus the synchronizer). To check a built image: `pip install ".[test]"`, `docker build -t omnirtksync:test .`, then
`TEST_DOCKER_IMAGE=omnirtksync:test python3 -m unittest tests/test_container.py`.

Agent tooling: [AgentDevKit resources](.pbai4devs/README.md),
[project selection](.pbai4devs/project.json), [guide](docs/agent-tools.md).

## Contributing

- `main` is the only branch and it is protected: open a pull request from a fork and wait for CI.
- Commits carry the human contributor's identity. Coding agents never sign commits or add agent
  attribution.
- Report bugs and ask for providers in [GitHub Issues](https://github.com/pathbit/OmniRTKSync/issues).
- Upstream gateway: [OmniRoute on GitHub](https://github.com/cheaper-inference/OmniRoute).

## License

MIT. See [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

Developed with ❤️ by [Pathbit](https://www.pathbit.com.br/)
