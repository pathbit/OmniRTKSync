# Multiple sessions on one account: where the traffic comes from

English | [Português (Brasil)](Egress-And-Multi-Session-pt-BR.md) | [Español](Egress-And-Multi-Session-es.md)

Providers let one account hold several concurrent sessions. What causes trouble
is not the number of sessions — it is **how they look from the outside**. When a
gateway fans many accounts out through a single machine, every one of those
accounts shows the same source address, and the pattern is what draws attention.

This page documents what the gateway already gives you to control that, and what
the synchronizer shows about it. Every schema detail below was read from the running `decolua/9router` and
`diegosouzapw/omniroute` images — each section names the gateway it describes.
Nothing here is a claim about any provider's policy, which we cannot verify and
do not restate.

---

## What OmniRoute already models

Three tables, all present in the shipped schema:

| Table | What it holds |
| --- | --- |
| `proxy_registry` | The egress endpoints: `host`, `port`, `username`, `password`, `region`, `country_code`, plus measured `latency_ms`, `quality_score`, `anonymity` and `google_access`. |
| `proxy_assignments` | The binding: `proxy_id`, `scope`, `scope_id`, `position`. Unique on `(scope, scope_id, proxy_id)`. |
| `proxy_scope_rotation` | Per scope: `strategy`, `cursor`, `sticky_window_minutes`, `rotated_at`. |

`scope` takes three values in the code: **`global`**, **`provider`** and
**`account`**. Two more switches live on the connection row itself:
`provider_connections.proxy_enabled` and `per_key_proxy_enabled`.

### The property that matters

The selector short-circuits when a scope resolves to exactly one proxy — with a
single entry it is returned directly, without consulting rotation at all.

That gives you the arrangement you want with no extra machinery:

> **One proxy assigned at `scope='account'` for a given connection id = that
> account always egresses from that address.**

Measured on OmniRoute 3.8.56, that held for a provider on a non-private address,
and the request failed when the proxy was down. A provider on a private range
was reached directly, proxy up or stopped. The measurement is in
[Egress Testing](Egress-Testing.md).

Where rotation *is* involved, `sticky_window_minutes` keeps the same choice for
a window; the stored default when a scope row is created is **30 minutes**.
Rotation is the opposite of what you want per account: it makes one account
appear from several addresses over time.

### How to set it up

Through OmniRoute's own screens and API — the synchronizer never writes here:

1. Register each egress under OmniRoute's own **Settings → Proxies** screen (`/api/settings/proxies` — the gateway's API, not this dashboard's).
2. Bind one to the connection, choosing the **account** scope, so the assignment
   lands with `scope='account'` and `scope_id` equal to the connection id.
3. Turn on `proxy_enabled` for that connection.
4. Leave exactly **one** proxy in that scope. One entry means no rotation.

Verification, without leaving the box:

```sql
SELECT c.name,
       COALESCE(NULLIF(r.name,''), r.host || ':' || r.port) AS egress
FROM provider_connections c
LEFT JOIN proxy_assignments a ON a.scope = 'account' AND a.scope_id = c.id
LEFT JOIN proxy_registry    r ON r.id = a.proxy_id
ORDER BY c.name;
```

Any row with `egress` NULL shares the host's address with every other such row.

---

## What 9Router models

9Router keeps the pools in the `proxyPools` table and the binding **inside the
connection**, under `providerSpecificData`:

- `proxyPoolId` — which pool this connection egresses through;
- `connectionProxyEnabled` — the per-connection switch, which must be `true`.

Same principle, different storage: the binding belongs to the connection rather
than to a separate assignment table.

---

## What the synchronizer shows

The dashboard surfaces the binding **read-only**, per connection:

- **own egress** — the account has its own egress, and the dashboard names it;
- **shares the gateway address with N accounts** — no binding. The warning appears from the
  second such account onwards; a single one shows **gateway address (only account)**;
- **egress unknown** — the database carries no proxy information for the account.

The synchronizer never creates, edits or deletes a proxy, an assignment or a
rotation strategy. It reads, and it tells you what it found. Ownership of the
routing stays with the gateway, which is the only component that can actually
apply it to a request.

---

## Tailscale, and what it does and does not solve

Tailscale is one way to *obtain* egress addresses; it is not a replacement for
the binding above.

- An **exit node** gives the gateway host one stable outbound address — the
  node's. Useful when you want a known, stable address instead of whatever your
  ISP hands out. But it is **one address for the whole host**: with several
  accounts on one gateway, they all still share it. An exit node alone does not
  separate accounts.
- **Several exit nodes** do separate them, but only if each account is bound to
  a different one — and the binding is exactly the `scope='account'` assignment
  described above. Tailscale supplies the addresses; OmniRoute decides which
  account uses which.
- `--advertise-exit-node` plus `--exit-node` are per-host settings. To route
  per-account you still need one HTTP/SOCKS endpoint per node, registered in
  `proxy_registry` like any other egress.

The same holds for any provider of addresses — a VPS, a residential proxy, a
second uplink. The part that separates accounts is the per-account binding, not
the technology that produced the address.

### Reasonable defaults

- One egress per account when several accounts of the same provider live on one
  gateway.
- Prefer **stability over rotation** for a named account: an account whose
  address changes every few minutes looks less like a person, not more.
- Keep egress and account in the same region when the provider is
  region-sensitive; `proxy_registry.country_code` is there for that.
- Check `google_access` on the registry row before binding a Google-backed
  connection to it — the column exists because not every egress can reach it.
