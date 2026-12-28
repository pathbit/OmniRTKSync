# Architecture

English | [Português (Brasil)](Architecture-pt-BR.md) | [Español](Architecture-es.md)

OmniRTKSync is a sidecar. It shares the OmniRoute SQLite file through a Docker volume and repairs the
state the gateway keeps about its own connections.

```
          ┌───────────────────────────────┐
          │  host home (read-only mount)  │
          │  ~/.gemini, ~/.config/…       │
          └───────────────┬───────────────┘
                          │ discovery
                          ▼
 ┌────────────┐   ┌───────────────┐   shared volume   ┌──────────────────────┐
 │  browser   │──►│  OmniRTKSync  │◄─────────────────►│ storage.sqlite       │
 │  :9092     │   │  :9090        │                   │ provider_connections │
 └────────────┘   └───────┬───────┘                   └──────▲───────────────┘
                          │ HTTP probe                       │
                          ▼                                  │
                  ┌───────────────┐                          │
                  │  OmniRoute    │──────────────────────────┘
                  │  :20128       │
                  └───────────────┘
```

---

## Modules

| Module | Responsibility |
| :--- | :--- |
| `cli.py` | Argument parsing, bootstrap of logging and the recovery credential, entry points, and `OmniSyncEngine.sync_all()`: one full pass over every connection. |
| `cron.py` | Background scheduler; keeps per-cycle history with the actions each produced. |
| `identity.py` | The only file that may differ from the sibling projects: name, colours, icon, ports, gateway. |
| `gateway.py` | Everything this synchronizer knows about the gateway: SQLite reads and writes, host credential discovery, and one handler per credential family (Google, generic OAuth, API key, local). Combos are read, never written. |
| `models.py` | `ConnectionRecord` and its derived properties (`is_oauth`, `is_local`, `remaining_seconds`, `health_status`). |
| `normalizer.py` | `parse_expiry_to_ms()`: an expiry in any stored form, as milliseconds. |
| `web.py` | HTTP server, routing, actions. |
| `render.py` | Server-side HTML rendering. |
| `i18n.py`, `prefs.py` | Interface language and its SQLite persistence. |
| `auth.py`, `logs.py` | Credential rules and the persistent file log. |
| `legacy.py` | Old routes, form fields, query parameters and log tags that are still accepted. |

---

## One synchronization pass

`OmniSyncEngine.sync_all()`, in `cli.py`, first checks that the file at `DB_PATH` is this
gateway's database; if not, the cycle is skipped and nothing is written
([Gateway Variants](Gateway-Variants.md)). Then, per connection:

1. **Leave alone what must not be touched.** A connection disabled in the gateway
   (`is_active = 0`) is not renewed, probed or written. A malformed row is reported and skipped;
   the others go on.
2. **Self-heal the format.** A numeric `expires_at` is rewritten as ISO-8601, and an expired
   `rate_limited_until` is cleared. A rate limit still running is left as it is.
3. **Pick a handler.** The first provider whose `can_handle()` matches wins:

   | Handler | Matches |
   | :--- | :--- |
   | `GoogleProvider` | Antigravity, Gemini CLI |
   | `GenericOAuthProvider` | The other OAuth families. Renews at the provider only for Claude, GitHub, Kiro, Codex and Kimi, and only when that provider's OAuth client ID is set in the environment |
   | `ApiKeyProvider` | Static API keys |
   | `LocalProvider` | Ollama, vLLM, LM Studio, OpenAI-compatible, any local `baseUrl` |

4. **Renew or probe.** OAuth handlers renew when the remaining validity drops below
   `REFRESH_MARGIN`. `LocalProvider` queries the instance's model catalog. `ApiKeyProvider` asks
   the provider whether the key is still accepted; a different key found on the host is reported
   and never written.
5. **Write back.** Only when something changed. A renewal is written only if the stored tokens
   are still the ones the cycle read; it writes the tokens, `expires_at` and `token_expires_at`.
   It sets `test_status` to `active` unless a rate limit is still running or the gateway parked
   the account (`banned`, `expired`, `deactivated`, `credits_exhausted`): that state and its
   error fields stay. A stored credential the key in use cannot decrypt is never replaced.

Every action is recorded twice: in the file log, and in the cycle entry the dashboard's **Logs**
button shows.

---

## Credential discovery on the host

`HostDiscoveryEngine` scans the read-only host mount for provider credential files — Antigravity
and Gemini CLI tokens under `~/.gemini/` and `~/.config/antigravity/`, plus any path given in
`ANTIGRAVITY_TOKEN_PATH`. A host login counts only for the connection of the same account (same
e-mail or same refresh token), and an Antigravity login only for Antigravity. For Antigravity and
Gemini CLI it supplies the refresh token when the connection has none, and the OAuth client that
goes with its own refresh token. For the other OAuth providers a host token that differs from the
stored one is written to the gateway. A host API key is only compared, never written.

---

## Interoperating with the gateway's format

The synchronizer and the gateway share a database, so they must agree on how values are shaped.
Three conventions matter:

- **`expires_at`.** A TEXT column. OmniRoute releases without the fix read it with
  `new Date(...)`, so a numeric epoch written as text became an Invalid Date and the connection
  had no known expiry; 3.8.56, the version tested, reads it. OmniRTKSync writes **ISO-8601 UTC**.
- **`token_expires_at`.** The gateway prefers it to `expires_at`, so a renewal writes both with
  the same instant.
- **`test_status`.** OmniRoute only treats `"active"` as healthy; `"ok"` is not recognised and
  makes the connection look like it is in an error state.

The sibling project targets a JSON-column schema where a number survives the round-trip, and the
rules are the opposite. Getting this wrong silently disables the gateway's proactive refresh —
see [Upstream Fixes](Upstream-Fixes.md).

---

## Web layer

- `ThreadingHTTPServer` with `daemon_threads`, so a slow request does not block the health probe.
- The gateway probe is cached for 30 s, so `/healthz` does not cost an outbound HTTP call per
  call.
- Client disconnects (`BrokenPipe`, `ConnectionReset`, `ConnectionAborted`) are swallowed; real
  errors still reach the default handler.
- Every page is built by `render.py` with the data already embedded — the database never leaves
  the server process.
- Actions are POST-Redirect-GET under `/actions/*`.

---

## State owned by the synchronizer

Written next to the database (or `DATA_DIR`), never inside the gateway's schema:

| File | Contents |
| :--- | :--- |
| `.dashboard_auth.json` | Legacy: credentials set from the screen by older versions; read only when `ui_prefs.sqlite` holds none. |
| `.dashboard_recovery` | Break-glass hash, mode `0600`. |
| `ui_prefs.sqlite` | Interface language, the credentials set from the screen (the password as a PBKDF2 hash) and single sign-on settings. |
| `.sso_client_secret` | OIDC client secret typed on the screen, mode `0600`. |
| `logs/omnirtksync.log` | Rotating persistent log. |

---

## Encryption at rest

OmniRoute can encrypt `access_token`, `refresh_token` and `api_key` in place, prefixing the stored
value with `enc:v1:` (`src/lib/db/encryption.ts`). The synchronizer uses the gateway's own key to
read encrypted credentials and to write renewed tokens in the same format. The key comes from
`STORAGE_ENCRYPTION_KEY` or, when that is empty, from the file the gateway writes beside its
database: see [Gateway Variants](Gateway-Variants.md).

The synchronizer preserves legacy plaintext reads. When a stored token cannot be decrypted, it is
not replaced, nothing is sent to the provider and the cycle logs a `FAILURE`. A token still stored in
plaintext is not replaced either while the table holds encrypted values and the key in use opens
none of them.
A value with the `enc:v1:` prefix is already ciphertext and the encryption helper leaves it intact.
