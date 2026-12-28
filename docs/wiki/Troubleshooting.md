# Troubleshooting

English | [Português (Brasil)](Troubleshooting-pt-BR.md) | [Español](Troubleshooting-es.md)

Concrete symptoms, what they actually mean, and what to do.

---

## "The cron ran several times and never renewed the Antigravity token"

**Usually not a bug.** A token is only renewed once its remaining validity drops below
`REFRESH_MARGIN` (default 900 s = 15 min). A connection showing *24 min* remaining is correctly
left alone — renewing early would burn refresh-token rotations for nothing.

The dashboard states this per connection, in the details modal the **Details** button on the
connections table opens:

> Outside the 15 min margin: renewal expected in ~9 min

**When it *is* a problem:** the diagnosis in that modal says something else.

| Diagnosis | Meaning | Action |
| :--- | :--- | :--- |
| `No expiry recorded` | The connection has no `expires_at`. | It will be renewed on the next sweep; if it persists, check the gateway wrote the field. |
| `The stored expiry cannot be read` | `expires_at` holds a value that is not a date. | Fix it in the gateway, or reconnect the account. |
| `Token expired` | Renewal is due but has not succeeded. | Open **Logs** on the scheduler card — the failing cycle carries the provider error. |
| `Local instance did not answer the model catalog` | The local Ollama/vLLM is down. | Check the instance and its `baseUrl`. |

If you want renewal to happen sooner, raise the margin rather than shortening the interval:

```
REFRESH_MARGIN=1800     # renew during the last 30 minutes
```

---

## The local Ollama shows up but without its models

The connection is classified as **Local** and probed on `/api/tags` and `/v1/models`. If the
model list is empty:

- The connection has no `baseUrl` — the gateway stores it on the provider record; check it in the
  OmniRoute UI.
- The container cannot reach the host instance. From inside the container, `localhost` is the
  container, not your machine. Use `host.docker.internal` (Docker Desktop), the host's LAN IP, or
  the service name if the instance runs in Docker on the same network.
- The instance requires an API key the connection does not carry.
- The instance answers with a redirect (`http` to `https`, a trailing slash) and requires a key.
  The key is sent to the stored address only, never to the redirect target, and the message
  ends with `after a redirect: the key is not sent to the address the instance pointed at`.
  Store the final address as `baseUrl`.

A local instance that does not answer is marked `unreachable` and shows the **Unreachable**
badge — deliberately, so a dead instance is not silently reported as healthy.

---

## The dashboard shows stale data

The page is rendered on the server and served with `Cache-Control: no-store`, so a reload always
re-reads the database.

If the numbers still look wrong, the synchronizer may not be writing at all — check
`GET /healthz`, [below](#healthz-answers-503).

---

## `/healthz` answers 503

| Response | Meaning | Fix |
| :--- | :--- | :--- |
| `200 OK` | The database is this gateway's, this process can read and write it, and the gateway answers. | — |
| `503 DATABASE_NOT_READY` | The file at `DB_PATH` does not exist yet, is not this gateway's database, or cannot be read and written by the container user. | Run `--status`: it prints the reason. The cases are in [Gateway Variants](Gateway-Variants.md). |
| `503 GATEWAY_SERVICE_UNREACHABLE` | The database is fine and the gateway does not answer at `OMNIROUTE_URL`. Any HTTP status below 500 counts as an answer; the result is cached for 30 s. | Fix the address or start the gateway. |

---

## Log: `Nothing was written: the stored credential could not be decrypted with the key in use`

**Cause.** The key in use is not the one the gateway encrypted with — usually a
`STORAGE_ENCRYPTION_KEY` that was typed or generated instead of copied. Nothing is written, and
`--once` exits `1`. The same cause gives `Encrypted refresh token (enc:v1) that the key in use
cannot decrypt: nothing was sent to the provider`. An account whose tokens are still stored in plaintext gets
the same line when the key in use, or no key at all, opens none of the values the gateway
encrypted in the table: plaintext proves no key, so the rest of the table is asked.

**Fix.** Leave the variable empty, or set it to the gateway's own key; never define a new key on
a volume that already has data. Where the key is read from, per gateway:
[Gateway Variants](Gateway-Variants.md).

---

## `... does not have the OmniRoute schema`

**Cause.** The file at `DB_PATH` is another project's database, or a table or column this
synchronizer needs is missing. Nothing is read or written.

**Fix.** Point `DB_PATH` at the `storage.sqlite` of a supported gateway. The list, and the exact
messages, are in [Gateway Variants](Gateway-Variants.md).

---

## `This gateway keeps its state in JSON files`

**Cause.** The folder of `DB_PATH` holds the JSON state files of omniroute-rust and no
`storage.sqlite`. **Fix.** None: that gateway is not supported. See
[Gateway Variants](Gateway-Variants.md).

---

## `No permission to read ...` or `No permission to access ...`

**Cause.** The container user is not the user that owns the gateway's files; the message names
both uids. **Fix.** Set `user:` of the synchronizer service to the uid of the gateway process
(`"1000:1000"` in the example). With a file that can be read but not written, `--status` lists
the connections and exits `1`, `/healthz` answers `503 DATABASE_NOT_READY` and every write fails.

---

## `Recovery credential generated ..., but it could not be written`

**Cause.** The process cannot write in `DATA_DIR` (by default the folder of `DB_PATH`). The
recovery credential exists only until the process ends and cannot be read.

**Fix.** Give the service a `user:` that can write there, point `DATA_DIR` at a folder it can
write, or set `DASHBOARD_RECOVERY_HASH`. `DATA_DIR` must be in the `environment:` of the service:
the example compose does not pass it from `.env`.

---

## The models card says the gateway's database holds no synced model

**Cause.** The card reads the list the gateway stores in its database (`key_value`, namespace
`syncedAvailableModels`), not `/v1/models`. It is empty until the gateway records a model there.

**Fix.** Nothing in the synchronizer. heterion-router never stores that list: see
[Gateway Variants](Gateway-Variants.md).

---

## I forgot the dashboard password

Sign in with user `admin` and the **recovery credential** as the password. The value is never
written to the log; it is in a file beside the database:

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

To pin your own instead of relying on the generated one, set `DASHBOARD_RECOVERY_HASH` in
`.env` and recreate the container. See [Authentication](Authentication.md).

---

## The dashboard refuses to change the password (`409 Conflict` on the API)

The service is in headless mode: `DASHBOARD_PASSWORD` is set in the environment, which makes the
environment the source of truth. Change it there and restart, or leave it empty to hand control
back to the dashboard.

---

## Log files are not being written

The file log is best-effort — the synchronizer never refuses to start because of it. On startup
you will see:

```
[LOG] Log file unavailable in /app/logs: [Errno 13] Permission denied: '/app/logs/omnirtksync.log'
```

Fix the volume permissions, or point `LOG_DIR` somewhere writable. Events keep going to stdout
while `LOG_TO_STDOUT=1`.

---

## The synchronizers fight over the same port

They listen on **9090 inside their own container** by design. Only the published host port
differs: `9091` for 9RTKSync, `9092` for OmniRTKSync, `9093` for LiteLlmRTKSync. If you changed
`WEB_PORT`, change it in one container only — there is no reason for the internal ports to
differ.

---

## Connections keep getting skipped by the gateway

Three separate causes, worth telling apart:

- **Expired rate-limit lock.** The synchronizer clears `rate_limited_until` once its deadline has
  passed; check the scheduler **Logs** for `Expired rate-limit lock removed`. A limit still
  running is left alone, and a renewal does not clear it.
- **A state the gateway decided.** An account the gateway marked `banned`, `expired`,
  `deactivated` or `credits_exhausted`, or one disabled in the gateway, is not reset by the
  synchronizer. Fix it in the gateway.
- **A gateway-side parsing bug.** Both upstream gateways had a bug where a credential expiry in
  certain shapes silently disabled their own proactive refresh. See [Upstream Fixes](Upstream-Fixes.md).
