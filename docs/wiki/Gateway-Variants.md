# Gateway variants

*(Versão em português ao final.)*

OmniRTKSync opens the gateway's `storage.sqlite` read-write: it writes only `provider_connections`
and reads `combos`, `api_keys`, `key_value` and, when they exist, the proxy tables. It decrypts and
encrypts credentials with the gateway's `enc:v1` scheme, and calls the gateway over HTTP only to
see whether it answers. So a variant works when it keeps the same file, the same tables with the
same column types, the same cipher and key, and a container user that can write the file.

## Compatibility

"As documented" means `docker-compose.example.yml` with only the gateway `image` changed.

| Gateway | Kind | Tested | Result | What to configure |
| :--- | :--- | :--- | :--- | :--- |
| OmniRoute (`cheaper-inference/OmniRoute`) | The original, TypeScript | `cheaperinference/omniroute:3.8.56` | Works as documented | Nothing. See "OmniRoute" below for the image name and the encryption key |
| heterion-router (`Egorich-print/heterion-router`) | Rust rewrite; same `storage.sqlite`, same `enc:v1` cipher | Release v0.1.0 binary, `linux/amd64` (no published image) | Works with configuration, within the gateway's limits | See "heterion-router" below |
| gomniroute (`kiliczsh/gomniroute`) | Go rewrite of the routing core, a CLI | Release v1.1.1 | Not supported | Nothing. Same file and table names, other column types and another cipher: refused, nothing is written |
| omniroute-rust (`liudasheng/omniroute-rust`) | Rust rewrite; state in JSON files, no SQLite | Built from source, commit `0cfd68e` (crate 1.2.4; no release binary, no image) | Not supported | Nothing. There is no `storage.sqlite` to open |

## What to set

### OmniRoute

```yaml
  omnirtk-router:
    image: cheaperinference/omniroute:3.8.56
```

**Image.** `cheaperinference/omniroute` (Docker Hub) and `ghcr.io/cheaper-inference/omniroute` are
the official names. The example composes pin `3.8.56`: the gateway's schema changes between
releases, and only that one was tested. The older name `diegosouzapw/omniroute` still receives
every release with the same digest; its mirror `ghcr.io/diegosouzapw/omniroute` is announced to
stop on 2027-06-30.

**Encryption key.** Leave `STORAGE_ENCRYPTION_KEY` empty, as the example does. The gateway ignores
an empty value, generates its own key and writes it to `server.env` in its data folder. The
synchronizer looks for the key in this order:

1. the `STORAGE_ENCRYPTION_KEY` environment variable, when it is not empty;
2. the `STORAGE_ENCRYPTION_KEY=` line of `server.env` in the folder of `DB_PATH`;
3. the same line of `.env` in that folder.

The cycle logs once where the key came from, never its value:
`Chave de cifra do armazenamento (enc:v1): origem = server.env (/app/data/server.env)`.

**Existing volume.** Never define a new key: with a different key the gateway stops decrypting its
own credentials. To set the variable anyway, use the key the gateway generated, for both services:

```bash
docker exec omnirtk-router grep '^STORAGE_ENCRYPTION_KEY=' /app/data/server.env
```

`REQUIRE_LOGIN` has no effect on this gateway, at `true` or at `false`: what decides is the
gateway's own `requireLogin` setting, on by default, and while it is on the management API asks
for a login. The synchronizer does not use that API. See [Remote Access](Remote-Access.md).

### heterion-router

The project publishes no image. Build one from the release binary
`heterion-router-gateway-x86_64-unknown-linux-gnu.tar.gz`, with the process as uid `1000` and
`/app/data` owned by it. On an arm64 host it runs under emulation.

Lines that differ from `docker-compose.example.yml`:

```yaml
services:
  omnirtk-router:
    image: <your image with the release binary>
    platform: linux/amd64
    environment:
      - HETERION_ROUTER_HOST=0.0.0.0   # not on the first boot, see below
    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/20129 && printf 'GET /healthz HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3 | grep -q ' 200'"]

  omnirtk-sync:
    environment:
      - OMNIROUTE_URL=http://omnirtk-router:20129/healthz
```

- **Address and port.** The gateway listens on `127.0.0.1` unless `HETERION_ROUTER_HOST` says otherwise; `HOSTNAME` and `PORT` are ignored. The port is `20129` (`HETERION_ROUTER_PORT` changes it): change the container side of `ports:` too.
- **First boot.** With `HETERION_ROUTER_HOST=0.0.0.0` and no API key in its database the gateway exits with `non-loopback gateway requires at least one usable API key`. Start it once without that line, create a key with `POST /api/keys` from the gateway container's own network namespace (`docker run --rm --network container:omnirtk-router ...`), then add the line.
- **Healthcheck.** The image has no `node`: the example's healthcheck exits 127 and `depends_on: service_healthy` holds the synchronizer for ever. Use one the image can run, like the line above.
- **`OMNIROUTE_URL`.** Tested with `/healthz`. On this gateway `/` answers 404, and `/api` and `/v1` ask for a key.
- **Kept from the example, and required.** `DATA_DIR=/app/data` and the volume at `/app/data` on the gateway; `user: "1000:1000"`, the same volume and `DB_PATH=/app/data/storage.sqlite` on the synchronizer. The gateway sets its folder to `0700` and its files to `0600`, so the synchronizer must run with the uid of the gateway process.
- **Encryption key.** This gateway writes the key it generates to `/app/data/.env`, not `server.env`. The synchronizer reads it there (`origem = .env (/app/data/.env)`), so the variable may stay empty. If you set it, use the value of that file in both services. The failure message about the key names both files (`server.env ou .env (na pasta do banco)`); here the file is `.env`.
- **No effect on this gateway.** `INITIAL_PASSWORD`, `JWT_SECRET`, `REQUIRE_API_KEY`, `REQUIRE_LOGIN`, `NODE_ENV` and `NEXT_PUBLIC_BASE_URL`.

Limits of this gateway that no setting changes:

- It loads credentials only when it starts. A token the synchronizer wrote is used after `docker restart omnirtk-router`; until then the gateway keeps the one it loaded.
- It does not re-read the database before its own renewal: it overwrites what the synchronizer wrote, and a refresh token used in between is refused by the provider as reused.
- It never writes `test_status` and does not route by it: what the synchronizer writes there is informative only. It does not read `token_expires_at`.
- It does not store the list the **Registered models** card reads (`key_value`, namespace `syncedAvailableModels`), although its `GET /v1/models` lists models. The card stays empty and says the gateway's database holds no synced model.
- It has no proxy tables: the panel shows no proxy, which is correct.

## Gateways that are not supported, or cannot be used

Before reading or writing, the synchronizer checks the file at `DB_PATH`. When it is not this
gateway's database it refuses and gives the reason, in Portuguese:

| Case | Reason |
| :--- | :--- |
| gomniroute, or any database whose `provider_connections.id` is not text | `<DB_PATH> não tem o schema do OmniRoute: a coluna provider_connections.id é INTEGER e deveria ser TEXT. Projetos como o gomniroute usam o mesmo nome de arquivo com outro schema e não são suportados.` |
| A table or a required column is missing (`id`, `provider`, `access_token`, `refresh_token`, `expires_at`, `test_status`, `updated_at`). A database that holds only the `providerConnections` table, the 9Router layout, is this case | The same sentence with `falta a tabela provider_connections` or `falta a coluna provider_connections.<coluna>` |
| omniroute-rust: JSON state files in the folder of `DB_PATH`, and no SQLite file | `Este gateway guarda o estado em arquivos JSON (dashboard-auth.json em <pasta>) e não tem storage.sqlite: o OmniRTKSync não funciona com ele.` |
| The file is not SQLite | `<DB_PATH> não é um banco SQLite (...)` |
| The container user cannot read the file, or cannot enter its folder (heterion-router sets it to `0700`) | `Sem permissão para ler <DB_PATH>: este processo roda com uid <uid> e o arquivo pertence ao uid <dono>.` or `Sem permissão para acessar <DB_PATH>: este processo roda com uid <uid> e a pasta <pasta> pertence ao uid <dono> (...)` |
| No file, and no JSON state beside it | `Banco SQLite do gateway não encontrado em: <DB_PATH>.` |

| Mode | What it does with the reason |
| :--- | :--- |
| `--status` | Prints `[ERRO] <reason>` and exits `1` |
| `--once` | Prints `[ERROR] Could not read or update the SQLite database: <reason>` and exits `1` |
| Daemon | Logs `[FALHA] <reason> Ciclo ignorado: nada foi gravado.` once and keeps running without reading or writing. Only in the last case of the table above it waits instead, logging `Aguardando o gateway criar o banco em: <DB_PATH>`: the gateway may still be starting |
| `/healthz` | Answers `503 DATABASE_NOT_READY`, also when the file is readable but not writable by the container user. All bodies are in [Troubleshooting](Troubleshooting.md) |

Measured, with `DATA_DIR` and `LOG_DIR` outside the gateway's folder: the gomniroute database was
byte-for-byte the same after `--status`, two `--once` runs and 20 s of daemon; with omniroute-rust
nothing was created in or removed from the gateway's folder. Before the check the synchronizer
still creates its own files: `.dashboard_recovery` in `DATA_DIR`, which defaults to the folder of
`DB_PATH`, and the log in `LOG_DIR`.

## Check a deployment

```bash
# Exit 0: connections and combos listed; exit 1: the reason is printed
docker exec omnirtk-sync omnirtksync --status; echo "exit=$?"

# 200 OK, or 503 DATABASE_NOT_READY / GATEWAY_SERVICE_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9092/healthz

# Where the encryption key came from
docker logs omnirtk-sync 2>&1 | grep -F 'origem =' | tail -1

# The reason behind a refusal or a write that did not happen
docker logs omnirtk-sync 2>&1 | grep -F '[FALHA]' | tail -3
```

## How this was tested

Live on 2026-12-25, in Docker, with fake data and no route out, using OmniRTKSync 1.0.4 plus the
changes this page describes, against the versions in the table; renewals ran against a fake token
endpoint. Not measured: any real provider; OmniRoute versions other than 3.8.56, and OmniRoute on
amd64; heterion-router natively on arm64 (the release has no Linux arm64 binary); host credential
discovery through the example's home mount; long runs under load; the gateways' own web panels.

---

# Em português

O OmniRTKSync abre o `storage.sqlite` do gateway para leitura e escrita: grava só em
`provider_connections` e lê `combos`, `api_keys`, `key_value` e, quando existem, as tabelas de
proxy. Decifra e cifra credenciais com o esquema `enc:v1` do gateway, e chama o gateway por HTTP só
para saber se ele responde. Por isso uma variante funciona quando mantém o mesmo arquivo, as mesmas
tabelas com os mesmos tipos de coluna, a mesma cifra e a mesma chave, e um usuário de contêiner que
consegue gravar o arquivo.

## Compatibilidade

"Como documentado" quer dizer o `docker-compose.example.yml` trocando só a `image` do gateway.

| Gateway | Tipo | Testado | Resultado | O que configurar |
| :--- | :--- | :--- | :--- | :--- |
| OmniRoute (`cheaper-inference/OmniRoute`) | O original, em TypeScript | `cheaperinference/omniroute:3.8.56` | Funciona como documentado | Nada. Veja "OmniRoute" abaixo para o nome da imagem e a chave de cifra |
| heterion-router (`Egorich-print/heterion-router`) | Reescrita em Rust; mesmo `storage.sqlite`, mesma cifra `enc:v1` | Binário do release v0.1.0, `linux/amd64` (sem imagem publicada) | Funciona com configuração, dentro dos limites do gateway | Veja "heterion-router" abaixo |
| gomniroute (`kiliczsh/gomniroute`) | Reescrita em Go do núcleo de roteamento, uma CLI | Release v1.1.1 | Não suportado | Nada. Mesmo nome de arquivo e de tabelas, outros tipos de coluna e outra cifra: é recusado, nada é gravado |
| omniroute-rust (`liudasheng/omniroute-rust`) | Reescrita em Rust; estado em arquivos JSON, sem SQLite | Compilado do fonte, commit `0cfd68e` (crate 1.2.4; sem binário de release, sem imagem) | Não suportado | Nada. Não há `storage.sqlite` para abrir |

## O que definir

### OmniRoute

```yaml
  omnirtk-router:
    image: cheaperinference/omniroute:3.8.56
```

**Imagem.** `cheaperinference/omniroute` (Docker Hub) e `ghcr.io/cheaper-inference/omniroute` são
os nomes oficiais. Os composes de exemplo fixam a `3.8.56`: o schema do gateway muda entre
releases, e só essa foi testada. O nome antigo `diegosouzapw/omniroute` ainda recebe toda release
com o mesmo digest; o espelho `ghcr.io/diegosouzapw/omniroute` tem fim anunciado para 30/06/2027.

**Chave de cifra.** Deixe `STORAGE_ENCRYPTION_KEY` vazia, como no exemplo. O gateway ignora o valor
vazio, gera a própria chave e a grava em `server.env`, na pasta de dados dele. O sincronizador
procura a chave nesta ordem:

1. a variável de ambiente `STORAGE_ENCRYPTION_KEY`, quando não está vazia;
2. a linha `STORAGE_ENCRYPTION_KEY=` do `server.env` na pasta do `DB_PATH`;
3. a mesma linha do `.env` nessa pasta.

O ciclo registra uma vez de onde a chave veio, nunca o valor:
`Chave de cifra do armazenamento (enc:v1): origem = server.env (/app/data/server.env)`.

**Volume que já existe.** Nunca defina uma chave nova: com outra chave o gateway deixa de decifrar
as próprias credenciais. Para definir a variável mesmo assim, use a chave que o gateway gerou, nos
dois serviços:

```bash
docker exec omnirtk-router grep '^STORAGE_ENCRYPTION_KEY=' /app/data/server.env
```

`REQUIRE_LOGIN` não tem efeito neste gateway, em `true` ou em `false`: quem decide é a
configuração `requireLogin` do próprio gateway, ligada por padrão, e enquanto ela está ligada a
API de gestão pede login. O sincronizador não usa essa API. Veja
[Acesso remoto](Remote-Access.md).

### heterion-router

O projeto não publica imagem. Monte uma com o binário do release
`heterion-router-gateway-x86_64-unknown-linux-gnu.tar.gz`, com o processo como uid `1000` e
`/app/data` pertencendo a ele. Em host arm64 ele roda emulado.

Linhas que mudam em relação ao `docker-compose.example.yml`:

```yaml
services:
  omnirtk-router:
    image: <sua imagem com o binário do release>
    platform: linux/amd64
    environment:
      - HETERION_ROUTER_HOST=0.0.0.0   # não na primeira subida, veja abaixo
    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/20129 && printf 'GET /healthz HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3 | grep -q ' 200'"]

  omnirtk-sync:
    environment:
      - OMNIROUTE_URL=http://omnirtk-router:20129/healthz
```

- **Endereço e porta.** O gateway ouve em `127.0.0.1`, a menos que `HETERION_ROUTER_HOST` diga outra coisa; `HOSTNAME` e `PORT` são ignoradas. A porta é `20129` (`HETERION_ROUTER_PORT` muda): troque também o lado do contêiner em `ports:`.
- **Primeira subida.** Com `HETERION_ROUTER_HOST=0.0.0.0` e nenhuma chave de API no banco, o gateway sai com `non-loopback gateway requires at least one usable API key`. Suba uma vez sem essa linha, crie uma chave com `POST /api/keys` a partir do namespace de rede do próprio contêiner do gateway (`docker run --rm --network container:omnirtk-router ...`) e só então acrescente a linha.
- **Healthcheck.** A imagem não tem `node`: o healthcheck do exemplo sai com 127 e o `depends_on: service_healthy` segura o sincronizador para sempre. Use um que a imagem consiga rodar, como a linha acima.
- **`OMNIROUTE_URL`.** Testado com `/healthz`. Neste gateway `/` responde 404, e `/api` e `/v1` pedem chave.
- **Mantido do exemplo, e obrigatório.** `DATA_DIR=/app/data` e o volume em `/app/data` no gateway; `user: "1000:1000"`, o mesmo volume e `DB_PATH=/app/data/storage.sqlite` no sincronizador. O gateway põe a pasta dele em `0700` e os arquivos em `0600`, então o sincronizador tem de rodar com o uid do processo do gateway.
- **Chave de cifra.** Este gateway grava a chave que gera em `/app/data/.env`, não em `server.env`. O sincronizador a lê de lá (`origem = .env (/app/data/.env)`), então a variável pode ficar vazia. Se for defini-la, use o valor desse arquivo nos dois serviços. A mensagem de falha sobre a chave cita os dois arquivos (`server.env ou .env (na pasta do banco)`); aqui o arquivo é o `.env`.
- **Sem efeito neste gateway.** `INITIAL_PASSWORD`, `JWT_SECRET`, `REQUIRE_API_KEY`, `REQUIRE_LOGIN`, `NODE_ENV` e `NEXT_PUBLIC_BASE_URL`.

Limites deste gateway que nenhuma configuração muda:

- Ele carrega as credenciais só na partida. Um token que o sincronizador gravou passa a valer depois de `docker restart omnirtk-router`; até lá o gateway usa o que carregou.
- Ele não relê o banco antes da própria renovação: sobrescreve o que o sincronizador gravou, e um refresh token usado nesse intervalo é recusado pelo provedor como reutilizado.
- Ele nunca grava `test_status` e não roteia por ele: o que o sincronizador grava ali é só informativo. Ele não lê `token_expires_at`.
- Ele não guarda a lista que o cartão **Modelos cadastrados** lê (`key_value`, namespace `syncedAvailableModels`), embora o `GET /v1/models` dele liste modelos. O cartão fica vazio e diz que o banco do gateway não guarda nenhum modelo sincronizado.
- Ele não tem tabelas de proxy: o painel não mostra proxy, o que está correto.

## Gateways não suportados, ou que não podem ser usados

Antes de ler ou gravar, o sincronizador confere o arquivo em `DB_PATH`. Quando não é o banco deste
gateway, ele recusa e diz o motivo:

| Caso | Motivo |
| :--- | :--- |
| gomniroute, ou qualquer banco em que `provider_connections.id` não é texto | `<DB_PATH> não tem o schema do OmniRoute: a coluna provider_connections.id é INTEGER e deveria ser TEXT. Projetos como o gomniroute usam o mesmo nome de arquivo com outro schema e não são suportados.` |
| Falta a tabela ou uma coluna obrigatória (`id`, `provider`, `access_token`, `refresh_token`, `expires_at`, `test_status`, `updated_at`). Um banco só com a tabela `providerConnections`, o desenho do 9Router, cai aqui | A mesma frase com `falta a tabela provider_connections` ou `falta a coluna provider_connections.<coluna>` |
| omniroute-rust: arquivos JSON de estado na pasta do `DB_PATH`, e nenhum arquivo SQLite | `Este gateway guarda o estado em arquivos JSON (dashboard-auth.json em <pasta>) e não tem storage.sqlite: o OmniRTKSync não funciona com ele.` |
| O arquivo não é SQLite | `<DB_PATH> não é um banco SQLite (...)` |
| O usuário do contêiner não consegue ler o arquivo, ou não consegue entrar na pasta dele (o heterion-router a põe em `0700`) | `Sem permissão para ler <DB_PATH>: este processo roda com uid <uid> e o arquivo pertence ao uid <dono>.` ou `Sem permissão para acessar <DB_PATH>: este processo roda com uid <uid> e a pasta <pasta> pertence ao uid <dono> (...)` |
| Não há arquivo, nem estado em JSON ao lado | `Banco SQLite do gateway não encontrado em: <DB_PATH>.` |

| Modo | O que faz com o motivo |
| :--- | :--- |
| `--status` | Imprime `[ERRO] <motivo>` e sai com `1` |
| `--once` | Imprime `[ERROR] Could not read or update the SQLite database: <motivo>` e sai com `1` |
| Daemon | Registra `[FALHA] <motivo> Ciclo ignorado: nada foi gravado.` uma vez e segue rodando sem ler nem gravar. Só no último caso da tabela acima ele espera, registrando `Aguardando o gateway criar o banco em: <DB_PATH>`: o gateway pode ainda estar subindo |
| `/healthz` | Responde `503 DATABASE_NOT_READY`, também quando o arquivo é legível mas não gravável pelo usuário do contêiner. Todos os corpos estão em [Troubleshooting](Troubleshooting.md) |

Medido, com `DATA_DIR` e `LOG_DIR` fora da pasta do gateway: o banco do gomniroute ficou byte a
byte igual depois de `--status`, dois `--once` e 20 s de daemon; com o omniroute-rust nada foi
criado nem removido na pasta do gateway. Antes da conferência o sincronizador ainda cria os
próprios arquivos: o `.dashboard_recovery` em `DATA_DIR`, que por padrão é a pasta do `DB_PATH`, e
o log em `LOG_DIR`.

## Conferir uma implantação

```bash
# Saída 0: conexões e combos listados; saída 1: o motivo vem impresso
docker exec omnirtk-sync omnirtksync --status; echo "exit=$?"

# 200 OK, ou 503 DATABASE_NOT_READY / GATEWAY_SERVICE_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9092/healthz

# De onde veio a chave de cifra
docker logs omnirtk-sync 2>&1 | grep -F 'origem =' | tail -1

# O motivo de uma recusa ou de uma escrita que não aconteceu
docker logs omnirtk-sync 2>&1 | grep -F '[FALHA]' | tail -3
```

## Como isto foi testado

Ao vivo em 25/12/2026, em Docker, com dados falsos e sem rota de saída, usando o OmniRTKSync 1.0.4
mais as mudanças que esta página descreve, contra as versões da tabela; as renovações rodaram
contra um endpoint de token falso. Não medido: nenhum provedor real; versões do OmniRoute
diferentes da 3.8.56, e o OmniRoute em amd64; o heterion-router nativo em arm64 (o release não tem
binário Linux arm64); a descoberta de credenciais do host pela montagem do home do exemplo;
execuções longas sob carga; os painéis web dos próprios gateways.
