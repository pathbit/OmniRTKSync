# OmniRTKSync · OmniRoute Universal Token & Connection Synchronizer

[English](README.md) | Português (Brasil) | [Español](README.es.md)

[![CI](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Fomnirtksync-blue)](https://github.com/pathbit/OmniRTKSync/pkgs/container/omnirtksync)

O **OmniRTKSync** mantém funcionando as contas de um gateway [OmniRoute](https://github.com/cheaper-inference/OmniRoute).
Ele renova tokens OAuth antes do vencimento, reescreve datas de validade que o gateway não
consegue ler, remove travas de rate limit já vencidas e mostra por que cada conta foi ou não
renovada.

Projetos irmãos: [9RTKSync](https://github.com/pathbit/9RTKSync) para o 9Router e
[LiteLlmRTKSync](https://github.com/pathbit/LiteLlmRTKSync) para o LiteLLM.

## Recursos

- **Esquema nativo.** Trabalha direto na tabela `provider_connections` do `storage.sqlite` do
  gateway, inclusive com credenciais que o gateway cifra (`enc:v1`). O caminho é detectado quando
  `DB_PATH` não está definido.
- **Renovação OAuth.** Contas Google Antigravity, e as do Gemini CLI mantidas de um gateway mais
  antigo, são renovadas 15 minutos antes do vencimento (`REFRESH_MARGIN`). Chaves de API do host são
  comparadas, nunca gravadas.
- **Travas de rate limit.** Um `rate_limited_until` vencido é removido; um limite em curso não é
  mexido.
- **Painel.** Renderizado no servidor, na porta `9090` do contêiner, publicado em
  `127.0.0.1:9092`.

## Início rápido

Você precisa do [Docker com Compose](https://docs.docker.com/compose/install/) e do [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync
cp .env.example .env    # preencha INITIAL_PASSWORD e JWT_SECRET
docker network create rtk-inference-net    # uma vez; pule se já existir
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Abra `http://127.0.0.1:9092`. `/healthz` responde 200 quando o OmniRoute está pronto e acessível.

Quais forks e reescritas do OmniRoute funcionam, o nome da imagem e de onde vem a chave de cifra:
[Variantes de gateway](docs/wiki/Gateway-Variants-pt-BR.md).

## Como entrar

Usuário `admin` (ou `DASHBOARD_USER`), senha `DASHBOARD_PASSWORD` do `.env`. Não existe senha de
fábrica: com ela vazia, leia a credencial de recuperação e defina uma senha na tela
([Autenticação](docs/wiki/Authentication-pt-BR.md)):

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

## Imagens

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.2.2
docker pull ghcr.io/pathbit/omnirtksync:latest
```

Uma tag numérica fixa uma versão; `:latest` acompanha a versão estável mais nova. A
[última release no GitHub](https://github.com/pathbit/OmniRTKSync/releases/latest) lista a versão e o
digest. O [`docker-compose.example.yml`](docker-compose.example.yml) é a stack para copiar. Para
acrescentar o sincronizador a um gateway que você já roda, copie o serviço `omnirtk-sync`: mesmo volume de dados e `user:`, `DB_PATH`, `OMNIROUTE_URL` e a `STORAGE_ENCRYPTION_KEY` do gateway.

## Documentação

Comece pela [página inicial da wiki](docs/wiki/Home-pt-BR.md): instalação, todas as variáveis de
ambiente, o painel, o login, os logs e a solução de problemas. Vindo da 1.1.0: baixe a imagem nova
(`pull`) antes do `up -d --remove-orphans` e leia
[Atualizando para a 1.2.0](docs/wiki/Docker-Deployment-pt-BR.md#atualizando-para-a-120).

## Desenvolvimento

Requer Python 3.10 ou posterior. O CI testa automaticamente as duas versões menores estáveis mais recentes do Python ainda com suporte.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

Para rodar localmente, aponte `OMNIROUTE_URL` para o seu gateway, defina `WEB_HOST=127.0.0.1` e remova `DB_PATH`, `HOST_HOME` e `LOG_DIR`. Depois:

```bash
OmniRTKSync --status --db-path /path/to/storage.sqlite
OmniRTKSync --once --db-path /path/to/storage.sqlite
OmniRTKSync --daemon --db-path /path/to/storage.sqlite
```

O `docker-compose.test.yml` é uma bancada viva (um gateway real mais o sincronizador). Para conferir uma imagem construída: `pip install ".[test]"`, `docker build -t omnirtksync:test .` e
`TEST_DOCKER_IMAGE=omnirtksync:test python3 -m unittest tests/test_container.py`.

Ferramentas de agente: [recursos do AgentDevKit](.pbai4devs/README.md),
[seleção do projeto](.pbai4devs/project.json), [guia](docs/agent-tools.pt-BR.md).

## Como contribuir

- `main` é o único branch e é protegido: abra um pull request a partir de um fork e aguarde o CI.
- Os commits levam a identidade da pessoa que contribui. Agentes de código nunca assinam commits nem
  acrescentam atribuição de agente.
- Relate bugs e peça provedores nas [Issues do GitHub](https://github.com/pathbit/OmniRTKSync/issues).
- Gateway original: [OmniRoute no GitHub](https://github.com/cheaper-inference/OmniRoute).

## Licença

MIT. Veja [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

Feito com ❤️ pela [Pathbit](https://www.pathbit.com.br/)
