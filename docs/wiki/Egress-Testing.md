# Testing where the traffic actually leaves from

*(Versão em português ao final.)*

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
tools/testa_saida_de_rede.sh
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

---

# Em português

Vincular uma conta a um proxy é fácil de configurar e difícil de verificar. O
painel mostra o vínculo, o teste do pool diz OK, e nada disso responde à pergunta
que importa: **quando o proxy cai, o gateway para — ou sai em silêncio pelo
endereço da própria máquina, carregando o token da conta?**

A diferença entre essas duas respostas é a diferença entre isolamento e aparência
de isolamento. Esta página é uma bancada que responde isso empiricamente.

## A bancada

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/testa_saida_de_rede.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Três containers, nenhum deles tocando a internet: dois proxies (para distinguir
"saiu por *um* proxy" de "saiu por *este* proxy") e um **árbitro**, que devolve
em JSON o endereço de origem que enxergou. É o `seen_from` que torna o resultado
verificável, sem palpite e sem depender de serviço de terceiro.

## O que o script verifica

1. **Linha de base** — sem proxy, o árbitro vê o endereço da máquina.
2. **Com proxy** — o árbitro vê o endereço *do proxy*.
3. **Dois proxies, dois endereços** — o que sustenta uma conta por endereço.
4. **Proxy fora do ar** — a requisição tem de **falhar**. Se ainda for atendida,
   ela saiu direto, e esse é o vazamento silencioso.
5. **Proxy de volta** — a saída volta com ele.

O passo 4 é o único que separa isolamento de aparência de isolamento.

## Apontando para um gateway real

O script, como vem, dirige o `curl` — isso verifica a bancada. Para medir a
decisão **do gateway**, configure o proxy nele e deixe-o fazer a requisição:
conecte o container do gateway à rede da bancada, entre na API de gestão dele
(`POST /api/auth/login`; sem sessão ela responde `401`), cadastre o proxy
(`POST /api/settings/proxies` com `name`, `type`, `host` e `port`), vincule a uma
conexão do gateway (`PUT /api/settings/proxies/assignments` com `scope`,
`scopeId` e `proxyId`) e acompanhe `docker logs -f omnirtk-proxy-a`.

Esses são os pedidos que o OmniRoute 3.8.56 aceitou. A um corpo com `proxyUrl`,
`isActive` ou `strictProxy` ele responde `400`, `Unrecognized keys`.

Uma linha como `10.77.32.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` é o
endereço do container do gateway passando pelo proxy — o vínculo funciona.

Depois derrube o proxy e gere tráfego de novo. **Se a requisição ainda for
atendida, o gateway caiu para saída direta.**

## O que foi medido aqui

Contra o OmniRoute 3.8.56 (medido em 25/12/2026). Os papéis da bancada foram
refeitos em redes Docker internas, com um provedor falso fazendo de árbitro; o
compose e o script acima não foram executados contra o gateway, e nenhum
provedor real foi chamado:

- o vínculo por conta funciona: o árbitro viu o endereço do proxy, e o proxy
  registrou um `CONNECT` vindo do container do gateway;
- com o proxy parado o **caminho de chat** falhou: `502` com
  `Proxy request failed: fetch failed (cause EHOSTUNREACH)`, depois `503` com
  `[Proxy Fast-Fail] Proxy unreachable`. O árbitro não viu nada: não houve
  saída direta;
- o **caminho de teste do proxy** do gateway, `POST /api/settings/proxy/test`,
  acusa o proxy morto: `{"success":false,"error":"Error: connect EHOSTUNREACH …"}`.
  Com o proxy no ar ele também respondeu `"success":false`, com
  `Connection timeout (10s)`: o teste pediu `api64.ipify.org` ao proxy, e a
  bancada interna recusa esse destino. Aqui só o texto do erro separa os dois;
- com o proxy de volta, o tráfego voltou a sair por ele.

Isso foi com o provedor numa faixa não privada (`203.0.113.0/24`, reservada
para documentação), e o proxy nessa faixa ou numa privada (`10.77.33.0/24`). O
que mudou o resultado foi o endereço do provedor: com o provedor na faixa
privada o gateway o alcançou **direto**, com o proxy no ar ou parado e em
qualquer das duas faixas, enquanto o log dele (`GET /api/usage/proxy-logs`)
registrava cada um desses pedidos sob o proxy da conta.

Ou seja: **teste o caminho que carrega o seu tráfego, e leia a resposta no
destino.** O log do próprio gateway não é essa resposta.
