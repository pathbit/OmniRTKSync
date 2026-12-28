# Testar de onde o tráfego realmente sai

[English](Egress-Testing.md) | Português (Brasil)

Vincular uma conta a um proxy é fácil de configurar e difícil de verificar. O
painel mostra o vínculo, o teste do pool diz OK, e nada disso responde à pergunta
que importa: **quando o proxy cai, o gateway para — ou sai em silêncio pelo
endereço da própria máquina, carregando o token da conta?**

A diferença entre essas duas respostas é a diferença entre isolamento e aparência
de isolamento. Esta página é uma bancada que responde isso empiricamente.

## A bancada

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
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
