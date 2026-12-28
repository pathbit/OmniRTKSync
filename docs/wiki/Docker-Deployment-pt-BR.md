# Guia de Implantação via Docker e Docker Compose

[English](Docker-Deployment.md) | Português (Brasil)

Como rodar o **OmniRTKSync** e o **OmniRoute** com Docker e Docker Compose.

## 1. Pacotes oficiais e versões de imagem

As imagens oficiais para `linux/amd64` e `linux/arm64` são publicadas no GitHub Container Registry. Use a tag numérica para fixar uma release ou `:latest` para acompanhar a versão estável mais recente. Consulte a [última release no GitHub](https://github.com/pathbit/OmniRTKSync/releases/latest) para ver a tag atual. No Compose, fixe a mesma tag no campo `image`.

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.1.0
docker pull ghcr.io/pathbit/omnirtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/omnirtksync:1.1.0
```

O manifesto lista `linux/amd64` e `linux/arm64`. O campo `Digest` deve coincidir com o valor nas notas da release no GitHub.

Para reverter, use a tag numérica que estava em produção.

## Atualizando para a 1.2.0

A 1.2.0 passa nomes de arquivos, identificadores, rotas e ferramentas para o inglês. As rotas,
campos de formulário e parâmetros antigos e o perfil `tunel` do compose continuam funcionando. O
que pode pedir uma ação sua:

- **Rode uma vez:** `docker compose -f docker-compose.example.yml up -d --remove-orphans` (com `--profile tunnel` se você usa o túnel).
  O serviço do túnel agora é `omnirtk-tunnel`. Um túnel iniciado com o nome antigo continua rodando,
  e mantém o gateway público, até ser removido.
- **Entre de novo.** As sessões abertas terminam quando o contêiner reinicia.
- **As marcas do log mudaram.** `[FALHA]` agora é `[FAILURE]`, `[SUCESSO]` é `[SUCCESS]`, `[PAINEL]`
  é `[DASHBOARD]`, os avisos trazem só o nível `[WARNING]` no lugar de `[AVISO]`, e a linha de
  comando imprime `[ERROR]` no lugar de `[ERRO]`. Atualize alertas que procurem as marcas antigas.
- **Ferramentas renomeadas, sem atalho:** `tools/testa_saida_de_rede` virou `tools/check_egress.sh`
  e `tools/valida_docs` virou `tools/validate_docs.py`.

## Atualizando para a 1.1.0

O que pode pedir uma ação sua:

- **Logins do host** só chegam à conexão do OmniRoute da mesma conta (mesmo e-mail ou mesmo refresh token), e chaves de API do host não são mais gravadas: cadastre-as no OmniRoute.
- **Instalação nativa**: o `HOST_HOME` passa a ser usado como está. Remova `HOST_HOME=/host` de um ambiente copiado do `.env.example`.
- **`--status`** sai com 1 quando o banco pode ser lido mas não gravado.
- **Chave de API exigida**: o compose de exemplo recusa chat sem chave (`REQUIRE_API_KEY=true`). Crie uma no OmniRoute para os seus clientes.
- **Imagens fixadas**: o compose de exemplo usa `cheaperinference/omniroute:3.8.56` (era `diegosouzapw/omniroute:latest`) e `headroom:0.46.0`. Se a sua instalação já roda uma versão mais nova, mantenha a sua tag.
- **Nome de host do painel.** Um painel acessado por um nome com ponto (`painel.exemplo.com`) precisa desse nome em `ALLOWED_HOSTS`. Endereços IP, nomes sem ponto e o endereço público do login único continuam aceitos.
- **Scripts que reaproveitam o cookie de sessão** precisam enviar `Origin` nos POSTs, e a troca de senha feita com sessão pede a senha atual. Scripts com Basic Auth não precisam de nada.
- **Login local desligado** (login único): o Basic Auth aceita somente a credencial de recuperação, não mais a senha local.

## 2. Implantação Rápida com Docker Run

Para executar o sincronizador apontando para um OmniRoute já existente:

```bash
docker run -d \
  --name omnirtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9092:9090 \
  -v omniroute_data:/app/data \
  -v "${HOME}:/host:ro" \
  -v omnirtksync_logs:/app/logs \
  -e DB_PATH=/app/data/storage.sqlite \
  -e LOG_DIR=/app/logs \
  -e OMNIROUTE_URL=http://host.docker.internal:20128 \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=sua-senha-segura \
  ghcr.io/pathbit/omnirtksync:latest
```

`omniroute_data` é o volume ou a pasta que guarda o `storage.sqlite` do seu gateway; a stack de
exemplo o chama de `omnirtksync-stack_omniroute_data`.

## 3. Implantação Completa com Docker Compose

```bash
# 1. Prepare as variáveis de ambiente: preencha INITIAL_PASSWORD e JWT_SECRET no .env
cp .env.example .env

# 2. Crie a rede compartilhada, uma vez
docker network create rtk-inference-net

# 3. Inicie a stack
docker compose -f docker-compose.example.yml up -d
```

Acesse o painel web em: **http://localhost:9092**

O nome da imagem do gateway, a chave de cifra e a linha `user:`, para o OmniRoute e para os forks e reescritas dele, estão em [Variantes de gateway](Gateway-Variants-pt-BR.md).

## 4. Headroom (opcional)

O Headroom é um proxy que compacta o que a sua ferramenta envia ao OmniRoute. Suba o perfil e aponte
a ferramenta para `http://127.0.0.1:8787/v1` com a sua chave do OmniRoute:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

## 5. Acesso remoto

As portas ficam em `127.0.0.1`. Leia [Acesso remoto](Remote-Access-pt-BR.md) antes de ligar
qualquer um dos perfis: na ordem errada, quem alcançar o endereço gasta as suas contas.

```bash
# Cloudflare: sem TUNNEL_TOKEN é um quick tunnel; `docker logs omnirtk-tunnel` mostra o endereço
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: entra na sua tailnet com o TS_AUTHKEY e não publica nada nela
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

O perfil `tailnet` não foi executado para esta página.
