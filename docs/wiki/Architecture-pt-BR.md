# Arquitetura

[English](Architecture.md) | Português (Brasil) | [Español](Architecture-es.md)

O OmniRTKSync é um sidecar. Ele compartilha o arquivo SQLite do OmniRoute por um volume do Docker e
conserta o estado que o gateway guarda sobre as próprias conexões.

```
          ┌───────────────────────────────┐
          │  pasta do host (ro)           │
          │  ~/.gemini, ~/.config/…       │
          └───────────────┬───────────────┘
                          │ descoberta
                          ▼
 ┌────────────┐   ┌───────────────┐    volume comum   ┌──────────────────────┐
 │  navegador │──►│  OmniRTKSync  │◄─────────────────►│ storage.sqlite       │
 │  :9092     │   │  :9090        │                   │ provider_connections │
 └────────────┘   └───────┬───────┘                   └──────▲───────────────┘
                          │ sondagem HTTP                    │
                          ▼                                  │
                  ┌───────────────┐                          │
                  │  OmniRoute    │──────────────────────────┘
                  │  :20128       │
                  └───────────────┘
```

---

## Módulos

| Módulo | Responsabilidade |
| :--- | :--- |
| `cli.py` | Leitura dos argumentos, inicialização do log e da credencial de recuperação, pontos de entrada e `OmniSyncEngine.sync_all()`: uma passada completa por todas as conexões. |
| `cron.py` | Agendador em segundo plano; guarda o histórico por ciclo com as ações que cada um produziu. |
| `identity.py` | O único arquivo que pode diferir dos projetos irmãos: nome, cores, ícone, portas, gateway. |
| `gateway.py` | Tudo o que este sincronizador sabe sobre o gateway: leituras e escritas no SQLite, descoberta de credenciais no host e um handler por família de credencial (Google, OAuth genérico, chave de API, local). Os combos são lidos, nunca gravados. |
| `models.py` | `ConnectionRecord` e as propriedades derivadas (`is_oauth`, `is_local`, `remaining_seconds`, `health_status`). |
| `normalizer.py` | `parse_expiry_to_ms()`: uma validade em qualquer forma guardada, em milissegundos. |
| `web.py` | Servidor HTTP, roteamento, ações. |
| `render.py` | Renderização do HTML no servidor. |
| `i18n.py`, `prefs.py` | Idioma da interface e a persistência dele em SQLite. |
| `auth.py`, `logs.py` | Regras de credencial e o log persistente em arquivo. |
| `legacy.py` | Rotas, campos de formulário, parâmetros de consulta e marcas de log antigos que ainda são aceitos. |

---

## Uma passada de sincronização

O `OmniSyncEngine.sync_all()`, em `cli.py`, primeiro confere se o arquivo em `DB_PATH` é o banco
deste gateway; se não for, o ciclo é pulado e nada é gravado
([Variantes de gateway](Gateway-Variants-pt-BR.md)). Depois, para cada conexão:

1. **Não mexe no que não pode ser mexido.** Uma conexão desativada no gateway
   (`is_active = 0`) não é renovada, sondada nem gravada. Uma linha malformada é informada e pulada;
   as outras seguem.
2. **Autocorrige o formato.** Um `expires_at` numérico é reescrito como ISO-8601, e um
   `rate_limited_until` vencido é removido. Um rate limit em curso é deixado como está.
3. **Escolhe um handler.** Vence o primeiro provedor cujo `can_handle()` casar:

   | Handler | Casa com |
   | :--- | :--- |
   | `GoogleProvider` | Antigravity, Gemini CLI |
   | `GenericOAuthProvider` | As outras famílias OAuth. Só renova no provedor para Claude, GitHub, Kiro, Codex e Kimi, e só quando o client ID OAuth daquele provedor está definido no ambiente |
   | `ApiKeyProvider` | Chaves de API estáticas |
   | `LocalProvider` | Ollama, vLLM, LM Studio, compatíveis com OpenAI, qualquer `baseUrl` local |

4. **Renova ou sonda.** Os handlers OAuth renovam quando a validade restante cai abaixo de
   `REFRESH_MARGIN`. O `LocalProvider` consulta o catálogo de modelos da instância. O
   `ApiKeyProvider` pergunta ao provedor se a chave ainda é aceita; uma chave diferente achada no
   host é informada e nunca gravada.
5. **Grava de volta.** Só quando algo mudou. Uma renovação só é gravada se os tokens guardados ainda
   forem os que o ciclo leu; ela grava os tokens, `expires_at` e `token_expires_at`.
   Define `test_status` como `active`, a menos que um rate limit ainda esteja em curso ou o gateway
   tenha estacionado a conta (`banned`, `expired`, `deactivated`, `credits_exhausted`): esse estado
   e os campos de erro dele ficam. Uma credencial guardada que a chave em uso não consegue decifrar
   nunca é substituída.

Toda ação é registrada duas vezes: no log em arquivo e na entrada do ciclo que o botão **Logs** do
painel mostra.

---

## Descoberta de credenciais no host

O `HostDiscoveryEngine` varre o ponto de montagem do host, somente leitura, em busca de arquivos de
credencial de provedores — tokens do Antigravity e do Gemini CLI em `~/.gemini/` e
`~/.config/antigravity/`, além de qualquer caminho indicado em `ANTIGRAVITY_TOKEN_PATH`. Um login do
host só vale para a conexão da mesma conta (mesmo e-mail ou mesmo refresh token), e um login do
Antigravity só para o Antigravity. Para o Antigravity e o Gemini CLI, ele fornece o refresh token
quando a conexão não tem um, e o cliente OAuth que acompanha o próprio refresh token dele. Para os
outros provedores OAuth, um token do host diferente do guardado é gravado no gateway. Uma chave de
API do host é só comparada, nunca gravada.

---

## Interoperar com o formato do gateway

O sincronizador e o gateway compartilham um banco, então precisam concordar sobre o formato dos
valores. Estas convenções importam:

- **`expires_at`.** Uma coluna TEXT. Versões do OmniRoute sem a correção a liam com
  `new Date(...)`, então um epoch numérico gravado como texto virava Invalid Date e a conexão ficava
  sem validade conhecida; a 3.8.56, a versão testada, lê esse valor. O OmniRTKSync grava
  **ISO-8601 UTC**.
- **`token_expires_at`.** O gateway a prefere a `expires_at`, então uma renovação grava as duas com
  o mesmo instante.
- **`test_status`.** O OmniRoute só trata `"active"` como saudável; `"ok"` não é reconhecido e faz a
  conexão parecer estar em estado de erro.

O projeto irmão trabalha com um esquema em colunas JSON em que um número sobrevive à ida e volta, e
as regras são o oposto. Errar isso desliga em silêncio a renovação proativa do gateway —
veja [Correções no upstream](Upstream-Fixes-pt-BR.md).

---

## Camada web

- `ThreadingHTTPServer` com `daemon_threads`, para que um pedido lento não bloqueie a sondagem de
  saúde.
- A sondagem do gateway fica em cache por 30 s, então `/healthz` não custa uma chamada HTTP de
  saída a cada pedido.
- Desconexões do cliente (`BrokenPipe`, `ConnectionReset`, `ConnectionAborted`) são engolidas;
  erros de verdade ainda chegam ao handler padrão.
- Toda página é montada por `render.py` com os dados já embutidos — o banco nunca sai do processo
  do servidor.
- As ações são POST-Redirect-GET em `/actions/*`.

---

## Estado que pertence ao sincronizador

Gravado ao lado do banco (ou em `DATA_DIR`), nunca dentro do esquema do gateway:

| Arquivo | Conteúdo |
| :--- | :--- |
| `.dashboard_auth.json` | Legado: credenciais definidas pela tela em versões antigas; só é lido quando o `ui_prefs.sqlite` não guarda nenhuma. |
| `.dashboard_recovery` | Hash de recuperação de emergência, modo `0600`. |
| `ui_prefs.sqlite` | Idioma da interface, as credenciais definidas pela tela (a senha como hash PBKDF2) e as configurações da entrada federada. |
| `.sso_client_secret` | Segredo do cliente OIDC digitado na tela, modo `0600`. |
| `logs/omnirtksync.log` | Log persistente com rotação. |

---

## Criptografia em repouso

O OmniRoute pode cifrar `access_token`, `refresh_token` e `api_key` no próprio lugar, prefixando o
valor guardado com `enc:v1:` (`src/lib/db/encryption.ts`). O sincronizador usa a chave do próprio
gateway para ler as credenciais cifradas e para gravar os tokens renovados no mesmo formato. A chave
vem de `STORAGE_ENCRYPTION_KEY` ou, quando ela está vazia, do arquivo que o gateway grava ao lado do
banco: veja [Variantes de gateway](Gateway-Variants-pt-BR.md).

O sincronizador mantém a leitura do texto claro legado. Quando um token guardado não pode ser
decifrado, ele não é substituído, nada é enviado ao provedor e o ciclo registra uma `FAILURE`. Um
token ainda guardado em texto claro também não é substituído enquanto a tabela tiver valores
cifrados e a chave em uso não abrir nenhum deles.
Um valor com o prefixo `enc:v1:` já é texto cifrado, e o helper de criptografia o deixa intacto.
