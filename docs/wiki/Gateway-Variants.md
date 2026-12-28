# Gateway variants

English | [Português (Brasil)](Gateway-Variants-pt-BR.md) | [Español](Gateway-Variants-es.md)

OmniRTKSync opens the gateway's `storage.sqlite` read-write: it writes only `provider_connections`
and reads `combos`, `api_keys`, `key_value` and, when they exist, the proxy tables. It decrypts and
encrypts credentials with the gateway's `enc:v1` scheme, and calls the gateway over HTTP only to
see whether it answers. So a variant works when it keeps the same file, the same tables with the
same column types, the same cipher and key, and a container user that can write the file.

## Compatibility

"As documented" means `docker-compose.example.yml` with only the gateway `image` changed.

| Gateway | Kind | Tested | Result | What to configure |
| :--- | :--- | :--- | :--- | :--- |
| OmniRoute (`cheaper-inference/OmniRoute`) | The original, TypeScript | `cheaperinference/omniroute:3.8.56` | Works as documented | Nothing. See "OmniRoute" below for the image name and the encryption key |
| heterion-router (`Egorich-print/heterion-router`) | Rust rewrite; same `storage.sqlite`, same `enc:v1` cipher | Release v0.1.0 binary, `linux/amd64` (no published image) | Works with configuration, within the gateway's limits | See "heterion-router" below |
| gomniroute (`kiliczsh/gomniroute`) | Go rewrite of the routing core, a CLI | Release v1.1.1 | Not supported | Nothing. Same file and table names, other column types and another cipher: refused, nothing is written |
| omniroute-rust (`liudasheng/omniroute-rust`) | Rust rewrite; state in JSON files, no SQLite | Built from source, commit `0cfd68e` (crate 1.2.4; no release binary, no image) | Not supported | Nothing. There is no `storage.sqlite` to open |

## What to set

### OmniRoute

```yaml
  omnirtk-router:
    image: cheaperinference/omniroute:3.8.56
```

**Image.** `cheaperinference/omniroute` (Docker Hub) and `ghcr.io/cheaper-inference/omniroute` are
the official names. The example composes pin `3.8.56`: the gateway's schema changes between
releases, and only that one was tested. The older name `diegosouzapw/omniroute` still receives
every release with the same digest; its mirror `ghcr.io/diegosouzapw/omniroute` is announced to
stop on 2027-06-30.

**Encryption key.** Leave `STORAGE_ENCRYPTION_KEY` empty, as the example does. The gateway ignores
an empty value, generates its own key and writes it to `server.env` in its data folder. The
synchronizer looks for the key in this order:

1. the `STORAGE_ENCRYPTION_KEY` environment variable, when it is not empty;
2. the `STORAGE_ENCRYPTION_KEY=` line of `server.env` in the folder of `DB_PATH`;
3. the same line of `.env` in that folder.

The cycle logs once where the key came from, never its value:
`Storage encryption key (enc:v1): source = server.env (/app/data/server.env)`.

**Existing volume.** Never define a new key: with a different key the gateway stops decrypting its
own credentials. To set the variable anyway, use the key the gateway generated, for both services:

```bash
docker exec omnirtk-router grep '^STORAGE_ENCRYPTION_KEY=' /app/data/server.env
```

`REQUIRE_LOGIN` has no effect on this gateway, at `true` or at `false`: what decides is the
gateway's own `requireLogin` setting, on by default, and while it is on the management API asks
for a login. The synchronizer does not use that API. See [Remote Access](Remote-Access.md).

### heterion-router

The project publishes no image. Build one from the release binary
`heterion-router-gateway-x86_64-unknown-linux-gnu.tar.gz`, with the process as uid `1000` and
`/app/data` owned by it. On an arm64 host it runs under emulation.

Lines that differ from `docker-compose.example.yml`:

```yaml
services:
  omnirtk-router:
    image: <your image with the release binary>
    platform: linux/amd64
    environment:
      - HETERION_ROUTER_HOST=0.0.0.0   # not on the first boot, see below
    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/20129 && printf 'GET /healthz HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3 | grep -q ' 200'"]

  omnirtk-sync:
    environment:
      - OMNIROUTE_URL=http://omnirtk-router:20129/healthz
```

- **Address and port.** The gateway listens on `127.0.0.1` unless `HETERION_ROUTER_HOST` says otherwise; `HOSTNAME` and `PORT` are ignored. The port is `20129` (`HETERION_ROUTER_PORT` changes it): change the container side of `ports:` too.
- **First boot.** With `HETERION_ROUTER_HOST=0.0.0.0` and no API key in its database the gateway exits with `non-loopback gateway requires at least one usable API key`. Start it once without that line, create a key with `POST /api/keys` from the gateway container's own network namespace (`docker run --rm --network container:omnirtk-router ...`), then add the line.
- **Healthcheck.** The image has no `node`: the example's healthcheck exits 127 and `depends_on: service_healthy` holds the synchronizer for ever. Use one the image can run, like the line above.
- **`OMNIROUTE_URL`.** Tested with `/healthz`. On this gateway `/` answers 404, and `/api` and `/v1` ask for a key.
- **Kept from the example, and required.** `DATA_DIR=/app/data` and the volume at `/app/data` on the gateway; `user: "1000:1000"`, the same volume and `DB_PATH=/app/data/storage.sqlite` on the synchronizer. The gateway sets its folder to `0700` and its files to `0600`, so the synchronizer must run with the uid of the gateway process.
- **Encryption key.** This gateway writes the key it generates to `/app/data/.env`, not `server.env`. The synchronizer reads it there (`source = .env (/app/data/.env)`), so the variable may stay empty. If you set it, use the value of that file in both services. The failure message about the key names both files (`server.env or .env (in the database folder)`); here the file is `.env`.
- **No effect on this gateway.** `INITIAL_PASSWORD`, `JWT_SECRET`, `REQUIRE_API_KEY`, `REQUIRE_LOGIN`, `NODE_ENV` and `NEXT_PUBLIC_BASE_URL`.

Limits of this gateway that no setting changes:

- It loads credentials only when it starts. A token the synchronizer wrote is used after `docker restart omnirtk-router`; until then the gateway keeps the one it loaded.
- It does not re-read the database before its own renewal: it overwrites what the synchronizer wrote, and a refresh token used in between is refused by the provider as reused.
- It never writes `test_status` and does not route by it: what the synchronizer writes there is informative only. It does not read `token_expires_at`.
- It does not store the list the **Registered models** card reads (`key_value`, namespace `syncedAvailableModels`), although its `GET /v1/models` lists models. The card stays empty and says the gateway's database holds no synced model.
- It has no proxy tables: the dashboard shows no proxy, which is correct.

## Gateways that are not supported, or cannot be used

Before reading or writing, the synchronizer checks the file at `DB_PATH`. When it is not this
gateway's database it refuses and gives the reason:

| Case | Reason |
| :--- | :--- |
| gomniroute, or any database whose `provider_connections.id` is not text | `<DB_PATH> does not have the OmniRoute schema: the provider_connections.id column is INTEGER and should be TEXT. Projects like gomniroute use the same file name with another schema and are not supported.` |
| A table or a required column is missing (`id`, `provider`, `access_token`, `refresh_token`, `expires_at`, `test_status`, `updated_at`). A database that holds only the `providerConnections` table, the 9Router layout, is this case | The same sentence with `the provider_connections table is missing` or `the provider_connections.<column> column is missing` |
| omniroute-rust: JSON state files in the folder of `DB_PATH`, and no SQLite file | `This gateway keeps its state in JSON files (dashboard-auth.json in <folder>) and has no storage.sqlite: OmniRTKSync does not work with it.` |
| The file is not SQLite | `<DB_PATH> is not a SQLite database (...)` |
| The container user cannot read the file, or cannot enter its folder (heterion-router sets it to `0700`) | `No permission to read <DB_PATH>: this process runs with uid <uid> and the file belongs to uid <owner>.` or `No permission to access <DB_PATH>: this process runs with uid <uid> and the folder <folder> belongs to uid <owner> (...)` |
| No file, and no JSON state beside it | `Gateway SQLite database not found at: <DB_PATH>.` |

| Mode | What it does with the reason |
| :--- | :--- |
| `--status` | Prints `[ERROR] <reason>` and exits `1` |
| `--once` | Prints `[ERROR] Could not read or update the SQLite database: <reason>` and exits `1` |
| Daemon | Logs `[FAILURE] <reason> Cycle skipped: nothing was written.` once and keeps running without reading or writing. Only in the last case of the table above it waits instead, logging `Waiting for the gateway to create the database at: <DB_PATH>`: the gateway may still be starting |
| `/healthz` | Answers `503 DATABASE_NOT_READY`, also when the file is readable but not writable by the container user. All bodies are in [Troubleshooting](Troubleshooting.md) |

Measured, with `DATA_DIR` and `LOG_DIR` outside the gateway's folder: the gomniroute database was
byte-for-byte the same after `--status`, two `--once` runs and 20 s of daemon; with omniroute-rust
nothing was created in or removed from the gateway's folder. Before the check the synchronizer
still creates its own files: `.dashboard_recovery` in `DATA_DIR`, which defaults to the folder of
`DB_PATH`, and the log in `LOG_DIR`.

## Check a deployment

```bash
# Exit 0: connections and combos listed; exit 1: the reason is printed
docker exec omnirtk-sync omnirtksync --status; echo "exit=$?"

# 200 OK, or 503 DATABASE_NOT_READY / GATEWAY_SERVICE_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9092/healthz

# Where the encryption key came from
docker logs omnirtk-sync 2>&1 | grep -F 'source =' | tail -1

# The reason behind a refusal or a write that did not happen
docker logs omnirtk-sync 2>&1 | grep -F '[ERROR]' | tail -3
```

## How this was tested

Live on 2026-12-25, in Docker, with fake data and no route out, using OmniRTKSync 1.0.4 plus the
changes this page describes, against the versions in the table; renewals ran against a fake token
endpoint. Not measured: any real provider; OmniRoute versions other than 3.8.56, and OmniRoute on
amd64; heterion-router natively on arm64 (the release has no Linux arm64 binary); host credential
discovery through the example's home mount; long runs under load; the gateways' own web dashboards.
