# Authentication

English | [Português (Brasil)](Authentication-pt-BR.md) | [Español](Authentication-es.md)

Browsers sign in through the `/login` form and get a session cookie, valid for eight hours or until
sign-out, which ends it on the server. Clients
that do not ask for HTML (`curl`, monitors) use HTTP Basic Auth. Both follow the same rule,
implemented in [`src/omni_rtksync/auth.py`](https://github.com/pathbit/OmniRTKSync/blob/main/src/omni_rtksync/auth.py)
and covered by `tests/test_auth_recovery.py`.

---

## The rule

A sign-in attempt is accepted when **any** of these holds:

1. **Stored credentials match.** Once a password has been set from the screen, those saved
   credentials are the only normal way in.
2. **`DASHBOARD_USER` and `DASHBOARD_PASSWORD` match.** With `DASHBOARD_PASSWORD` set, what the
   screen stored is ignored ([headless mode](#headless-mode)). With it empty this rule accepts
   nothing: there is no factory password.
3. **The user is `admin` and the password equals the recovery credential.** It is the break-glass path,
   whatever is stored.

With **Local login** off ([Single Sign-On](Single-Sign-On.md)) only the third is checked, and only
over HTTP Basic. Anything else is invalid. All comparisons use `hmac.compare_digest`, so a wrong
password does not leak information through response timing.

```
                   ┌──────────────────────────┐
 admin + hash ────►│  always accepted         │
                   └──────────────────────────┘
                   ┌──────────────────────────┐
 stored exists ───►│  only stored credentials │
                   └──────────────────────────┘
                   ┌──────────────────────────┐
 nothing stored ──►│  recovery credential     │
                   └──────────────────────────┘
```

---

## First sign-in

**There is no factory password.** A static default is a public credential: it ships in the
README, gets copied into every deployment, and is the first thing anyone tries. So the dashboard
has none.

On first boot a random recovery credential is generated, written to
`<DB_PATH dir>/.dashboard_recovery` with mode `0600`, and **never printed to the log** — the
container's stdout is routinely collected, forwarded and read by many people. Read it once:

```bash
docker exec <container> cat /app/data/.dashboard_recovery
```

Sign in with user `admin` and that value, then set your own password on the screen. Until you
do, the dashboard shows a security banner.

Changing the password asks for the current one. A session opened with the recovery credential asks
only for the new one: that is the way back after forgetting it.
From a browser session, `POST /api/change-password` takes it as `currentPassword`.
A new password has 8 to 20 characters, with an uppercase letter, a lowercase letter, a digit and a
special character.

To skip this entirely, set `DASHBOARD_USER` and `DASHBOARD_PASSWORD` in the environment
(see [Headless mode](#headless-mode)), or pin your own recovery value with
`DASHBOARD_RECOVERY_HASH`.

---

## Headless mode

Setting `DASHBOARD_PASSWORD` in the environment makes `DASHBOARD_USER` and `DASHBOARD_PASSWORD`
the **source of truth**. `DASHBOARD_USER` alone does not.

- The credentials saved from the screen (in `ui_prefs.sqlite`) are ignored.
- The dashboard refuses to change the password, with a message saying where the credentials come
  from; `POST /api/change-password` answers `409 Conflict`.

Without this, a single password change through the screen would leave both variables permanently
inert — the file would win forever, and a redeployed container would keep the old password.

To hand control back to the dashboard, remove both variables and restart.

---

## Break-glass recovery

If the screen password is lost, sign in with user **`admin`** and the **recovery credential** as the
password.

**Where the hash comes from**

1. `DASHBOARD_RECOVERY_HASH`, if set. Pin your own value here for reproducible deployments. The
   example compose passes it from `.env`.
2. Otherwise a random value generated on first boot, written to `.dashboard_recovery` next to the
   other dashboard state files, with mode `0600`. The log names the file, never the value:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

**Retrieving it**

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

**Notes**

- The recovery path only accepts the user `admin`. The hash alone, with any other user, is
  rejected.
- An empty recovery credential never grants access — a blank password cannot become a master key.
- If the directory is not writable the hash is generated in memory and lives only for that
  process run; the service still starts.

---

## Hardening

The dashboard and the SQLite database it reads must never be reachable from the internet.

- Publish the port on loopback only: `"127.0.0.1:9092:9090"`. The shipped compose example already
  does this.
- The page itself is served with `Cache-Control: no-store`, `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff` and `Referrer-Policy: same-origin`.
- `/api/status` sends no `Access-Control-Allow-Origin` header, so another site cannot read it
  from a browser.
- The rendered page never contains access tokens, refresh tokens or API keys — only provider,
  name, type, health and remaining validity.
- If you need remote access, put it behind a VPN or an authenticating reverse proxy. Do not
  expose port 9092 directly.
