# Configuration

Everything is reachable from the environment. You never have to open the dashboard to configure
the service — that is a hard contract, covered by `tests/test_config_env.py`.

Values are read from the process environment first, then from a `.env` file in the working
directory (`load_dotenv` never overwrites a variable that is already set).

---

## Database and host discovery

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DB_PATH` | auto-detected | Path to the OmniRoute SQLite file. When unset, the first existing candidate wins: `/app/data/storage.sqlite`, `/app/data/data.sqlite`, then `.omniroute/data/storage.sqlite`, `.omniroute/storage.sqlite` and `.omniroute/data.sqlite` under `HOST_HOME`. |
| `HOST_HOME` | auto-detected | Host home directory mounted into the container. A value you set is used as it is: when that folder does not exist, or the container user cannot reach it because it may not traverse a parent folder, no host credential is discovered and the log says so once. A folder it can reach but not open gives no credential and no log line, and neither does a credential file the container user may not read (such a file is usually mode `0600` and owned by your user on the host): on a host whose user is not the uid of the `user:` line, nothing is discovered until that uid is given read access to the files and to the folders above them. Unset, `/root/host` or `/host` is used when it exists, otherwise the process home. The example mounts it at `/host`: a container user other than root cannot enter `/root`, so a home mounted under it is never read. |
| `DATA_DIR` | — | Base directory for the panel's own state files (`ui_prefs.sqlite`, with the panel credentials and preferences, and `.dashboard_recovery`). Defaults to the directory holding `DB_PATH`. |
| `ANTIGRAVITY_TOKEN_PATH` | — | Extra path to an Antigravity/Gemini credential file, searched before the built-in list. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | — | OAuth client used to renew Google accounts, when neither the connection nor the host login carries one. |
| `ANTIGRAVITY_CLIENT_ID`/`_SECRET`, `GEMINI_CLI_CLIENT_ID`/`_SECRET` | — | A pair per tool, which wins over `GOOGLE_CLIENT_*`. |

---

## Gateway connectivity

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OMNIROUTE_URL` | `http://127.0.0.1:20128` | Base URL of the OmniRoute gateway, used by `/healthz` and by the **Test connection** button. |

The gateway probe result is cached for 30 seconds.

---

## Synchronization and scheduling

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SYNC_INTERVAL` | `300` | Seconds between synchronization passes. |
| `REFRESH_MARGIN` | `900` | Seconds of remaining validity below which a token is renewed. |
| `CRON_INTERVAL` | inherits `SYNC_INTERVAL` | Overrides `SYNC_INTERVAL` when set. There is one loop, and this is its interval. |
| `CRON_ENABLED` | `1` | `0` disables the automatic scheduler entirely. Synchronization then only happens on a manual trigger (`--once`, the **Sync now** button, or `POST /api/sync`). |
| `CREDENTIAL_CHECK_ENABLED` | `1` | Asks each provider whether the stored credential is still accepted. `0` turns the live check off and the panel falls back to reporting `Not checked`. The credential goes only to the address it is stored for: when that address redirects, also to itself (`http` to `https`, a trailing slash), the key does not follow and the check reports `unreachable` with `Redirected: the credential is not sent to another address`. Store the final address in the connection. |
| `CREDENTIAL_CHECK_TIMEOUT` | `8` | Seconds allowed per credential probe. |
| `STORAGE_ENCRYPTION_KEY` | *(empty)* | The key the gateway encrypts credentials with (`enc:v1`, AES-256-GCM). Empty is allowed: the key is then read from `server.env`, then `.env`, in the folder of `DB_PATH`, where the gateway writes the one it generates. Never invent a key for an existing volume. With no key found, an encrypted credential is not replaced and nothing is sent to the provider. See [Gateway Variants](Gateway-Variants.md). |

> **A token is only renewed inside the margin.** With the defaults, a token with 24 minutes left
> is *not* renewed, because 24 min > 15 min. That is correct behavior, not a failure — the
> dashboard states the reason per connection. See [Troubleshooting](Troubleshooting.md).

---

## Web dashboard

| Variable | Default | Description |
| :--- | :--- | :--- |
| `ENABLE_WEB_DASHBOARD` | `1` | `0` runs the synchronizer headless, with no HTTP server at all. |
| `WEB_HOST` | `0.0.0.0` | Listen interface **inside** the container. Keep the published port bound to `127.0.0.1` on the host. |
| `WEB_PORT` | `9090` | Internal port. Identical in the three synchronizers; the published host port is what differs (`9092` here, `9091` for 9RTKSync, `9093` for LiteLlmRTKSync). |
| `ALLOWED_HOSTS` | *(empty)* | Extra names the panel answers to, comma separated (`*` accepts any). IP addresses, names without a dot and the single sign-on public address are always accepted; any other `Host` receives `421`. |
| `TRUSTED_PROXIES` | *(empty)* | Reverse proxies whose `X-Forwarded-For` is believed, as addresses or networks (`172.18.0.0/16`), so the attempt ceiling counts the visitor and not the proxy. |

---

## Authentication

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DASHBOARD_USER` | `admin` | Panel user. |
| `DASHBOARD_PASSWORD` | *(empty)* | Panel password. Left empty, the first sign-in uses the recovery credential generated on first boot. |
| `DASHBOARD_RECOVERY_HASH` | generated | Break-glass credential: sign in as `admin` with this value as the password. When unset, a random value is generated on first boot, stored with mode `0600`; the log names the file, never the value. |

**Headless mode.** Setting `DASHBOARD_PASSWORD` makes the environment the source of truth: the
credentials saved from the screen are ignored, and the panel refuses to change the password
(`POST /api/change-password` answers `409 Conflict`). Leave it empty to hand control back to the
dashboard.

Full rules in [Authentication](Authentication.md).

---

## Logging

| Variable | Default | Description |
| :--- | :--- | :--- |
| `LOG_DIR` | `<DB_PATH dir>/logs` | Directory for log files. Unset, it falls back to `~/.omnirtksync/logs` when the folder of `DB_PATH` is not writable. The example compose sets `/app/logs`, where it mounts the log volume. |
| `LOG_RETENTION_DAYS` | `30` | Days before rotated files are purged. Minimum `1`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `LOG_TO_STDOUT` | `1` | `0` stops mirroring events on the container stdout. |

Details in [Logging](Logging.md).

---

## CLI overrides

Command-line flags take precedence over the environment for a single run:

```bash
OmniRTKSync --status  --db-path /path/to/storage.sqlite
OmniRTKSync --once    --db-path /path/to/storage.sqlite
OmniRTKSync --daemon  --db-path /path/to/storage.sqlite --interval 60 --margin 1200 --port 9090
OmniRTKSync --daemon  --no-web
```

---

## Fully headless example

No dashboard, no interactive setup, scheduler on a one-minute cadence, logs kept for 90 days:

```yaml
environment:
  - DB_PATH=/app/data/storage.sqlite
  - OMNIROUTE_URL=http://omnirtk-router:20128
  - SYNC_INTERVAL=60
  - REFRESH_MARGIN=1200
  - ENABLE_WEB_DASHBOARD=0
  - LOG_DIR=/app/logs
  - LOG_RETENTION_DAYS=90
  - LOG_TO_STDOUT=0
# The image ships a HEALTHCHECK that probes /healthz, which only the dashboard
# serves. With the dashboard off, that probe can never succeed and the container
# is reported unhealthy forever -- which also stops any `depends_on:
# service_healthy` from ever being satisfied. Disable the check along with the
# dashboard:
healthcheck:
  disable: true
```

> **Portugues:** a imagem traz um HEALTHCHECK que consulta `/healthz`, servido
> apenas pelo painel. Com o painel desligado a sonda nunca passa e o container
> fica eternamente marcado como *unhealthy*, travando qualquer
> `depends_on: service_healthy`. Desligue a verificacao junto com o painel, como
> no exemplo acima.
