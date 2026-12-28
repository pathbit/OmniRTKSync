# Remote access: tunnel, Tailscale and what must come first

English | [Português (Brasil)](Remote-Access-pt-BR.md) | [Español](Remote-Access-es.md)

Reaching the gateway from another machine — your laptop away from home, a
teammate, a phone — has three usual answers. They differ in who can reach you,
and the order in which you turn things on decides whether that is safe.

> **This page is about getting IN.** Sending traffic OUT through a chosen
> address, so each account has its own source IP, is a different problem with a
> different answer — see [Egress and Multi-Session](Egress-And-Multi-Session.md).
> Tailscale appears in both pages doing two unrelated jobs.

---

## Read this before enabling anything

The example compose and the test stack (`docker-compose.test.yml`) set
`REQUIRE_API_KEY=true`: inference asks for a key created in the gateway's dashboard.
A port bound to `127.0.0.1` keeps other machines out, not the containers on this one.

Before you turn the key off, or expose the gateway, know what was measured on
OmniRoute 3.8.56, from a second container on the gateway's network and from
inside the gateway's own network namespace, with the same answers on both sides:

1. **Inference needs no key.** With `REQUIRE_API_KEY=false` the gateway served
   `POST /v1/chat/completions`, `/v1/responses`, `/api/v1/chat/completions`,
   `/chat/completions`, `/responses` and `/codex/responses` without any key, and
   accepted an invalid key as well. With that and the gateway on a public URL,
   **anyone who learns the URL can spend your accounts**. With
   `REQUIRE_API_KEY=true` all of them answered `401`.
2. **`GET /v1/models` proves nothing.** With the gateway's login on it answered
   `401` with `REQUIRE_API_KEY` at `false` and at `true`; at `false`, chat was
   being served without a key.
3. **`REQUIRE_LOGIN` has no effect on this gateway.** With `INITIAL_PASSWORD`
   set, which the example compose demands, `/api/settings`, `/api/keys` and
   `/api/providers` answered `401` without a session with the variable at
   `true` and at `false`. What decides is the gateway's own `requireLogin`
   setting, kept in its database and on by default. Turned off there
   (`POST /api/settings/require-login`), the same routes answered `200` to a
   client with no session and `POST /api/keys` created a key:
   an exposed gateway hands over its own configuration.

So the order is not a preference:

```
1. a password you chose    + the gateway's requireLogin left on
2. REQUIRE_API_KEY=true    + a key for your tools
3. only then, the tunnel or Tailscale
```

To serve chat without a key on your own machine only, set `REQUIRE_API_KEY` to
`false` in `docker-compose.example.yml`; a line in `.env` does not reach the
gateway. The gateway also keeps this flag in its database (`PUT /api/settings/feature-flags`),
and the value saved there wins over the variable: saved as `true` with the
variable still `false`, it took effect at once; saved as `false` with the
variable at `true`, chat was served without a key again, also after a restart.

---

## Run them as Compose profiles

OmniRoute 3.8.56 has tunnel controls of its own (below), but nothing in the compose file records
what they turn on. The example compose declares the tunnel and the tailnet as optional services:

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # public URL through Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # your tailnet only
```

Without `--profile` neither starts. Follow the order above first. Neither profile was run for this
page.

**Cloudflare.** Without `TUNNEL_TOKEN` in `.env` the service starts a quick tunnel to the gateway,
and the address is in the log:

```bash
docker logs omnirtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

That address is new on every start and public to whoever has it: good for a demo, not for daily
use. With `TUNNEL_TOKEN` (a named tunnel created at Cloudflare) the address is stable, the
destination is the one configured in the tunnel, and you can put Cloudflare Access in front, which
authenticates before the request reaches the gateway.

**Tailscale.** Create an ephemeral key at <https://login.tailscale.com/admin/settings/keys>, so the
node leaves your tailnet when the container dies, put it in `.env` as `TS_AUTHKEY`, start the
profile and read the node's name:

```bash
docker exec omnirtk-tailnet tailscale status
```

The node joins the tailnet and publishes neither the gateway nor the dashboard. To have an address
on it, use [Option 2](#option-2--tailscale-the-one-to-prefer).

---

## Option 1 — Cloudflare tunnel

OmniRoute 3.8.56 has tunnel controls of its own: the Endpoint page of its
dashboard offers Cloudflare Quick Tunnel, ngrok Tunnel and Tailscale Funnel. In
the image tested `cloudflared` and `tailscale` are not installed, and the
install those controls offer was not run here. To do it without them, run
`cloudflared` yourself against the published port:

```bash
cloudflared tunnel --url http://127.0.0.1:8082
```

It prints a public `https://…trycloudflare.com` address that reaches your
gateway without opening any port on your router.

**When it fits:** you need a URL reachable from anywhere, including devices you
do not control, and you accept that the address is public to whoever has it.

**What to know:**

- The URL is **public**. There is no allow-list — the only thing between the
  internet and your accounts is the gateway's login and `REQUIRE_API_KEY`.
- The address changes every time the tunnel is re-enabled, unless you bring your
  own named Cloudflare tunnel.
- Running `cloudflared` yourself means **nothing checks the gateway first**: the
  command publishes the gateway exactly as it is. Do steps 1 and 2 of the order
  above first and the question does not arise.

---

## Option 2 — Tailscale (the one to prefer)

Your machine joins your private tailnet and the gateway becomes reachable at a
`100.x.y.z` address, or at a MagicDNS name like `http://your-host:8082`.

**When it fits:** almost always. Only devices you enrolled in your tailnet can
reach the gateway — the address is not public, and there is nothing for a
stranger to find.

**Setting it up by hand:**

```bash
# 1. On the host that runs the gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Find the address it received
tailscale ip -4        # e.g. 100.101.102.103

# 3. Publish the gateway on the tailnet interface instead of loopback
#    (in the compose, replace 127.0.0.1 with the tailnet address)
ports:
  - "100.101.102.103:8082:20128"

# 4. From another device already in the tailnet
curl http://100.101.102.103:8082/v1/models
```

Binding to the tailnet address rather than `0.0.0.0` matters: `0.0.0.0` also
exposes the gateway to the local network — the café Wi-Fi, the office VLAN —
which is exactly what you were avoiding.

**MagicDNS** makes this readable: with it on, `http://your-host:8082` works from
any device in the tailnet, and the address survives a change of IP.

---

## Option 3 — your own reverse proxy

A VPS with Caddy or nginx in front, TLS terminated there, Basic Auth or mTLS on
top. More work, and the only option that lets you put your own authentication
layer in front of the gateway instead of relying on its flags.

Worth it when several people share one gateway and you want access logs and
revocation per person — neither of which the gateway's own login gives you.

---

## Which one

| | Tunnel | Tailscale | Reverse proxy |
| :--- | :--- | :--- | :--- |
| Who can reach it | anyone with the URL | only your tailnet | whoever you let through |
| Setup | one command | 3 commands | real work |
| Stable address | no (unless named) | yes (MagicDNS) | yes |
| Control in the gateway's dashboard (OmniRoute 3.8.56) | Cloudflare Quick Tunnel, ngrok Tunnel | Tailscale Funnel: it runs `tailscale funnel`, which is not the setup of Option 2 | — |
| Sensible default | for a one-off demo | **for everyday use** | shared or audited setups |

---

## After exposing it, check what you exposed

```bash
# From another device, WITHOUT credentials — both should refuse
curl -s -X POST https://<your-address>/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"x","messages":[{"role":"user","content":"ping"}]}'   # expect "Authentication required"
curl -si https://<your-address>/api/settings | head -1   # expect 401

# The synchronizer dashboard should not be exposed at all
curl -si https://<your-address>:9092/       | head -1     # expect connection refused
```

The first check is a chat request on purpose. On OmniRoute 3.8.56
`GET /v1/models` answered `401` while chat was served without a key, and with
`REQUIRE_API_KEY=false` the chat status depends on the model asked for (`200`,
`404`, or a `401` that says `provider_not_configured`). Only the message
`Authentication required` says a key is required. The second check asks for an
admin route because `/` answered `307` with the gateway's login on and off.

The dashboard of this synchronizer has no reason to leave the machine: it reads the
gateway's database and shows credentials' health. Keep its port on
`127.0.0.1`. The `tunnel` profile, without `TUNNEL_TOKEN`, points at the gateway
and not at the dashboard; the dashboard only needs a stable public address for
[single sign-on](Single-Sign-On.md).

If you expose it anyway, the login is prepared for it: its own form with a
session cookie, a cap of ten attempts per address every five minutes
(**429** with `Retry-After`), a wait that doubles on each failure and a click
challenge on the form, which after three failures no client can leave out. The
form, the Basic Auth that scripts use and single sign-on each have their own window of ten. Each
refused credential leaves a `[LOGIN]` line in the log with the address, never the
user or the password.

Once an address fills a window, that door answers **429** to everything that
comes from it, the right password and the recovery credential included, until
fewer than ten of its attempts are less than five minutes old. A refused attempt is not counted. A session
that is already open keeps working. Behind a reverse proxy every visitor arrives
with the proxy's address: list the proxy in `TRUSTED_PROXIES` and the dashboard
counts the address the proxy declares in `X-Forwarded-For`.

A proxy has two more things to do. If it terminates TLS, have it send
`X-Forwarded-Proto: https`: without it the session cookie goes out without
`Secure`, unless single sign-on is on and the request arrives with the `Host`
of its public address. And the dashboard only answers to names it knows: put the
public name in `ALLOWED_HOSTS`, or it answers **421** (IP addresses, names
without a dot and the single sign-on public address are accepted already).
