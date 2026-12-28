# Acesso remoto: túnel, Tailscale e o que vem antes

[English](Remote-Access.md) | Português (Brasil)

Alcançar o gateway de outra máquina tem três respostas usuais. Elas diferem em
**quem consegue chegar até você**, e a ordem em que você liga as coisas decide se
isso é seguro.

> **Esta página é sobre entrar.** Fazer o tráfego **sair** por um endereço
> escolhido, para que cada conta tenha o seu IP, é outro problema — veja
> [Egress and Multi-Session](Egress-And-Multi-Session-pt-BR.md). O Tailscale aparece nas
> duas páginas fazendo trabalhos diferentes.

## Leia antes de ligar qualquer coisa

O compose de exemplo e a stack de teste (`docker-compose.test.yml`) sobem com
`REQUIRE_API_KEY=true`: a inferência pede uma chave criada no painel do gateway.
Porta presa em `127.0.0.1` barra as outras máquinas, não os contêineres desta.

Antes de desligar a chave, ou de expor o gateway, saiba o que foi medido no
OmniRoute 3.8.56, de um segundo contêiner na rede do gateway e de dentro do
namespace de rede do próprio gateway, com as mesmas respostas dos dois lados:

1. **A inferência não pede chave.** Com `REQUIRE_API_KEY=false` o gateway
   atendeu `POST /v1/chat/completions`, `/v1/responses`,
   `/api/v1/chat/completions`, `/chat/completions`, `/responses` e
   `/codex/responses` sem chave nenhuma, e aceitou também uma chave inválida.
   Com isso e o gateway numa URL pública, **qualquer um que descubra o endereço
   gasta as suas contas**. Com `REQUIRE_API_KEY=true` todas responderam `401`.
2. **`GET /v1/models` não prova nada.** Com o login do gateway ligado ele
   respondeu `401` com `REQUIRE_API_KEY` em `false` e em `true`; em `false`, o
   chat estava sendo atendido sem chave.
3. **`REQUIRE_LOGIN` não tem efeito neste gateway.** Com `INITIAL_PASSWORD`
   definida, o que o compose de exemplo exige, `/api/settings`, `/api/keys` e
   `/api/providers` responderam `401` sem sessão com a variável em `true` e em
   `false`. Quem decide é a configuração `requireLogin` do próprio gateway,
   guardada no banco dele e ligada por padrão. Desligada ali
   (`POST /api/settings/require-login`), as mesmas rotas responderam `200` a um
   cliente sem sessão e `POST /api/keys` criou uma chave: um gateway exposto
   entrega a própria configuração.

A ordem, portanto, não é preferência:

```
1. uma senha escolhida por você   + o requireLogin do gateway ligado
2. REQUIRE_API_KEY=true           + uma chave para as suas ferramentas
3. só então, o túnel ou o Tailscale
```

Para atender chat sem chave só na sua máquina, mude `REQUIRE_API_KEY` para
`false` em `docker-compose.example.yml`; uma linha no `.env` não chega ao
gateway. O gateway também guarda essa flag no banco dele (`PUT /api/settings/feature-flags`), e o
valor gravado ali vence a variável: gravada como `true` com a variável ainda em
`false`, ela valeu na hora; gravada como `false` com a variável em `true`, o
chat voltou a ser atendido sem chave, também depois de reiniciar.

## Colocando de pé: os dois perfis do compose

O OmniRoute 3.8.56 tem controles de túnel no próprio painel: a página Endpoint
oferece Cloudflare Quick Tunnel, ngrok Tunnel e Tailscale Funnel. Na imagem
testada o `cloudflared` e o `tailscale` não vêm instalados, a instalação que
esses controles oferecem não foi executada aqui, e nada no compose registra o
que foi ligado por eles.

Este repositório declara o túnel e a tailnet como serviços opcionais, que sobem
e descem com o resto e deixam rastro em arquivo:

```bash
# URL pública, via Cloudflare
docker compose -f docker-compose.example.yml --profile tunnel up -d

# só quem está na sua tailnet
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Sem `--profile`, nenhum dos dois sobe — o padrão continua sendo o painel preso
ao loopback.

### Antes de ligar qualquer um dos dois

Uma senha sua no gateway, com o `requireLogin` dele ligado,
`REQUIRE_API_KEY=true` e uma chave para as suas ferramentas, nessa ordem: sem
chave exigida, quem souber a URL gasta as suas contas. O que foi medido está em
[Leia antes de ligar qualquer coisa](#leia-antes-de-ligar-qualquer-coisa).

### Cloudflare: quick tunnel ou túnel nomeado

Sem `TUNNEL_TOKEN` no `.env`, o serviço sobe um **quick tunnel**: zero
configuração, e o endereço sai no log.

```bash
docker logs omnirtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esse endereço é **novo a cada subida** e é **público para quem o tiver** — não há
lista de permissão. Serve para uma demonstração, não para o dia a dia.

Com `TUNNEL_TOKEN` preenchido (um túnel nomeado, criado no painel da Cloudflare),
o endereço passa a ser estável e você ganha o que interessa de verdade:
**Cloudflare Access na frente**, que autentica antes de a requisição chegar no
gateway. É a única das opções aqui em que a autenticação acontece fora do
produto.

```bash
# .env
TUNNEL_TOKEN=<o token que o painel da Cloudflare mostra ao criar o túnel>
```

### Tailscale: a opção que não publica nada

A diferença que decide a escolha: o túnel dá um endereço que **qualquer um**
alcança; a tailnet só admite dispositivo que você cadastrou. Para um painel que
lê credenciais, a segunda é quase sempre a certa.

```bash
# 1. gere uma chave efêmera em
#    https://login.tailscale.com/admin/settings/keys
# 2. ponha no .env
TS_AUTHKEY=tskey-auth-...

# 3. suba o perfil
docker compose -f docker-compose.example.yml --profile tailnet up -d

# 4. descubra o nome na tailnet
docker exec omnirtk-tailnet tailscale status
```

Chave **efêmera** de propósito: o nó some sozinho da sua tailnet quando o
contêiner morre, em vez de acumular máquinas fantasma na lista.

O nó entra na tailnet sem publicar o painel nem o gateway. Para ter um endereço
nela, use a configuração à mão da [Opção 2](#opção-2--tailscale-o-que-preferir).

### Qual dos dois

| | Cloudflare quick | Cloudflare nomeado | Tailscale |
| :--- | :--- | :--- | :--- |
| Quem alcança | qualquer um com a URL | quem o Access deixar | só a sua tailnet |
| Endereço estável | não | sim | sim |
| Precisa de conta | não | sim (grátis) | sim (grátis) |
| Autenticação fora do produto | não | **sim** (Access) | não (mas a rede já filtra) |
| Bom para | uma demonstração | equipe, uso diário | você e os seus aparelhos |

## Opção 1 — túnel Cloudflare

O OmniRoute 3.8.56 tem controles de túnel próprios: a página Endpoint do painel
dele oferece Cloudflare Quick Tunnel, ngrok Tunnel e Tailscale Funnel. Na imagem
testada o `cloudflared` e o `tailscale` não vêm instalados, e a instalação que
esses controles oferecem não foi executada aqui. Para fazer sem eles, rode o
`cloudflared` você mesmo contra a porta publicada:

```bash
cloudflared tunnel --url http://127.0.0.1:8082
```

Ele imprime um endereço público `https://…trycloudflare.com` que alcança o seu
gateway sem abrir porta nenhuma no seu roteador.

**Quando serve:** você precisa de uma URL alcançável de qualquer lugar,
inclusive de dispositivos que você não controla, e aceita que o endereço seja
público para quem o tiver.

**O que saber:** a URL é pública e não há lista de permissão — entre a internet
e as suas contas existem apenas o login do gateway e `REQUIRE_API_KEY`. O
endereço muda a cada reativação, a menos que você use um túnel nomeado seu. E
rodar o `cloudflared` à mão significa que **nada confere o gateway antes**: o
comando publica o gateway exatamente como ele está. Cumpra antes os passos 1 e
2 da ordem acima e a questão não se coloca.

## Opção 2 — Tailscale (o que preferir)

A sua máquina entra na sua tailnet e o gateway passa a ser alcançável num
endereço `100.x.y.z`, ou num nome MagicDNS como `http://seu-host:8082`.

**Quando serve:** quase sempre. Só os dispositivos que você cadastrou alcançam o
gateway — o endereço não é público e não há o que um estranho descubra.

**Configurando à mão:**

```bash
# 1. No host que roda o gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Descubra o endereço recebido
tailscale ip -4        # ex.: 100.101.102.103

# 3. Publique o gateway na interface da tailnet, em vez do loopback
ports:
  - "100.101.102.103:8082:20128"

# 4. De outro dispositivo já na tailnet
curl http://100.101.102.103:8082/v1/models
```

Prender no endereço da tailnet em vez de `0.0.0.0` importa: `0.0.0.0` também
expõe o gateway à rede local — o Wi-Fi do café, a VLAN do escritório — que é
justamente o que se queria evitar.

## Opção 3 — proxy reverso próprio

Um VPS com Caddy ou nginx na frente, TLS terminado ali, Basic Auth ou mTLS por
cima. Dá mais trabalho, e é a única opção que permite colocar a **sua** camada
de autenticação na frente do gateway em vez de depender das flags dele.

Compensa quando várias pessoas dividem um gateway e você quer log de acesso e
revogação por pessoa — coisas que o login do gateway não oferece.

## Depois de expor, confira o que você expôs

```bash
# De outro dispositivo, SEM credencial — os dois têm de recusar
curl -s -X POST https://<seu-endereco>/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"x","messages":[{"role":"user","content":"ping"}]}'   # espera-se "Authentication required"
curl -si https://<seu-endereco>/api/settings | head -1   # espera-se 401
```

O primeiro teste é um pedido de chat de propósito. No OmniRoute 3.8.56 o
`GET /v1/models` respondeu `401` enquanto o chat era atendido sem chave, e com
`REQUIRE_API_KEY=false` o status do chat depende do modelo pedido (`200`, `404`
ou um `401` que diz `provider_not_configured`). Só a mensagem
`Authentication required` diz que a chave é exigida. O segundo teste pede uma
rota administrativa porque `/` respondeu `307` com o login do gateway ligado e
desligado.

O painel deste sincronizador não tem motivo para sair da máquina: ele lê o banco
do gateway e mostra a saúde das credenciais. Mantenha a porta dele em
`127.0.0.1`. O perfil `tunnel`, sem `TUNNEL_TOKEN`, aponta para o gateway e não
para o painel; o painel só precisa de endereço público estável para o
[acesso federado](Single-Sign-On-pt-BR.md).

Se você expuser assim mesmo, o login já está preparado: formulário próprio com
cookie de sessão, teto de dez tentativas por endereço a cada cinco minutos
(**429** com `Retry-After`), espera que dobra a cada falha e um desafio de
clique no formulário, que depois de três falhas nenhum cliente consegue deixar de
fora. O formulário, o Basic Auth dos scripts e o acesso federado têm cada um a sua janela de dez, e
cada credencial recusada deixa uma linha `[LOGIN]` no log com o endereço, nunca
com usuário ou senha.

Quando um endereço enche uma janela, aquela porta responde **429** a tudo o que
vem dele, a senha certa e a credencial de recuperação inclusive, até restarem
menos de dez tentativas dele nos últimos cinco minutos. A tentativa recusada não conta. A sessão que já
está aberta continua valendo. Atrás de um proxy reverso todo visitante chega com
o endereço do proxy: liste o proxy em `TRUSTED_PROXIES` e o painel passa a contar
o endereço que ele declara em `X-Forwarded-For`.

O proxy tem mais duas tarefas. Se termina o TLS, que envie
`X-Forwarded-Proto: https`: sem ele o cookie de sessão sai sem `Secure`, a não
ser que o acesso federado esteja ligado e o pedido chegue com o `Host` do
endereço público dele. E o painel só atende a nomes que conhece: ponha o nome
público em `ALLOWED_HOSTS`, ou ele responde **421** (endereços IP, nomes sem
ponto e o endereço público do SSO já valem).
