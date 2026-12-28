# Variantes de gateway

[English](Gateway-Variants.md) | Português (Brasil) | [Español](Gateway-Variants-es.md)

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
os nomes oficiais. Os composes de exemplo fixam a `3.8.56`: o esquema do gateway muda entre
releases, e só essa foi testada. O nome antigo `diegosouzapw/omniroute` ainda recebe toda release
com o mesmo digest; o espelho `ghcr.io/diegosouzapw/omniroute` tem fim anunciado para 30/06/2027.

**Chave de cifra.** Deixe `STORAGE_ENCRYPTION_KEY` vazia, como no exemplo. O gateway ignora o valor
vazio, gera a própria chave e a grava em `server.env`, na pasta de dados dele. O sincronizador
procura a chave nesta ordem:

1. a variável de ambiente `STORAGE_ENCRYPTION_KEY`, quando não está vazia;
2. a linha `STORAGE_ENCRYPTION_KEY=` do `server.env` na pasta do `DB_PATH`;
3. a mesma linha do `.env` nessa pasta.

O ciclo registra uma vez de onde a chave veio, nunca o valor:
`Storage encryption key (enc:v1): source = server.env (/app/data/server.env)`.

**Volume que já existe.** Nunca defina uma chave nova: com outra chave o gateway deixa de decifrar
as próprias credenciais. Para definir a variável mesmo assim, use a chave que o gateway gerou, nos
dois serviços:

```bash
docker exec omnirtk-router grep '^STORAGE_ENCRYPTION_KEY=' /app/data/server.env
```

`REQUIRE_LOGIN` não tem efeito neste gateway, em `true` ou em `false`: quem decide é a
configuração `requireLogin` do próprio gateway, ligada por padrão, e enquanto ela está ligada a
API de gestão pede login. O sincronizador não usa essa API. Veja
[Acesso remoto](Remote-Access-pt-BR.md).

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
- **Chave de cifra.** Este gateway grava a chave que gera em `/app/data/.env`, não em `server.env`. O sincronizador a lê de lá (`source = .env (/app/data/.env)`), então a variável pode ficar vazia. Se for defini-la, use o valor desse arquivo nos dois serviços. A mensagem de falha sobre a chave cita os dois arquivos (`server.env or .env (in the database folder)`); aqui o arquivo é o `.env`.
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
| gomniroute, ou qualquer banco em que `provider_connections.id` não é texto | `<DB_PATH> does not have the OmniRoute schema: the provider_connections.id column is INTEGER and should be TEXT. Projects like gomniroute use the same file name with another schema and are not supported.` |
| Falta a tabela ou uma coluna obrigatória (`id`, `provider`, `access_token`, `refresh_token`, `expires_at`, `test_status`, `updated_at`). Um banco só com a tabela `providerConnections`, o desenho do 9Router, cai aqui | A mesma frase com `the provider_connections table is missing` ou `the provider_connections.<column> column is missing` |
| omniroute-rust: arquivos JSON de estado na pasta do `DB_PATH`, e nenhum arquivo SQLite | `This gateway keeps its state in JSON files (dashboard-auth.json in <folder>) and has no storage.sqlite: OmniRTKSync does not work with it.` |
| O arquivo não é SQLite | `<DB_PATH> is not a SQLite database (...)` |
| O usuário do contêiner não consegue ler o arquivo, ou não consegue entrar na pasta dele (o heterion-router a põe em `0700`) | `No permission to read <DB_PATH>: this process runs with uid <uid> and the file belongs to uid <owner>.` ou `No permission to access <DB_PATH>: this process runs with uid <uid> and the folder <folder> belongs to uid <owner> (...)` |
| Não há arquivo, nem estado em JSON ao lado | `Gateway SQLite database not found at: <DB_PATH>.` |

| Modo | O que faz com o motivo |
| :--- | :--- |
| `--status` | Imprime `[ERROR] <motivo>` e sai com `1` |
| `--once` | Imprime `[ERROR] Could not read or update the SQLite database: <motivo>` e sai com `1` |
| Daemon | Registra `[FAILURE] <motivo> Cycle skipped: nothing was written.` uma vez e segue rodando sem ler nem gravar. Só no último caso da tabela acima ele espera, registrando `Waiting for the gateway to create the database at: <DB_PATH>`: o gateway pode ainda estar subindo |
| `/healthz` | Responde `503 DATABASE_NOT_READY`, também quando o arquivo é legível mas não gravável pelo usuário do contêiner. Todos os corpos estão em [Solução de problemas](Troubleshooting-pt-BR.md) |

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
docker logs omnirtk-sync 2>&1 | grep -F 'source =' | tail -1

# O motivo de uma recusa ou de uma escrita que não aconteceu
docker logs omnirtk-sync 2>&1 | grep -F '[ERROR]' | tail -3
```

## Como isto foi testado

Ao vivo em 25/12/2026, em Docker, com dados falsos e sem rota de saída, usando o OmniRTKSync 1.0.4
mais as mudanças que esta página descreve, contra as versões da tabela; as renovações rodaram
contra um endpoint de token falso. Não medido: nenhum provedor real; versões do OmniRoute
diferentes da 3.8.56, e o OmniRoute em amd64; o heterion-router nativo em arm64 (o release não tem
binário Linux arm64); a descoberta de credenciais do host pela montagem da pasta do usuário do
exemplo; execuções longas sob carga; os painéis web dos próprios gateways.
