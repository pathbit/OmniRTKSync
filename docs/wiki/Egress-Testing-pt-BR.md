# Testar de onde o tráfego realmente sai

[English](Egress-Testing.md) | Português (Brasil) | [Español](Egress-Testing-es.md)

Vincular uma conta a um proxy é fácil de configurar e difícil de verificar. O
painel mostra o vínculo, o teste do pool diz OK, e nada disso responde à pergunta
que importa: **quando o proxy cai, o gateway para — ou sai em silêncio direto,
pelo endereço da própria máquina, carregando o token da conta?**

A diferença entre essas duas respostas é a diferença entre isolamento e a
aparência de isolamento. Esta página é uma bancada que responde isso
empiricamente.

---

## A bancada

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Três contêineres, nenhum deles tocando a internet:

| Contêiner | Endereço | Papel |
| :--- | :--- | :--- |
| `omnirtk-proxy-a` | `10.77.32.11` | um proxy HTTP |
| `omnirtk-proxy-b` | `10.77.32.12` | um segundo, para distinguir "saiu por *um* proxy" de "saiu por *este* proxy" |
| `omnirtk-echo` | `10.77.32.20` | o árbitro: responde com o endereço de origem que enxergou |

É o árbitro que torna isso verificável. Ele devolve JSON:

```json
{"seen_from": "10.77.32.11", "via": "1.1 squid/6.13", "forwarded_for": "10.77.32.2"}
```

O `seen_from` é o ponto — sem palpite, sem serviço de IP de terceiro, sem depender
de sorte na rede.

## O que o script verifica

1. **Linha de base** — sem proxy, o árbitro vê o endereço da máquina.
2. **Por um proxy** — o árbitro passa a ver o endereço *do proxy*.
3. **Dois proxies, dois endereços** — o que torna possível uma conta por endereço.
4. **Proxy fora do ar** — a requisição precisa **falhar**. Se ainda assim der
   certo, ela saiu direto, e esse é o vazamento silencioso.
5. **Proxy de volta** — a saída volta com ele.

O passo 4 é o único que separa isolamento de aparência de isolamento.

## Apontando para um gateway real

O script, como vem, usa o `curl`, o que verifica a própria bancada. Para medir a
decisão **do gateway**, configure o proxy no gateway e deixe-o fazer a
requisição:

```bash
# 1. ponha o gateway na rede da bancada
docker network connect omnirtk-egress-net <gateway-container>

# 2. faça login: a API de gestão do gateway responde 401 sem sessão
curl -s -c cookies.txt -X POST http://127.0.0.1:8082/api/auth/login \
  -H 'Content-Type: application/json' -d '{"password":"<INITIAL_PASSWORD>"}'

# 3. cadastre o proxy pela própria API do gateway
curl -s -b cookies.txt -X POST http://127.0.0.1:8082/api/settings/proxies \
  -H 'Content-Type: application/json' \
  -d '{"name":"bench","type":"http","host":"10.77.32.11","port":3128}'

# 4. vincule-o a uma conexão do gateway (ids: passo 3 e GET /api/providers)
curl -s -b cookies.txt -X PUT http://127.0.0.1:8082/api/settings/proxies/assignments \
  -H 'Content-Type: application/json' \
  -d '{"scope":"account","scopeId":"<connection-id>","proxyId":"<proxy-id>"}'

# 5. acompanhe o log do proxy enquanto há tráfego
docker logs -f omnirtk-proxy-a
```

Estas são as requisições que o OmniRoute 3.8.56 aceitou. A um corpo com `proxyUrl`,
`isActive` ou `strictProxy` ele responde `400`, `Unrecognized keys`.

Uma linha como `10.77.32.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` é o
endereço do contêiner do gateway passando pelo proxy — o vínculo funciona.

Depois pare o proxy e gere tráfego de novo. **Se a requisição ainda der certo, o
gateway caiu para a saída direta.**

## O que foi medido aqui

Contra o OmniRoute 3.8.56 (medido em 25/12/2026). Os papéis da bancada foram
reconstruídos em redes internas do Docker, com um provedor falso como árbitro; o
arquivo compose e o script acima não foram executados contra o gateway, e nenhum
provedor real foi chamado:

- o vínculo por conta funciona: o árbitro viu o endereço do proxy, e o proxy
  registrou um `CONNECT` vindo do contêiner do gateway;
- com o proxy parado, o **caminho do chat** falhou: `502` com
  `Proxy request failed: fetch failed (cause EHOSTUNREACH)`, depois `503` com
  `[Proxy Fast-Fail] Proxy unreachable`. O árbitro não viu nada: nenhuma queda
  para a saída direta;
- o **caminho de teste de proxy** do gateway, `POST /api/settings/proxy/test`, informa
  o proxy morto: `{"success":false,"error":"Error: connect EHOSTUNREACH …"}`.
  Com o proxy no ar ele respondeu `"success":false` também, com
  `Connection timeout (10s)`: o teste pediu ao proxy o `api64.ipify.org`,
  que a bancada interna recusa. Aqui só o texto do erro separa os dois casos;
- com o proxy de volta, o tráfego voltou a sair por ele.

Isso foi com o provedor numa faixa não privada (`203.0.113.0/24`, reservada
para documentação), e o proxy nessa faixa ou numa privada
(`10.77.33.0/24`). O que mudou o resultado foi o endereço do provedor: com o
provedor na faixa privada, o gateway o alcançou **direto**, com o proxy no ar ou
parado e em qualquer das duas faixas, enquanto o log do próprio gateway
(`GET /api/usage/proxy-logs`) registrou cada um desses pedidos sob o proxy da conta.

Ou seja: **teste o caminho que carrega o seu tráfego, e leia a resposta no
destino.** O log do próprio gateway não é essa resposta.
