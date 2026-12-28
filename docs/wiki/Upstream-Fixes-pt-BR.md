# Correções no upstream

[English](Upstream-Fixes.md) | Português (Brasil) | [Español](Upstream-Fixes-es.md)

Parte do que este sincronizador contorna são bugs nos próprios gateways. Quando é esse o caso, a
correção pertence ao upstream — um contorno num sidecar só ajuda quem roda o sidecar.

Esta página registra o que foi encontrado e o que foi enviado.

---

## 9Router — `expiresAt` em epoch numérico desligava em silêncio a renovação OAuth

**PR no upstream:** [decolua/9router#3997](https://github.com/decolua/9router/pull/3997)

A `parseTimeMs()`, em `open-sse/services/oauthCredentialManager.js`, aceitava um `number` e
qualquer coisa que `Date` consiga interpretar — mas um epoch numérico **em forma de texto** caía no
ramo do `Date`, onde é um Invalid Date:

```js
new Date("1789012345678").getTime()  // NaN  -> parseTimeMs devolve null
```

Uma validade `null` desliga **os dois** caminhos de renovação proativa:

| Ponto de chamada | Efeito |
| :--- | :--- |
| `shouldRefreshCredentials()` | `expiresAtMs !== null` é falso — a renovação sob demanda nunca dispara. |
| `selectConnectionsNeedingRefresh()` | `if (expiresAtMs === null) continue;` — a varredura em segundo plano pula a conexão. |

A conexão então fica com um access token vencido e responde 401 até a pessoa se autenticar de novo
à mão. É o mesmo sintoma visível da issue #2546 do upstream ("a sessão morre 40-45 min depois do
login"), alcançado por um formato de entrada diferente.

**De onde vem esse formato:** as rotas de importação em lote gravam o valor informado pela pessoa
exatamente como veio — `grok-cli/bulk-import/route.js:77`, `codex/bulk-import/route.js:97`,
`kiro/import-cli-proxy/route.js:20` — enquanto `lib/oauth/kiroExternalIdp.js` já normaliza para
ISO. A convenção existia; o parser só não aceitava o que essas rotas podiam gravar.

**Correção:** a `parseTimeMs()` converte textos numéricos com a mesma heurística de segundos/ms que
já aplicava a números, e passou a ser exportada para que a `normalizeExpiresAt()` a reutilize — um
epoch já gravado se autocorrige para ISO na próxima renovação.

**O que este sincronizador faz agora:** nada. O bug está no 9Router, o gateway do projeto irmão
9RTKSync; o OmniRTKSync recusa um banco no desenho do 9Router
([Variantes de gateway](Gateway-Variants-pt-BR.md)).

---

## OmniRoute — validade em epoch numérico quebrava a checagem de saúde do token

**PR no upstream:** [cheaper-inference/OmniRoute#13444](https://github.com/cheaper-inference/OmniRoute/pull/13444)

`provider_connections.expires_at` / `token_expires_at` são colunas **TEXT**, então um epoch sempre
volta como texto. A `getEffectiveTokenExpiryMs()` ia direto para `new Date()`:

```ts
new Date("1789012345678").getTime()  // NaN
new Date(1789012345).getTime()       // 1970-01-21 — segundos lidos como milissegundos
```

A função auxiliar irmã logo abaixo, `getCopilotTokenExpiryMs()`, já tratava as duas formas
numéricas. O caminho principal das conexões nunca recebeu o mesmo tratamento.

Dois modos de falha em `checkConnection()`:

1. **Texto numérico → nunca renovado.** `NaN` → `0` → `hasKnownExpiry` falso → `isAboutToExpire`
   falso. Para um provedor com rotação (`codex`, `claude`, `kiro`, `openai`, …),
   `shouldRefreshByInterval` também é falso, então
   `if (!isAboutToExpire && !shouldRefreshByInterval) return;` retorna cedo em toda varredura. A
   renovação guiada pela validade, que o comentário ao redor diz preferir, fica desligada em
   silêncio.
2. **Epoch em segundos como número → um laço de renovação.** Interpretado como milissegundos, ele
   cai em 1970, então `isAboutToExpire` é sempre verdadeiro e *toda* varredura renova a conexão —
   gastando rotações de refresh token de uso único.

**Correção:** extrair o tratamento de número/texto para uma única `parseTokenExpiryMs()` exportada e
fazer os dois pontos de chamada passarem por ela. O OmniRoute 3.8.56, a versão testada, renova uma
conexão cujo `expires_at` é um texto numérico.

**O que este sincronizador faz agora:** em todo ciclo, um `expires_at` numérico é reescrito como
ISO-8601, venha uma renovação depois ou não, e `token_expires_at` recebe o mesmo valor quando está
vazio ou guarda o mesmo número. Uma renovação grava as duas colunas com o mesmo instante.

---

## O que corrigimos do nosso lado

O OmniRTKSync gravava `expires_at` como texto numérico e `test_status = 'ok'`, que o OmniRoute não
trata como saudável; agora grava ISO 8601 e `'active'`. Ele também respeita o que o gateway decidiu:
`'active'` não é gravado por cima de `banned`, `expired`, `deactivated` ou `credits_exhausted`, nem
enquanto há um rate limit em curso, e um token que o gateway rotacionou durante o ciclo não é
sobrescrito.
