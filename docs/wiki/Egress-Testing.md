# Testing where the traffic actually leaves from

English | [Português (Brasil)](Egress-Testing-pt-BR.md) | [Español](Egress-Testing-es.md)

Binding an account to a proxy is easy to configure and hard to verify. The
dashboard shows the binding, the pool test says OK, and none of that answers the
question that matters: **when the proxy goes down, does the gateway stop — or
does it quietly go direct, through the machine's own address, carrying the
account's token?**

The difference between those two answers is the difference between isolation and
the appearance of isolation. This page is a bench that answers it empirically.

---

## The bench

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Three containers, none of which touch the internet:

| Container | Address | Role |
| :--- | :--- | :--- |
| `omnirtk-proxy-a` | `10.77.32.11` | an HTTP proxy |
| `omnirtk-proxy-b` | `10.77.32.12` | a second one, so "went through *a* proxy" and "went through *this* proxy" can be told apart |
| `omnirtk-echo` | `10.77.32.20` | the referee: answers with the source address it saw |

The referee is what makes this verifiable. It returns JSON:

```json
{"seen_from": "10.77.32.11", "via": "1.1 squid/6.13", "forwarded_for": "10.77.32.2"}
```

`seen_from` is the whole point — no guessing, no third-party IP service, no
dependency on network luck.

## What the script checks

1. **Baseline** — with no proxy, the referee sees the machine's address.
2. **Through a proxy** — the referee sees the *proxy's* address instead.
3. **Two proxies, two addresses** — what makes one-account-per-address possible.
4. **Proxy down** — the request must **fail**. If it still succeeds, it went
   direct, and that is the silent leak.
5. **Proxy back** — the egress returns with it.

Step 4 is the only one that separates isolation from its appearance.

## Pointing it at a real gateway

The script as shipped drives `curl`, which verifies the bench itself. To measure
the **gateway's** decision, configure the proxy in the gateway and let it make
the request:

```bash
# 1. put the gateway on the bench network
docker network connect omnirtk-egress-net <gateway-container>

# 2. log in: the gateway's management API answers 401 without a session
curl -s -c cookies.txt -X POST http://127.0.0.1:8082/api/auth/login \
  -H 'Content-Type: application/json' -d '{"password":"<INITIAL_PASSWORD>"}'

# 3. register the proxy through the gateway's own API
curl -s -b cookies.txt -X POST http://127.0.0.1:8082/api/settings/proxies \
  -H 'Content-Type: application/json' \
  -d '{"name":"bench","type":"http","host":"10.77.32.11","port":3128}'

# 4. bind it to a gateway connection (ids: step 3 and GET /api/providers)
curl -s -b cookies.txt -X PUT http://127.0.0.1:8082/api/settings/proxies/assignments \
  -H 'Content-Type: application/json' \
  -d '{"scope":"account","scopeId":"<connection-id>","proxyId":"<proxy-id>"}'

# 5. watch the proxy log while traffic flows
docker logs -f omnirtk-proxy-a
```

These are the requests OmniRoute 3.8.56 accepted. To a body with `proxyUrl`,
`isActive` or `strictProxy` it answers `400`, `Unrecognized keys`.

A line like `10.77.32.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` is the
gateway's container address going through the proxy — the binding works.

Then stop the proxy and send traffic again. **If the request still succeeds, the
gateway fell back to direct.**

## What was measured here

Against OmniRoute 3.8.56 (measured on 2026-12-25). The roles of the bench were
rebuilt on internal Docker networks, with a fake provider as the referee; the
compose file and the script above were not run against the gateway, and no real
provider was called:

- the account binding works: the referee saw the proxy's address, and the proxy
  logged a `CONNECT` coming from the gateway's container;
- with the proxy stopped the **chat path** failed: `502` with
  `Proxy request failed: fetch failed (cause EHOSTUNREACH)`, then `503` with
  `[Proxy Fast-Fail] Proxy unreachable`. The referee saw nothing: no fallback to
  direct;
- the gateway's **proxy test path**, `POST /api/settings/proxy/test`, reports
  the dead proxy: `{"success":false,"error":"Error: connect EHOSTUNREACH …"}`.
  With the proxy up it answered `"success":false` too, with
  `Connection timeout (10s)`: the test asked the proxy for `api64.ipify.org`,
  which the internal bench refuses. Here only the error text separates the two;
- with the proxy back, the traffic left through it again.

That was with the provider on a non-private range (`203.0.113.0/24`, reserved
for documentation), and the proxy on that range or on a private one
(`10.77.33.0/24`). What changed the result was the provider's address: with the
provider on the private range the gateway reached it **directly**, proxy up or
stopped and on either range, while its own log (`GET /api/usage/proxy-logs`)
recorded each of those requests under the account's proxy.

So: **test the path that carries your traffic, and read the answer at the
destination.** The gateway's own log is not that answer.
