# Instalação

[English](Installation.md) | Português (Brasil) | [Español](Installation-es.md)

Há dois caminhos suportados: Docker (recomendado) e um ambiente virtual Python local.
Para um guia completo com Docker run, Compose, Headroom, Tunnel e Tailscale, veja [Implantação com Docker](Docker-Deployment-pt-BR.md).

---

## Início rápido

- Para implantar com Docker, instale o [Docker com Compose](https://docs.docker.com/compose/install/). As imagens oficiais suportam `linux/amd64` e `linux/arm64`.
- Para conectar a um gateway existente, tenha o [OmniRoute](https://github.com/cheaper-inference/OmniRoute) em execução e acessível ao sincronizador.
- Para desenvolvimento local, instale o [Python 3.10 ou posterior](https://www.python.org/downloads/) e use um ambiente virtual. Instale o [Git](https://git-scm.com/downloads) para clonar o repositório.
- Para as ferramentas de agente opcionais, instale o [Node.js 24 LTS ou posterior](https://nodejs.org/en/download) e siga o [início rápido das ferramentas de agente](https://github.com/pathbit/OmniRTKSync/blob/main/docs/agent-tools.pt-BR.md).

1. Clone o repositório com `git clone https://github.com/pathbit/OmniRTKSync.git`.
2. Na raiz do repositório, copie [`.env.example`](https://github.com/pathbit/OmniRTKSync/blob/main/.env.example) para `.env` e preencha `INITIAL_PASSWORD` e `JWT_SECRET`. Defina `DASHBOARD_PASSWORD` para fixar a senha do painel no `.env`. Se deixar vazio, siga as [instruções do primeiro acesso](Authentication-pt-BR.md).
3. Confira a rede compartilhada com `docker network inspect rtk-inference-net`. Se ela não existir, crie uma vez com `docker network create rtk-inference-net`.
4. Valide a configuração e suba os serviços com o [arquivo do Compose versionado](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

O primeiro comando deve terminar sem erro. Depois de subir, abra o painel em `http://127.0.0.1:9092`. O endpoint `/healthz` deve responder HTTP 200 assim que o OmniRoute estiver pronto e acessível ao sincronizador.

## Docker Compose

O [`docker-compose.example.yml`](https://github.com/pathbit/OmniRTKSync/blob/main/docker-compose.example.yml)
é a stack para copiar; o [Início rápido](#início-rápido) a sobe, e o painel responde em
**http://localhost:9092**. Para acrescentar o sincronizador a um gateway que você já roda, copie o
serviço `omnirtk-sync` e dê a ele o volume de dados e o endereço do seu gateway;
[Por que esses detalhes importam](#por-que-esses-detalhes-importam) diz o que precisa coincidir.

A imagem oficial é publicada no GHCR pelo GitHub Actions:

```bash
docker pull ghcr.io/pathbit/omnirtksync:latest
```

### Por que esses detalhes importam

- **O `omniroute_data` é compartilhado.** O sincronizador lê e escreve o mesmo arquivo SQLite que o
  gateway usa; sem o volume compartilhado ele não tem o que consertar.
- **O `${HOME}` é montado somente para leitura.** As credenciais do Antigravity e do Gemini CLI
  ficam na pasta do usuário no host (`~/.gemini/`, `~/.config/antigravity/`). Somente leitura basta
  — o sincronizador nunca escreve ali.
- **A porta fica presa em `127.0.0.1`.** O painel lê metadados de credenciais; ele não pode ser
  acessível pela internet.
- **Um volume nomeado para os logs.** Sem ele, os logs morrem junto com o contêiner. Veja [Logs](Logging-pt-BR.md).
- **Imagem do gateway, chave de cifra e `user:`.** O nome da imagem oficial, de onde a chave é
  lida e o que um fork ou uma reescrita do gateway precisam estão em [Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## Ambiente virtual local

Instale o [Python 3.10 ou posterior](https://www.python.org/downloads/) e o [Git](https://git-scm.com/downloads) para obter o código.
O CI testa automaticamente as duas versões menores estáveis mais recentes do Python ainda com suporte.
A imagem Docker publicada usa a mais antiga das duas. Ao criar a imagem localmente, o padrão é Python 3.14.

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### Comandos

```bash
# Status das conexões e dos combos; o banco do gateway não é escrito
OmniRTKSync --status --db-path ~/.omniroute/storage.sqlite

# Uma passada de sincronização agora
OmniRTKSync --once --db-path ~/.omniroute/storage.sqlite

# Daemon contínuo com o painel
OmniRTKSync --daemon --db-path ~/.omniroute/storage.sqlite

# Daemon sem o servidor web
OmniRTKSync --daemon --no-web
```

`--db-path` é opcional: sem ele, o sincronizador procura nos locais usuais. No Linux e no macOS,
um OmniRoute nativo guarda o banco em `~/.omniroute/storage.sqlite`, salvo configuração em
contrário (`DATA_DIR`); `~/.omniroute/data/storage.sqlite` também é procurado, e antes. A lista
completa está em [Configuração](Configuration-pt-BR.md).

`--status` e `--once` saem com `1`, com o motivo, quando o caminho não contém um banco que este
sincronizador possa usar (ausente, de outro projeto, ilegível, somente leitura). Só o daemon espera
o gateway criá-lo. Os motivos estão em [Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## Rodar os testes

```bash
source .venv/bin/activate
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```

Ou sem instalar nada localmente — o Makefile cria o virtualenv para você:

```bash
make venv && make test
```

---

## Atualização

```bash
docker compose --env-file .env -f docker-compose.example.yml pull omnirtk-sync
docker compose --env-file .env -f docker-compose.example.yml up -d --remove-orphans
```

O `pull` vem primeiro: sem ele, o Compose continua rodando o `:latest` em cache. Com o túnel,
acrescente `--profile tunnel` ao segundo comando. Vindo da 1.1.0, leia também
[Atualizando para a 1.2.0](Docker-Deployment-pt-BR.md#atualizando-para-a-120).

O estado que sobrevive às atualizações fica no volume de dados: `ui_prefs.sqlite` (idioma da
interface e credenciais definidas na tela) e `.dashboard_recovery` (credencial de recuperação de
emergência). Nenhum dos dois é guardado no banco do próprio gateway.
