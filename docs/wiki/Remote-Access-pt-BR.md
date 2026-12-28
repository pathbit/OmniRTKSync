# Acesso remoto: túnel, Tailscale e o que vem antes

[English](Remote-Access.md) | Português (Brasil) | [Español](Remote-Access-es.md)

Alcançar o gateway de outra máquina — o seu notebook fora de casa, um colega de
time, um celular — tem três respostas usuais. Elas diferem em quem consegue
chegar até você, e a ordem em que você liga as coisas decide se isso é seguro.

> **Esta página é sobre ENTRAR.** Fazer o tráfego SAIR por um endereço
> escolhido, para que cada conta tenha o próprio IP de origem, é outro problema,
> com outra resposta — veja [Saída de rede e várias sessões](Egress-And-Multi-Session-pt-BR.md).
> O Tailscale aparece nas duas páginas fazendo dois trabalhos sem relação.

---

## Leia antes de ligar qualquer coisa

O compose de exemplo e a stack de teste (`docker-compose.test.yml`) definem
`REQUIRE_API_KEY=true`: a inferência pede uma chave criada no painel do gateway.
Uma porta presa em `127.0.0.1` mantém as outras máquinas fora, não os contêineres desta.

Antes de desligar a chave, ou de expor o gateway, saiba o que foi medido no
OmniRoute 3.8.56, de um segundo contêiner na rede do gateway e de dentro do
namespace de rede do próprio gateway, com as mesmas respostas dos dois lados:

1. **A inferência não precisa de chave.** Com `REQUIRE_API_KEY=false`, o gateway atendeu
   `POST /v1/chat/completions`, `/v1/responses`, `/api/v1/chat/completions`,
   `/chat/completions`, `/responses` e `/codex/responses` sem chave nenhuma, e
   aceitou também uma chave inválida. Com isso e o gateway numa URL pública,
   **qualquer um que descubra a URL pode gastar as suas contas**. Com
   `REQUIRE_API_KEY=true`, todas responderam `401`.
2. **`GET /v1/models` não prova nada.** Com o login do gateway ligado, ela respondeu
   `401` com `REQUIRE_API_KEY` em `false` e em `true`; em `false`, o chat estava
   sendo atendido sem chave.
3. **`REQUIRE_LOGIN` não tem efeito neste gateway.** Com `INITIAL_PASSWORD`
   definida, o que o compose de exemplo exige, as rotas `/api/settings`, `/api/keys` e
   `/api/providers` do gateway responderam `401` sem sessão com a variável em
   `true` e em `false`. Quem decide é o ajuste `requireLogin` do próprio
   gateway, guardado no banco dele e ligado por padrão. Desligado ali
   (`POST /api/settings/require-login`), as mesmas rotas responderam `200` a um
   cliente sem sessão e o `POST /api/keys` do gateway criou uma chave:
   um gateway exposto entrega a própria configuração.

A ordem, portanto, não é preferência:

```
1. uma senha que você escolheu  + o requireLogin do gateway ligado
2. REQUIRE_API_KEY=true         + uma chave para as suas ferramentas
3. só então, o túnel ou o Tailscale
```

Para atender o chat sem chave só na sua própria máquina, defina `REQUIRE_API_KEY` como
`false` no `docker-compose.example.yml`; uma linha no `.env` não chega ao
gateway. O gateway também guarda essa flag no banco dele (`PUT /api/settings/feature-flags`),
e o valor salvo ali vence a variável: salva como `true` com a variável ainda
em `false`, passou a valer na hora; salva como `false` com a variável em
`true`, o chat voltou a ser atendido sem chave, também depois de reiniciar.

---

## Rodar como perfis do Compose

O OmniRoute 3.8.56 tem controles de túnel próprios (abaixo), mas nada no arquivo do compose
registra o que eles ligam. O compose de exemplo declara o túnel e a tailnet como serviços opcionais:

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # URL pública via Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # só a sua tailnet
```

Sem `--profile`, nenhum dos dois sobe. Siga antes a ordem acima. Nenhum dos perfis foi executado
para esta página.

**Cloudflare.** Sem `TUNNEL_TOKEN` no `.env`, o serviço inicia um quick tunnel para o gateway,
e o endereço sai no log:

```bash
docker logs omnirtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esse endereço é novo a cada subida e público para quem o tiver: serve para uma demonstração, não
para o dia a dia. Com `TUNNEL_TOKEN` (um túnel nomeado criado na Cloudflare) o endereço é estável,
o destino é o configurado no túnel, e você pode pôr o Cloudflare Access na frente, que autentica
antes de o pedido chegar ao gateway.

**Tailscale.** Crie uma chave efêmera em <https://login.tailscale.com/admin/settings/keys>, para
que o nó saia da sua tailnet quando o contêiner morrer, ponha-a no `.env` como `TS_AUTHKEY`, suba o
perfil e leia o nome do nó:

```bash
docker exec omnirtk-tailnet tailscale status
```

O nó entra na tailnet e não publica nem o gateway nem o painel. Para ter um endereço nela,
use a [Opção 2](#opção-2--tailscale-o-que-preferir).

---

## Opção 1 — túnel Cloudflare

O OmniRoute 3.8.56 tem controles de túnel próprios: a página Endpoint do painel
dele oferece Cloudflare Quick Tunnel, ngrok Tunnel e Tailscale Funnel. Na
imagem testada, `cloudflared` e `tailscale` não estão instalados, e a
instalação que esses controles oferecem não foi executada aqui. Para fazer sem
eles, rode você mesmo o `cloudflared` contra a porta publicada:

```bash
cloudflared tunnel --url http://127.0.0.1:8082
```

Ele imprime um endereço público `https://…trycloudflare.com` que alcança o seu
gateway sem abrir porta nenhuma no seu roteador.

**Quando serve:** você precisa de uma URL alcançável de qualquer lugar,
inclusive de aparelhos que você não controla, e aceita que o endereço seja
público para quem o tiver.

**O que saber:**

- A URL é **pública**. Não há lista de permissão — entre a internet e as suas
  contas só existem o login do gateway e o `REQUIRE_API_KEY`.
- O endereço muda cada vez que o túnel é religado, a menos que você traga o seu
  próprio túnel nomeado da Cloudflare.
- Rodar o `cloudflared` você mesmo significa que **nada confere o gateway antes**: o
  comando publica o gateway exatamente como está. Cumpra antes os passos 1 e 2
  da ordem acima e a questão não se coloca.

---

## Opção 2 — Tailscale (o que preferir)

A sua máquina entra na sua tailnet privada e o gateway passa a ser alcançável num
endereço `100.x.y.z`, ou num nome MagicDNS como `http://your-host:8082`.

**Quando serve:** quase sempre. Só os aparelhos que você cadastrou na sua
tailnet alcançam o gateway — o endereço não é público, e não há nada para um
estranho encontrar.

**Configurando à mão:**

```bash
# 1. No host que roda o gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Descubra o endereço que ele recebeu
tailscale ip -4        # ex.: 100.101.102.103

# 3. Publique o gateway na interface da tailnet em vez do loopback
#    (no compose, troque 127.0.0.1 pelo endereço da tailnet)
ports:
  - "100.101.102.103:8082:20128"

# 4. De outro aparelho já na tailnet
curl http://100.101.102.103:8082/v1/models
```

Prender ao endereço da tailnet em vez de `0.0.0.0` importa: `0.0.0.0` também
expõe o gateway à rede local — o Wi-Fi do café, a VLAN do escritório — que é
justamente o que você queria evitar.

O **MagicDNS** deixa isso legível: com ele ligado, `http://your-host:8082`
funciona de qualquer aparelho da tailnet, e o endereço sobrevive a uma troca de
IP.

---

## Opção 3 — o seu próprio proxy reverso

Um VPS com Caddy ou nginx na frente, o TLS terminado ali, Basic Auth ou mTLS por
cima. Dá mais trabalho, e é a única opção que permite pôr a sua própria camada de
autenticação na frente do gateway em vez de depender das flags dele.

Compensa quando várias pessoas dividem um gateway e você quer logs de acesso e
revogação por pessoa — nenhum dos dois o login do próprio gateway oferece.

---

## Qual deles

| | Tunnel | Tailscale | Proxy reverso |
| :--- | :--- | :--- | :--- |
| Quem alcança | qualquer um com a URL | só a sua tailnet | quem você deixar passar |
| Montagem | um comando | 3 comandos | trabalho de verdade |
| Endereço estável | não (a menos que nomeado) | sim (MagicDNS) | sim |
| Controle no painel do gateway (OmniRoute 3.8.56) | Cloudflare Quick Tunnel, ngrok Tunnel | Tailscale Funnel: roda `tailscale funnel`, que não é a montagem da Opção 2 | — |
| Padrão sensato | para uma demonstração pontual | **para o dia a dia** | montagens compartilhadas ou auditadas |

---

## Depois de expor, confira o que você expôs

```bash
# De outro aparelho, SEM credenciais — os dois têm de recusar
curl -s -X POST https://<seu-endereco>/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"x","messages":[{"role":"user","content":"ping"}]}'   # espera-se "Authentication required"
curl -si https://<seu-endereco>/api/settings | head -1   # espera-se 401

# O painel do sincronizador não deve ficar exposto de forma nenhuma
curl -si https://<seu-endereco>:9092/       | head -1     # espera-se conexão recusada
```

A primeira conferência é um pedido de chat de propósito. No OmniRoute 3.8.56, o
`GET /v1/models` do gateway respondeu `401` enquanto o chat era atendido sem chave, e com
`REQUIRE_API_KEY=false` o status do chat depende do modelo pedido (`200`,
`404`, ou um `401` que diz `provider_not_configured`). Só a mensagem
`Authentication required` diz que uma chave é exigida. A segunda conferência pede uma
rota administrativa porque `/` respondeu `307` com o login do gateway ligado e desligado.

O painel deste sincronizador não tem motivo para sair da máquina: ele lê o banco
do gateway e mostra a saúde das credenciais. Mantenha a porta dele em
`127.0.0.1`. O perfil `tunnel`, sem `TUNNEL_TOKEN`, aponta para o gateway e não
para o painel; o painel só precisa de um endereço público estável para a
[entrada federada](Single-Sign-On-pt-BR.md).

Se você o expuser assim mesmo, o login está preparado para isso: formulário
próprio com cookie de sessão, teto de dez tentativas por endereço a cada cinco
minutos (**429** com `Retry-After`), uma espera que dobra a cada falha e um
desafio de clique no formulário, que depois de três falhas nenhum cliente
consegue deixar de fora. O formulário, o Basic Auth que os scripts usam e a
entrada federada têm cada um a própria janela de dez. Cada credencial recusada
deixa uma linha `[LOGIN]` no log com o endereço, nunca o usuário nem a senha.

Quando um endereço enche uma janela, aquela porta responde **429** a tudo o que
vem dele, inclusive a senha certa e a credencial de recuperação, até que menos
de dez tentativas dele tenham menos de cinco minutos. Uma tentativa recusada não
é contada. Uma sessão já aberta continua funcionando. Atrás de um proxy reverso,
todo visitante chega com o endereço do proxy: liste o proxy em
`TRUSTED_PROXIES` e o painel passa a contar o endereço que o proxy declara em
`X-Forwarded-For`.

Um proxy tem mais duas tarefas. Se ele termina o TLS, faça-o enviar
`X-Forwarded-Proto: https`: sem isso o cookie de sessão sai sem `Secure`, a não
ser que a entrada federada esteja ligada e o pedido chegue com o `Host` do
endereço público dela. E o painel só atende a nomes que conhece: ponha o nome
público em `ALLOWED_HOSTS`, ou ele responde **421** (endereços IP, nomes sem
ponto e o endereço público da entrada federada já são aceitos).
