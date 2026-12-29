# Docker & Docker Compose Deployment Guide

English | [Português (Brasil)](Docker-Deployment-pt-BR.md) | [Español](Docker-Deployment-es.md)

Run **OmniRTKSync** and **OmniRoute** with Docker and Docker Compose.

---

## 1. Official packages and image versions

Official multi-architecture Docker images (`linux/amd64` and `linux/arm64`) are published to the GitHub Container Registry (GHCR).

Use a numeric tag to pin a release or `:latest` to follow the newest stable release. Find the current release tag in the [latest GitHub Release](https://github.com/pathbit/OmniRTKSync/releases/latest). To pin Compose, use the same numeric tag in its `image` field.

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.2.1
docker pull ghcr.io/pathbit/omnirtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/omnirtksync:1.2.1
```

The manifest lists `linux/amd64` and `linux/arm64`. Its `Digest` should match the value in the GitHub Release notes.

For rollback, pull the previously deployed numeric tag.

---

## Upgrading to 1.2.1

Version 1.2.1 updates the GitHub Actions that run tests and publish Docker images.

If you run 1.2.0, keep your configuration and data volumes. If you pin the image, set its
tag to `1.2.1`, then pull the new image and recreate the synchronizer.

---

## Upgrading to 1.2.0

1.2.0 renames files, identifiers, routes and tools to English. Old routes, form fields, query
parameters and the compose profile `tunel` still work. What may need an action from you:

- **Run this once, in this order:** pull the new image, then recreate. With a tunnel, add
  `--profile tunnel` to the second command.

  ```bash
  docker compose -f docker-compose.example.yml pull omnirtk-sync
  docker compose -f docker-compose.example.yml up -d --remove-orphans
  ```

  Without `pull`, Compose keeps running the cached `:latest`, still 1.1.0. If you pinned a numeric
  tag, change it to `1.2.0` first. The tunnel service is now `omnirtk-tunnel`: `--remove-orphans`
  removes the one started under the old name, which would otherwise keep the gateway public.
- **Sign in again.** Open sessions end when the container restarts.
- **Log tags changed.** `[FALHA]` is now `[FAILURE]`, `[SUCESSO]` is `[SUCCESS]`, `[PAINEL]` is
  `[DASHBOARD]`, warnings carry only the `[WARNING]` level instead of `[AVISO]`, and the command
  line prints `[ERROR]` instead of `[ERRO]`. Update any alert that searches for the old tags.
- **Renamed tools, with no shim:** `tools/testa_saida_de_rede` is now `tools/check_egress.sh`, and
  `tools/valida_docs` is now `tools/validate_docs.py`.
- **Log messages are in English.** 1.1.0 wrote them in Portuguese: update alerts that match the
  text.
- **Failed sign-ins are logged twice,** in the new words and in the 1.1.0 ones
  (`[LOGIN] credential refused on the form, from …` and
  `[LOGIN] credencial recusada no formulário, de …`), so filters such as fail2ban keep matching.
  A filter that matches any `[LOGIN]` line counts each failure twice.
- **Language.** New installations start in English. An existing installation where nobody chose a
  language stays in Portuguese. An upgrade is recognised by the files 1.1.0
  left, which may be only its log: keep the data and log folders, or it can start in English.

---

## Upgrading to 1.1.0

What may need an action from you:

- **Host logins** reach only the OmniRoute connection of the same account (same e-mail or refresh token), and host API keys are no longer written: add them in OmniRoute.
- **Native installs**: `HOST_HOME` is now used as it is. Remove `HOST_HOME=/host` from an environment copied from `.env.example`.
- **`--status`** exits 1 when the database can be read but not written.
- **API key required**: the example compose refuses chat without a key (`REQUIRE_API_KEY=true`). Create one in OmniRoute for your clients.
- **Pinned images**: the example compose runs `cheaperinference/omniroute:3.8.56` (it was `diegosouzapw/omniroute:latest`) and `headroom:0.46.0`. If yours already runs a newer release, keep your tag.
- **Dashboard host name.** A dashboard reached by a name with a dot (`panel.example.com`) needs that name in `ALLOWED_HOSTS`. IP addresses, names without a dot and the single sign-on public address are still accepted.
- **Scripts that reuse a session cookie** must send `Origin` on their POSTs, and a password change made with a session asks for the current password. Scripts using Basic Auth need nothing.
- **Local login off** (single sign-on): Basic Auth accepts only the recovery credential, no longer the local password.

---

## 2. Quick Start with Standalone Docker

If you already have an OmniRoute gateway running on your host machine or network:

```bash
docker run -d \
  --name omnirtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9092:9090 \
  -v omniroute_data:/app/data \
  -v "${HOME}:/host:ro" \
  -v omnirtksync_logs:/app/logs \
  -e DB_PATH=/app/data/storage.sqlite \
  -e LOG_DIR=/app/logs \
  -e OMNIROUTE_URL=http://host.docker.internal:20128 \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=your-secure-password \
  ghcr.io/pathbit/omnirtksync:latest
```

`omniroute_data` stands for the volume or folder that holds your gateway's `storage.sqlite`; the
example stack names it `omnirtksync-stack_omniroute_data`.

---

## 3. Production Deployment with Docker Compose

The standard production setup runs OmniRoute (gateway) and OmniRTKSync (synchronizer) on an isolated internal management network (`omnirtksync-net`) and on the shared inference network `rtk-inference-net`. That network is external: create it once with `docker network create rtk-inference-net`, or the stack does not start.

### Step 1: Initialize Configuration

```bash
cp .env.example .env
# Edit .env and configure INITIAL_PASSWORD, JWT_SECRET, and DASHBOARD_PASSWORD
```

### Step 2: Launch Stack

```bash
docker compose -f docker-compose.example.yml up -d
```

### Service Map and Port Allocation

| Service | Container Name | Internal Port | Host Published Port | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **OmniRoute** | `omnirtk-router` | `20128` | `127.0.0.1:8082` | Gateway API & Admin |
| **OmniRTKSync** | `omnirtk-sync` | `9090` | `127.0.0.1:9092` | Guardian Dashboard & Healthz |
| **Headroom** *(optional)* | `omnirtk-headroom` | `8787` | `127.0.0.1:8787` | Token Compression Proxy |

Dashboard access: **http://localhost:9092**

The gateway image name, the encryption key and the `user:` line, for OmniRoute and for its forks and rewrites, are in [Gateway Variants](Gateway-Variants.md).

---

## 4. Headroom (optional)

Headroom is a proxy that compresses what your coding tool sends to OmniRoute. Start its profile and
point the tool at `http://127.0.0.1:8787/v1` with your OmniRoute key:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

---

## 5. Remote access

Ports are bound to `127.0.0.1`. Read [Remote Access](Remote-Access.md) before enabling either
profile: in the wrong order, anyone who reaches the address can spend your LLM balances.

```bash
# Cloudflare: without TUNNEL_TOKEN, a quick tunnel; `docker logs omnirtk-tunnel` shows the address
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: joins your tailnet with TS_AUTHKEY and publishes nothing on it
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

The `tailnet` profile was not run for this page.

---

## 6. Container Healthchecks & Monitoring

Verify the status of all services:

```bash
docker compose -f docker-compose.example.yml ps
```

The synchronizer exposes `/healthz` on port 9090 (host 9092):
- `OK` (HTTP 200): the gateway's database is usable and writable, and the gateway answers.
- `DATABASE_NOT_READY` (HTTP 503): no usable database at `DB_PATH` (missing, another project's, or not writable by the container user).
- `GATEWAY_SERVICE_UNREACHABLE` (HTTP 503): the gateway does not answer at `OMNIROUTE_URL`.

Causes and fixes: [Troubleshooting](Troubleshooting.md#healthz-answers-503).
