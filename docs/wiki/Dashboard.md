# Dashboard

The panel is **rendered on the server**. The HTML arrives with the data already embedded; the
browser never queries the SQLite database, and the page works with JavaScript disabled. jQuery
and Bootstrap only provide comfort — modals, the dropdown, and disabling a button once clicked.

Reachable at **http://localhost:9092** (internal port 9090), behind the `/login` form; clients that do not ask for HTML use HTTP Basic
Auth.

---

## Layout

| Section | What it shows |
| :--- | :--- |
| Security banner | Only while no password has been set, from the screen or with `DASHBOARD_PASSWORD`. |
| Metric cards | Total connections, OAuth accounts, API keys, registered combos. |
| Gateway card | Gateway URL, HTTP status, latency, database summary, **Test connection**. |
| Scheduler card | State, next run, tokens renewed, last result, **Logs**. |
| Connections table | Provider, name, type, health, remaining validity, **Details** (button that opens the modal carrying the renewal diagnosis). |
| Resilience combos | Registered combos and their model cascade. |
| Registered models | What OmniRoute has synced: empty until a connection's models are synced there. |

---

## Refreshing

Every control is a real HTTP request that redirects back to the freshly rendered page
(POST-Redirect-GET), so what you see after an action is the new state, never a cached one.

| Control | Effect |
| :--- | :--- |
| **Sync now** | Triggers one scheduler cycle immediately, then reports what changed. The run lands in the history alongside the automatic ones. |
| **Test connection** | Invalidates the 30 s probe cache and really calls the gateway. |

The page is served with `Cache-Control: no-store, must-revalidate`, so a browser reload always
hits the server.

---

## Renewal diagnosis

The single most useful piece of information, shown in the **details modal** each connection's
**Details** button opens. Previously the panel showed only `0 renewed`, with no way to tell
"nothing needed renewing" from "renewal failed". Now each connection carries the reason:

| Diagnosis | Meaning |
| :--- | :--- |
| `Outside the 15 min margin: renewal expected in ~9 min` | Healthy. The token is still far from expiry. |
| `Within the 15 min margin: will be renewed on the next sweep` | Renewal is due and will happen. |
| `Token expired: renewal will be attempted on the next sweep` | Past due — check the scheduler logs if it persists. |
| `No expiry recorded: will be renewed on the next sweep` | The gateway stored no expiry. |
| `The stored expiry cannot be read` | The stored value is not a date; the row shows `Unreadable expiry`. |
| `Static key: never expires, nothing to renew` | API-key provider. |
| `Local instance answered with 4 model(s)` | Local provider, reachable. |
| `Local instance did not answer the model catalog` | Local provider down. |
| `No address stored for this connection: not checked` | Nothing to probe: the gateway keeps the address elsewhere, or the provider has none. Nothing is written. |

The margin comes from `REFRESH_MARGIN`.

For a static key or a local instance, the **Last renewal** column and the details modal show
when its check result was last recorded (`Result recorded`). A result that did not change is not written again, so the time is
that of the last change, or of OmniRoute's own connection test, not of the last cycle.

---

## Scheduler logs

**Logs** on the scheduler card opens the per-cycle history. Each entry expands to the actions
that cycle produced — renewals, self-healing, provider errors. A cycle that failed is flagged in
red, both in the list and with a badge on the button itself.

A cycle with nothing to do shows as exactly that, rather than an empty screen you have to guess
about.

The in-memory history keeps the last cycles; the durable record is the file log
(see [Logging](Logging.md)).

---

## Language

Default **Português**, with **English** and **Español** in the flag dropdown (real flag icons from
`flag-icons`, not emoji).

The choice is persisted in **SQLite** — `ui_prefs.sqlite`, a database of the synchronizer's own,
next to the other panel state files. Never in the gateway's database (that would couple our schema
to theirs), and not only in the browser, which keeps a copy in a cookie and in its own storage
(that copy dies with the browser profile).

A missing translation key falls back to Portuguese, then to English.

---

## Local providers

An Ollama, vLLM or LM Studio instance usually needs a facade API key, which used to make it show
up as a cloud provider. It is now recognised as **Local** and its row carries the `baseUrl` and
the models the instance actually serves, discovered through `/api/tags` or `/v1/models`.

An instance that stops answering is marked `unreachable` and shows the **Unreachable** badge,
instead of being assumed healthy.

A connection with no key or token is probed at whatever address it has. It reads as **Local** when
that address is `localhost`, `127.0.0.1`, `0.0.0.0`, `::1`, `host.docker.internal`, a `.local`
name or a single-word host name, such as a Docker service (`http://ollama:11434`).

---

## Security

- No access token, refresh token or API key is ever rendered.
- `Cache-Control: no-store`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin`.
- `/api/status` no longer sends `Access-Control-Allow-Origin: *`.
- Publish the port on `127.0.0.1` only.

More in [Authentication](Authentication.md).

---

## JSON endpoints

Kept for automation; the dashboard itself does not use them.

| Endpoint | Method | Purpose |
| :--- | :--- | :--- |
| `/healthz` | GET | Unauthenticated health probe: `200 OK`, `503 DATABASE_NOT_READY` or `503 GATEWAY_SERVICE_UNREACHABLE`. What each one means is in [Troubleshooting](Troubleshooting.md#healthz-answers-503). |
| `/api/status` | GET | State as JSON. `status` is always `online`; `gatewayReachable` says whether the gateway answers (`true`, `false`, or `null` when no gateway address is set). |
| `/api/cron-status` | GET | Scheduler state and history. |
| `/api/sync` | POST | Trigger a synchronization pass. |
| `/api/cron-run` | POST | Trigger one scheduler cycle. |
