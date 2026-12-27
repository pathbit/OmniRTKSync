# OmniRTKSync

**OmniRoute Universal Token & Connection Synchronizer** — a high-availability guardian for
[OmniRoute](https://github.com/cheaper-inference/OmniRoute) gateways. It keeps OAuth accounts alive, heals
credential formats the gateway cannot read, clears stale rate-limit locks, and reports exactly
why each connection was or was not renewed.

The source of these guides is [`docs/wiki/`](https://github.com/pathbit/OmniRTKSync/tree/main/docs/wiki) in the main repository. Open a pull request there to update the guides. GitHub Actions republishes them when changes reach `main` after the Wiki has been initialized.

---

## Pages

| Page | What it covers |
| :--- | :--- |
| [Installation](Installation.md) | Docker Compose and local virtual environment |
| [Docker Deployment](Docker-Deployment.md) | Docker run, Compose, Headroom, Caveman, Tunnel, Tailscale |
| [Gateway Variants](Gateway-Variants.md) | OmniRoute, its forks and rewrites: which ones work, and the lines to set for each |
| [Configuration](Configuration.md) | Every environment variable — the full headless contract |
| [Dashboard](Dashboard.md) | The server-rendered panel, language switcher, cron logs |
| [Authentication](Authentication.md) | Credentials, headless mode, break-glass recovery |
| [Single Sign-On](Single-Sign-On.md) | Identity-provider sign-in and recovery for the dashboard |
| [Logging](Logging.md) | Persistent file log, rotation, 30-day retention |
| [Architecture](Architecture.md) | How the sync engine talks to the OmniRoute database |
| [Remote Access](Remote-Access.md) | Tunnel, Tailscale, and what has to be on before either |
| [Egress Testing](Egress-Testing.md) | A bench that proves where the traffic actually leaves from |
| [Egress and Multi-Session](Egress-And-Multi-Session.md) | Why several accounts sharing one outbound address is the risk, and what the gateway models |
| [Licensing and Capacity](Licensing-And-Capacity.md) | How many subscriptions for how many developers — the formula, the measured demand, and the divisor nobody publishes |
| [Troubleshooting](Troubleshooting.md) | Concrete symptoms and what they actually mean |
| [Upstream Fixes](Upstream-Fixes.md) | Bugs found in the gateways and the patches sent upstream |

---

## What it does

**Credential format healing.** OmniRoute keeps `expires_at` in a TEXT column and reads it with
`new Date(...)`. A value in a shape that parser rejects silently stops the gateway's proactive
refresh for that connection, and the account 401s until someone re-authenticates by hand.
OmniRTKSync writes ISO-8601 there, the gateway's own native format.

**Proactive OAuth renewal.** Google Antigravity tokens, and Gemini CLI ones kept from an older
gateway (OmniRoute 3.8.56 no longer offers that login), are refreshed before they
expire, using a configurable margin (`REFRESH_MARGIN`, default 15 minutes). OAuth credentials found
on the host (`~/.gemini/`, `~/.config/antigravity/`) are used for the renewal of the same account
only (same e-mail or same refresh token); an API key found on
the host is only compared with the stored one, never written. What a renewal writes, and what it
leaves alone, is in [Architecture](Architecture.md).

**Rate-limit unlocking.** An expired `rate_limited_until` is cleared, so a connection stops being
skipped once its cooldown has actually passed. A limit still running is left as it is.

**Local provider health.** Ollama, vLLM, LM Studio and any OpenAI-compatible local instance are
probed for their model catalog. A local instance that stops answering is marked `unreachable`
instead of being assumed healthy.

**Server-rendered dashboard.** Port `9090` inside the container (published on `9092`), bound to
loopback. The page is assembled on the server with the data already embedded — the browser never
queries the SQLite database.

---

## The sibling project

If you run the original [9Router](https://github.com/decolua/9router) instead of OmniRoute, use
[9RTKSync](https://github.com/pathbit/9RTKSync), which targets that gateway's JSON-column
schema. The two projects share the same dashboard, logging, authentication and configuration
contract; only the database layer and the provider set differ. For a
[LiteLLM](https://github.com/BerriAI/litellm) proxy there is a third sibling,
[LiteLlmRTKSync](https://github.com/pathbit/LiteLlmRTKSync): it shares the authentication, session
and logging code, but reads the proxy's administrative API and never writes to the gateway.

The three synchronizers listen on **port 9090 inside their container**. The published host
ports differ so they can run side by side: `9091` for 9RTKSync, `9092` for OmniRTKSync, `9093`
for LiteLlmRTKSync.

---

## Signing in to the dashboard

**http://localhost:9092**, user `admin` (or `DASHBOARD_USER`). There is no factory
password: set `DASHBOARD_PASSWORD` in `.env`, or sign in with the recovery credential generated on
first boot. See [Authentication](Authentication.md).

## License

MIT — see [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

Built by [Pathbit](https://www.pathbit.com.br/).
