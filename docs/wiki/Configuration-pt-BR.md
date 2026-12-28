# Configuração

[English](Configuration.md) | Português (Brasil) | [Español](Configuration-es.md)

Tudo é definido por variável de ambiente; o painel nunca é necessário para configurar o serviço.

Os valores são lidos primeiro do ambiente do processo e depois de um arquivo `.env` no diretório de
trabalho (o `load_dotenv` nunca sobrescreve uma variável já definida).

---

## Banco de dados e descoberta no host

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `DB_PATH` | autodetectado | Caminho do arquivo SQLite do OmniRoute. Sem definir, vence o primeiro candidato que existir: `/app/data/storage.sqlite`, `/app/data/data.sqlite`, depois `.omniroute/data/storage.sqlite`, `.omniroute/storage.sqlite` e `.omniroute/data.sqlite` dentro do `HOST_HOME`. |
| `HOST_HOME` | autodetectado | Pasta do usuário do host montada no contêiner. Um valor que você define é usado como está: quando essa pasta não existe, ou o usuário do contêiner não consegue chegar a ela porque não pode atravessar uma pasta acima, nenhuma credencial do host é descoberta e o log diz isso uma vez. Uma pasta que ele alcança mas não consegue abrir não dá nenhuma credencial e nenhuma linha de log, e o mesmo vale para um arquivo de credencial que o usuário do contêiner não pode ler (esse tipo de arquivo costuma ter modo `0600` e pertencer ao seu usuário no host): num host cujo usuário não é o uid da linha `user:`, nada é descoberto até esse uid receber acesso de leitura aos arquivos e às pastas acima deles. Sem definir, usa `/root/host` ou `/host` quando existe, senão a pasta do próprio processo. O exemplo a monta em `/host`: um usuário de contêiner diferente de root não consegue entrar em `/root`, então uma pasta montada dentro dele nunca é lida. |
| `DATA_DIR` | — | Diretório base dos arquivos de estado do próprio painel (`ui_prefs.sqlite`, com as credenciais e preferências do painel, e `.dashboard_recovery`). O padrão é o diretório que contém o `DB_PATH`. |
| `ANTIGRAVITY_TOKEN_PATH` | — | Caminho extra para um arquivo de credencial do Antigravity/Gemini, procurado antes da lista embutida. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | — | Cliente OAuth usado para renovar contas Google, quando nem a conexão nem o login do host trazem um. |
| `ANTIGRAVITY_CLIENT_ID`/`_SECRET`, `GEMINI_CLI_CLIENT_ID`/`_SECRET` | — | Um par por ferramenta, que vence `GOOGLE_CLIENT_*`. |

---

## Conectividade com o gateway

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `OMNIROUTE_URL` | `http://127.0.0.1:20128` | URL base do gateway OmniRoute, usada pelo `/healthz` e pelo botão **Testar conexão**. |

---

## Sincronização e agendamento

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `SYNC_INTERVAL` | `300` | Segundos entre passadas de sincronização. |
| `REFRESH_MARGIN` | `900` | Segundos de validade restante abaixo dos quais um token é renovado. |
| `CRON_INTERVAL` | herda `SYNC_INTERVAL` | Sobrescreve `SYNC_INTERVAL` quando definido. Há um único laço, e este é o intervalo dele. |
| `CRON_ENABLED` | `1` | `0` desliga por completo o agendador automático. A sincronização passa a acontecer só por acionamento manual (`--once`, o botão **Sincronizar agora** ou `POST /api/sync`). |
| `CREDENTIAL_CHECK_ENABLED` | `1` | Pergunta a cada provedor se a credencial guardada ainda é aceita. `0` desliga a verificação ao vivo e o painel passa a informar `Não verificada`. A credencial vai só para o endereço para o qual foi guardada: quando esse endereço redireciona, mesmo para ele próprio (`http` para `https`, uma barra no fim), a chave não acompanha e a verificação informa `unreachable` com `Redirected: the credential is not sent to another address`. Grave o endereço final na conexão. |
| `CREDENTIAL_CHECK_TIMEOUT` | `8` | Segundos permitidos para cada sondagem de credencial. |
| `STORAGE_ENCRYPTION_KEY` | *(vazio)* | A chave com que o gateway cifra as credenciais (`enc:v1`, AES-256-GCM). Pode ficar vazia: nesse caso a chave é lida de `server.env`, depois de `.env`, na pasta do `DB_PATH`, onde o gateway grava a que gera. Nunca invente uma chave para um volume que já existe. Sem chave encontrada, uma credencial cifrada não é substituída e nada é enviado ao provedor. Veja [Variantes de gateway](Gateway-Variants-pt-BR.md). |

> **Um token só é renovado dentro da margem.** Com os padrões, um token com 24 minutos restantes
> *não* é renovado, porque 24 min > 15 min. Esse é o comportamento correto, não uma falha — o
> painel informa o motivo conexão por conexão. Veja [Solução de problemas](Troubleshooting-pt-BR.md).

---

## Painel web

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `ENABLE_WEB_DASHBOARD` | `1` | `0` roda o sincronizador em modo headless, sem nenhum servidor HTTP. |
| `WEB_HOST` | `0.0.0.0` | Interface de escuta **dentro** do contêiner. Mantenha a porta publicada presa em `127.0.0.1` no host. |
| `WEB_PORT` | `9090` | Porta interna. Igual nos três sincronizadores; o que muda é a porta publicada no host (`9092` aqui, `9091` no 9RTKSync, `9093` no LiteLlmRTKSync). |
| `ALLOWED_HOSTS` | *(vazio)* | Nomes extras pelos quais o painel atende, separados por vírgula (`*` aceita qualquer um). Endereços IP, nomes sem ponto e o endereço público da entrada federada são sempre aceitos; qualquer outro `Host` recebe `421`. |
| `TRUSTED_PROXIES` | *(vazio)* | Proxies reversos cujo `X-Forwarded-For` é considerado verdadeiro, como endereços ou redes (`172.18.0.0/16`), para que o teto de tentativas conte o visitante e não o proxy. |

---

## Autenticação

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `DASHBOARD_USER` | `admin` | Usuário do painel. |
| `DASHBOARD_PASSWORD` | *(vazio)* | Senha do painel. Se ficar vazia, o primeiro acesso usa a credencial de recuperação gerada na primeira inicialização. |
| `DASHBOARD_RECOVERY_HASH` | gerado | Credencial de emergência: entre como `admin` com este valor como senha. Sem definir, um valor aleatório é gerado na primeira inicialização e guardado com modo `0600`; o log nomeia o arquivo, nunca o valor. |

**Modo headless.** Definir `DASHBOARD_PASSWORD` faz do ambiente a fonte da verdade: as credenciais
salvas pela tela são ignoradas, e o painel se recusa a trocar a senha
(`POST /api/change-password` responde `409 Conflict`). Deixe vazia para devolver o controle ao
painel.

As regras completas estão em [Autenticação](Authentication-pt-BR.md).

---

## Logs

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `LOG_DIR` | `<DB_PATH dir>/logs` | Diretório dos arquivos de log. Sem definir, cai em `~/.omnirtksync/logs` quando a pasta do `DB_PATH` não pode ser escrita. O compose de exemplo define `/app/logs`, onde monta o volume de log. |
| `LOG_RETENTION_DAYS` | `30` | Dias antes de os arquivos rotacionados serem apagados. Mínimo `1`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` ou `ERROR`. |
| `LOG_TO_STDOUT` | `1` | `0` para de espelhar os eventos no stdout do contêiner. |

Detalhes em [Logs](Logging-pt-BR.md).

---

## Opções de linha de comando

As opções de linha de comando têm precedência sobre o ambiente em uma única execução:

```bash
OmniRTKSync --status  --db-path /path/to/storage.sqlite
OmniRTKSync --once    --db-path /path/to/storage.sqlite
OmniRTKSync --daemon  --db-path /path/to/storage.sqlite --interval 60 --margin 1200 --port 9090
OmniRTKSync --daemon  --no-web
```

---

## Exemplo totalmente headless

Sem painel, sem configuração interativa, agendador a cada minuto, logs guardados por 90 dias:

```yaml
environment:
  - DB_PATH=/app/data/storage.sqlite
  - OMNIROUTE_URL=http://omnirtk-router:20128
  - SYNC_INTERVAL=60
  - REFRESH_MARGIN=1200
  - ENABLE_WEB_DASHBOARD=0
  - LOG_DIR=/app/logs
  - LOG_RETENTION_DAYS=90
  - LOG_TO_STDOUT=0
# A imagem traz um HEALTHCHECK que consulta /healthz, que só o painel serve.
# Com o painel desligado, essa consulta nunca tem sucesso e o contêiner fica
# marcado como unhealthy para sempre -- o que também impede que qualquer
# `depends_on: service_healthy` seja satisfeito. Desligue a verificação junto
# com o painel:
healthcheck:
  disable: true
```
