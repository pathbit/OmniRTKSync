# Licenciamento e capacidade: quantas assinaturas para quantas pessoas

[English](Licensing-And-Capacity.md) | Português (Brasil) | [Español](Licensing-And-Capacity-es.md)

A pergunta sempre chega como conta de aritmética. *Somos doze devs — quantos
planos Max a gente compra?* Parece uma divisão, e é. O problema é que
**ninguém publica o divisor**.

Nenhuma das assinaturas de consumo envolvidas aqui informa a capacidade absoluta
de um único assento. O que elas publicam é um multiplicador relativo e uma janela
de reset. Então uma tabela dizendo "1 licença atende 4 devs" só poderia ser
produzida inventando o número que ninguém divulga — e o número inventado seria
repetido por anos por gente que não teria como conferi-lo.

Esta página faz as três coisas que dá para fazer honestamente no lugar:

1. dá a **fórmula**, com cada variável nomeada;
2. preenche o lado da **demanda** com números que foram de fato medidos;
3. dá o **comando** que encontra o divisor que falta na *sua* instalação —
   e, neste gateway, mostra onde o OmniRoute guarda um espaço com o formato exato
   dele.

Para o lado de roteamento, credenciais e saída de rede das mesmas contas, veja
[Arquitetura](Architecture-pt-BR.md), [Autenticação](Authentication-pt-BR.md) e
[Saída de rede e várias sessões](Egress-And-Multi-Session-pt-BR.md).

---

## O que os fornecedores publicam, e o que eles seguram

| Fornecedor | O que é publicado | Número absoluto? |
| :--- | :--- | :--- |
| Anthropic Pro/Max | "Your session-based usage limit will reset every five hours." · "Max 5x provides five times more usage per session than the Pro plan." · "Max 20x provides 20 times more usage per session than the Pro plan." · "Max plans also have a weekly usage limit that applies across all models." | **Não.** Só multiplicador e janela. |
| Anthropic (página de limites) | "Your usage is affected by several factors, including the length and complexity of your conversations, the features you use, which Claude model you're chatting with, and the effort level you've selected." | **Não.** |
| OpenAI Codex | "Local messages and cloud chats share your plan's usage allowance. Weekly limits may also apply." · uma "rolling five-hour period" · faixas por plano (Plus 10–100 / 25–200 / 250–2.000 mensagens conforme o modelo) | **Não** — a própria página diz: "These estimates are not fixed message limits; check your usage dashboard for current limits and reset times." |
| Google Gemini API | "Rate limits depend on a variety of factors (such as your usage tier) and can be viewed in Google AI Studio." | **Não.** Remete ao console. |
| Google Gemini Code Assist | Standard: **1.500** requisições **por usuário por dia** · Enterprise: **2.000** requisições **por usuário por dia** · **2** requisições por segundo **por usuário** | **Sim — e por usuário.** |

`[FONTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — lido em 12/09/2026]`
`[FONTE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — lido em 12/09/2026]`
`[FONTE: https://learn.chatgpt.com/docs/pricing — lido em 12/09/2026]`
`[FONTE: https://ai.google.dev/gemini-api/docs/rate-limits — lido em 12/09/2026]`
`[FONTE: https://docs.cloud.google.com/gemini/docs/quotas — lido em 12/09/2026]`

A mesma página do Google também lista "6000 requests per day for code generation and
completion" e "960 requests per day for chat and visualization in Cloud
Assist" **sem separar por plano** — e a segunda é atribuída ao *Cloud*
Assist, não ao *Code* Assist. Cite-as com esse rótulo exato ou não cite.

**A linha do Code Assist é a instrutiva.** A única vez em que um fornecedor de fato
imprime um número, ele vem carimbado *por usuário*. Não existe um pote de 1.500
requisições que doze devs dividem; existem doze potes de 1.500. Isso não é detalhe
de redação — é a forma da resposta inteira, e a seção sobre os termos de uso,
abaixo, chega à mesma forma por um caminho totalmente diferente.

---

## O único lugar onde o número existe: a API

`[FONTE: https://platform.claude.com/docs/en/api/rate-limits — lido em 12/09/2026]`

| Tier | RPM (Opus 5 / Sonnet 5) | Tokens de entrada/min | Tokens de saída/min | Teto de gasto mensal |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1.000 | 2.000.000 | 400.000 | US$ 500 |
| Build | 5.000 | 5.000.000 | 1.000.000 | US$ 1.000 |
| Scale | 10.000 | 10.000.000 | 2.000.000 | US$ 200.000 |

Dois avisos da mesma página importam para um time que liga tudo de uma vez:

> "New organizations and organizations with limited usage history may start in
> the **Evaluation tier, with limits below the standard limits** shown on this
> page."

> "You might also encounter 429 errors because of **acceleration limits** on the
> API if your organization has a sharp increase in usage."

Doze devs começando na mesma manhã disparam os dois. O tier calculado abaixo é o
tier em regime estável, não o do primeiro dia.

E o detalhe que muda a aritmética em uma ordem de grandeza:

> "**For most Claude models, only uncached input tokens count toward your ITPM
> rate limits.**"

Então `input_tokens` conta, `cache_creation_input_tokens` conta e
`cache_read_input_tokens` **não** conta. No histórico medido abaixo, **98,3% de
todos os tokens movidos são leituras de cache**, e a razão entre a mediana da
entrada total e a mediana da entrada que conta é **21,1×**. Dimensionar o caminho
da API somando leituras de cache compra cerca de vinte vezes mais capacidade do
que a carga precisa.

**Atenção ao alcance dessa regra.** Ela está na página de rate limits **da API**.
Nada lido aqui diz que o medidor de cinco horas de uma assinatura Pro/Max ignora
leituras de cache. É por isso que a tabela da API, abaixo, usa a entrada não
cacheada e a tabela de assinatura usa os tokens **totais** — e é por isso que o que
uma assinatura de fato conta continua sendo uma medição em aberto.

---

## A fórmula

| Símbolo | Nome | Unidade | De onde vem |
| :--- | :--- | :--- | :--- |
| `N` | devs no time | pessoas | contagem de pessoas |
| `c` | fator de concorrência | 0–1 | meça — a fração de `N` pedindo no mesmo instante |
| `U_sim` | usuários ativos simultâneos | sessões | `U_sim = N × c` |
| `R_h` | requisições por hora por sessão ativa | req/h | medido abaixo |
| `T_in` | tokens de entrada **não cacheados** por requisição | tokens | medido abaixo — só no caminho da API |
| `T_tot` | tokens de entrada **totais** por requisição | tokens | medido abaixo — caminho da assinatura |
| `T_out` | tokens de saída por requisição | tokens | medido abaixo |
| `W_h` | janela de reset da cota | horas | publicada: 5 h (Anthropic, Codex). O reset de duas horas por família visto no Antigravity é **uma observação de log**, não uma janela publicada `[FONTE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L839]` |
| `F` | folga | adimensional | uma decisão operacional; 0,30 em todas as tabelas daqui |
| `C_window` | capacidade de **uma** licença dentro de `W_h` | tokens ou requisições | **não publicada** — meça, veja abaixo |

```
U_sim   = N × c

# caminho da API — o teto ignora as leituras de cache
D_api   = U_sim × R_h × T_in × W_h × (1 + F)

# caminho da assinatura — não se sabe o que o medidor conta, então use o total
D_sub   = U_sim × R_h × (T_tot + T_out) × W_h × (1 + F)

L       = max( ceil(D / C_window) , L_burst )
```

A rajada é conferida à parte, porque uma cota por janela e um teto por minuto são
tetos diferentes, e o segundo estoura primeiro:

```
RPM_required   = U_sim × R_h / 60 × (1 + F)
input_per_min  = RPM_required × T_in
output_per_min = RPM_required × T_out
L_burst        = máximo, entre os três, de ceil(necessário / teto da licença)
```

**A unidade de `D` e a unidade de `C_window` têm de ser a mesma.** Se você calibrou
`C_window` pela barra de uso de uma assinatura, ele saiu em tokens totais, então
`D` tem de ser `D_sub`. Misturar os dois é o erro silencioso mais provável do
método inteiro.

---

## Demanda medida

**Este bloco é um instantâneo, não uma constante.** O histórico do Claude Code é um
corpus vivo: cresce a cada sessão, então o mesmo script rodado amanhã na mesma
máquina devolve números diferentes, e nenhuma das duas execuções está errada. O que
torna um número publicado conferível é o recorte — os arquivos de sessão só recebem
acréscimos no fim, então tudo o que vem antes de um instante passado para de mudar.
Daí o `--until`, e daí o comando completo:

```bash
./.venv/bin/python tools/measure_agent_usage.py --until 2026-09-13T00:00:00Z
```

`[FONTE: saída do comando acima, histórico de UMA máquina, cortado em 2026-09-13T00:00:00Z]`

```
history read                                : ~/.claude/projects/**/*.jsonl
cutoff (--until)                            : 2026-09-13T00:00:00Z
sessions analyzed                           : 114
unique turns (dedup by message.id)          : 6648
T_in  input counted for ITPM     median     : 4178
T_in  input counted for ITPM     p90        : 8227
T_out output                     median     : 706
T_out output                     p90        : 1361
T_cache cache read               median     : 83413
T_tot total input (counted+cache) median    : 88353
T_tot total input (counted+cache) p90       : 303214
R_h   requests per active hour   median     : 194
R_h   requests per active hour   p90        : 343
cache read share of total                   : 98.3%
total input / counted input ratio           : 21.1x
peak concurrent sessions                    : 13
response lines (with usage)                 : 34305
distinct message.id                         : 15905
inflation from counting lines, not responses: 2.16x
```

Rode **sem** `--until` e você obtém o histórico de hoje — maior, e a coisa certa a
usar quando você estiver dimensionando o seu próprio time. Rode com o recorte acima
**na máquina medida** e você obtém exatamente o bloco impresso aqui, duas vezes
seguidas. Na sua máquina você obtém os seus números, e esse é o ponto.

Quatro ressalvas têm de viajar com esses números, sempre:

1. **Deduplicar não é opcional.** Uma resposta da API é gravada em várias linhas
   `type: "assistant"` — o texto e cada bloco de ferramenta — repetindo o mesmo
   `message.id` e o mesmo objeto `usage`. Contar linhas infla tudo em **2,16×** —
   34.305 linhas de resposta contra 15.905 ids distintos, as três últimas linhas
   da saída acima. Esse fator deixou de ser uma afirmação em prosa: o script o
   conta e o imprime. Qualquer número de consumo tirado do histórico do Claude
   Code sem deduplicar por `message.id` está errado por um fator de cerca de dois.
2. **21,1× é uma razão entre duas medianas**, não a mediana das razões. Serve para
   a ordem de grandeza, não para contabilidade.
3. **A máquina medida roda orquestração com subagentes.** O pico de 13 sessões
   simultâneas é o paralelismo de um operador, não a concorrência de um time.
   Trate `R_h ≈ 194 req/h` como uma **sessão de agente** — uma requisição a cada
   ~19 s — não como "uma pessoa digitando". O uso interativo da linha de comando
   sem subagentes mede menos. Rode o script na sua máquina.
4. **É uma máquina, um operador, um jeito de trabalhar.** O recorte torna o número
   *auditável*; não o torna *geral*. Nada aqui diz que o seu histórico se parece
   com este — e é por isso que cada tabela abaixo é um exemplo resolvido do
   método, não uma tabela de consulta.

---

## Dimensionamento: caminho da assinatura

É para este caminho que o OmniRoute foi feito — ele multiplexa **credenciais de
assinatura**, uma conexão por conta. Unidade: **tokens totais**, leituras de cache
inclusas, pela regra acima. `W_h = 5 h` é publicado; as outras duas entradas não
são medições e não se vestem como tal:

> **`c = 0,6` e folga de 30% são escolhidos.** Ninguém os mediu aqui. `c` é a
> fração do time pedindo no mesmo instante, e a tabela da fórmula, acima, diz com
> todas as letras que ele precisa ser medido — no seu próprio time, contando
> sessões simultâneas, não lendo esta página. Ele é impresso no topo da saída de
> `tools/sizing.py` sob o rótulo `chosen` justamente para nunca ser citado como um
> achado. O trecho "`c` muda a resposta mais do que `N`", abaixo, é o motivo para
> se importar: esta é a entrada que mais merece a sua própria medição.

`[FONTE: `./.venv/bin/python tools/sizing.py`, com as entradas medidas acima e c e folga definidos por escolha]`

| Perfil | Devs | `U_sim` | Demanda em uma janela de 5 h | Licenças |
| :--- | ---: | ---: | ---: | :--- |
| mediana | 3 | 1,8 | 202.146.118 tokens | `ceil(D / C_window)` |
| mediana | 12 | 7,2 | 808.584.473 tokens | `ceil(D / C_window)` |
| mediana | 40 | 24,0 | 2.695.281.576 tokens | `ceil(D / C_window)` |
| p90 | 3 | 1,8 | 1.222.289.932 tokens | `ceil(D / C_window)` |
| p90 | 12 | 7,2 | 4.889.159.730 tokens | `ceil(D / C_window)` |
| p90 | 40 | 24,0 | 16.297.199.100 tokens | `ceil(D / C_window)` |

A coluna da direita fica simbólica **porque nenhum fornecedor publica
`C_window`**. Preencha com a sua própria medição e a divisão fecha em uma linha. É
exatamente aí que um método se separa de uma tabela inventada: o método diz o que
falta, em que unidade e como obter.

## Dimensionamento: caminho da chave de API

O OmniRoute também guarda chaves de API simples — quatro das cinco conexões na
instalação inspecionada aqui são chaves, não contas OAuth (a consulta e a saída
dela estão na seção sobre o subsistema de cota, abaixo). Para essas, o teto **é**
publicado, então a tabela se resolve. Unidade: **tokens de entrada não
cacheados**. Folga de 30%, `c` escolhido como acima e variado de propósito para
mostrar o quanto ele muda as coisas.

| Perfil | Devs | `c` | `U_sim` | RPM | Entrada/min | Saída/min | Tier mínimo |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| mediana | 3 | 0,6 | 1,8 | 8 | 31.611 | 5.342 | Start |
| mediana | 12 | 0,6 | 7,2 | 30 | 126.443 | 21.366 | Start |
| mediana | 12 | 1,0 | 12,0 | 50 | 210.738 | 35.611 | Start |
| mediana | 40 | 0,4 | 16,0 | 67 | 280.984 | 47.481 | Start |
| mediana | 40 | 0,6 | 24,0 | 101 | 421.477 | 71.221 | Start |
| mediana | 40 | 1,0 | 40,0 | 168 | 702.461 | 118.702 | Start |
| p90 | 3 | 0,6 | 1,8 | 13 | 110.053 | 18.206 | Start |
| p90 | 12 | 0,6 | 7,2 | 54 | 440.210 | 72.824 | Start |
| p90 | 40 | 0,6 | 24,0 | 178 | 1.467.368 | 242.748 | Start |
| p90 | 40 | 1,0 | 40,0 | 297 | 2.445.613 | 404.580 | **Build** |

Três coisas a ler nela:

- **Um time de quarenta pessoas no perfil mediano ainda cabe no tier Start.** Só o
  canto extremo — quarenta devs, todos simultâneos, no perfil p90 — precisa do
  Build, e o que o empurra para lá são os tokens de entrada por minuto (2,45 M
  contra 2,00 M), não as requisições por minuto.
- **O teto de rajada raramente é o que dói.** Contra os 1.000 RPM do Start, três
  devs com `c = 0,6` precisam de 8 RPM (132× de folga), doze precisam de 30 (33×),
  quarenta precisam de 101 (9×).
- **`c` muda a resposta mais do que `N`.** Quarenta devs com `c = 0,4` e doze com
  `c = 1,0` caem no mesmo tier. Medir a concorrência vale mais do que contar
  cadeiras.

---

## O que este sincronizador mostra sobre isso

A pergunta de capacidade chega ao painel por exatamente uma cadeia, e vale nomear
cada elo, porque os nomes dos campos mudam a cada passo.

**O sinal de saturação.** O OmniRoute guarda a trava numa coluna,
`rate_limited_until TEXT` em `provider_connections` — ou como `rateLimitedUntil`
dentro da coluna JSON `data`, em instalações migradas do esquema de coluna única.
O `get_all_connections` projeta as duas numa única chave, `rateLimitedUntil`
(`src/omni_rtksync/gateway.py`). O `ConnectionRecord.rate_limit_active`
a lê como **um prazo, não uma flag** (`src/omni_rtksync/models.py`) — ela
guarda o instante em que a janela do provedor reabre, então tratar a simples
presença do campo como "limitada" deixava uma conexão amarela para sempre depois
do primeiro 429. Quando o prazo ainda está no futuro, o `health_status` devolve
`rate_limited`, que o painel pinta como o selo **Rate limit** na coluna de saúde da
tabela de conexões (chave `health.rate_limited` em `src/omni_rtksync/locales/en.json`,
`HEALTH_PRESENTATION` em `src/omni_rtksync/render.py`). Veja em [Painel](Dashboard-pt-BR.md) onde essa
coluna fica.

**O contador que fecha o ciclo.** Quando o prazo passa, a sincronização remove a
trava e registra a ação como `Expired rate-limit lock removed`
(`OmniSyncEngine._sync_all_locked`, `src/omni_rtksync/cli.py`). Essas entradas se acumulam no modal
**Logs** do agendador, uma por ciclo. Contá-las por conta por dia durante uma
semana é a única evidência que de fato decide se `L` estava certo: uma conta que
trava todo dia está subdimensionada; uma conta que nunca trava é folga em que você
pode pôr mais gente. Tudo antes desta seção é projeção.

**A contagem de pessoas.** Os cartões de métricas trazem **Contas OAuth** e
**Chaves de API** (chaves `metric.oauth_accounts` e `metric.api_keys` em `src/omni_rtksync/locales/en.json`). O primeiro é o `L` da seção sobre os
termos de uso, abaixo — contas com um titular próprio cada. O segundo é o caminho
das chaves de API, que é dimensionado por tier e não por assento.

**A alavanca mais barata.** Os **Combos registrados** e a seção **Combos de
resiliência** listam cada combo e a cascata de modelos dele, lidos da tabela
`combos` do OmniRoute como `name`, `kind` e `models`
(`get_all_combos` em `src/omni_rtksync/gateway.py`). Isso importa mais do que parece:
a cota pode se esgotar **por família de modelos** enquanto a conta em si continua
saudável. Durante um bloqueio do Antigravity, todo modelo da família Gemini
respondia 503 enquanto o Claude e os modelos de pesos abertos na mesma conta
seguiam respondendo
`[FONTE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L834-L870]`.
Um combo de fallback que atravessa famílias, portanto, multiplica a capacidade
efetiva **sem comprar licença** — e é a única alavanca daqui que não esbarra no
limite dos termos de uso, abaixo. A instalação inspecionada tinha **0 combos**
registrados — o comando de contagem e a saída completa dele estão na seção sobre o
subsistema de cota, abaixo.

**Automação.** `POST /api/test-gateway` devolve `connectionsCount` e `combosCount`
(`handle_test_gateway` em `src/omni_rtksync/web.py`), e a linha de comando imprime o
mesmo inventário:

```bash
omnirtksync --status --db-path ~/.omniroute/data/storage.sqlite
```

O produto tenta cinco caminhos, nesta ordem, e fica com o primeiro que existir:
`/app/data/storage.sqlite`, `/app/data/data.sqlite`,
`~/.omniroute/data/storage.sqlite`, `~/.omniroute/storage.sqlite`,
`~/.omniroute/data.sqlite`
`[FONTE: src/omni_rtksync/config.py, Settings.from_env]`. Ou seja, o trecho `data/`
não é obrigatório — ele só vem primeiro. Escreva o caminho que a sua instalação de
fato tem; numa instalação em contêiner é o primeiro, numa local geralmente é o
terceiro.

**O que o painel não mostra, e não vai fingir que mostra:** contagens de tokens,
percentual de cota consumida, a janela restante ou `max_concurrent`. O
sincronizador lê a saúde das credenciais; não é um produto de medição de consumo.

### Uma lacuna que vale nomear

`provider_connections` também carrega `backoff_level INTEGER DEFAULT 0`
`[FONTE: esquema lido de um diegosouzapw/omniroute:latest em execução, 12/09/2026]`.
A sincronização remove `rate_limited_until` quando o prazo passa
(`update_connection_health` em `src/omni_rtksync/gateway.py`), mas **nunca zera o `backoff_level`**.
O projeto irmão
9RTKSync zera o equivalente dele quando remove a trava
`[FONTE: 9RTKSync/src/nine_rtksync/normalizer.py, normalize_connection_data — `data["backoffLevel"] = 0`]`.
Se o OmniRoute faz o nível decair sozinho não foi verificado. Fica registrado aqui
porque um nível de backoff velho faria uma conta parecer mais saturada do que está,
que é precisamente o tipo de erro que esta página existe para evitar.

---

## O espaço com o formato de `C_window` — presente, e em parte preenchido

Este é o achado realmente interessante sobre o OmniRoute, e precisa ser dito sem
exagerar.

O esquema que vem com ele contém um subsistema de cota completo. O esquema, ao
contrário de uma contagem de linhas, é uma propriedade durável — vem da imagem, não
do tráfego — e está a um comando de distância `[FONTE: `sqlite3 /tmp/omniroute.sqlite "SELECT sql FROM sqlite_master WHERE name='provider_quota_state';"` contra o `diegosouzapw/omniroute:latest`, 13/09/2026]`:

```sql
CREATE TABLE provider_quota_state (
  connection_id TEXT NOT NULL,
  model TEXT NOT NULL,
  tokens_used INTEGER NOT NULL DEFAULT 0,
  token_limit INTEGER NOT NULL DEFAULT 0,
  window_start INTEGER NOT NULL,
  window_reset INTEGER NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (connection_id, model)
);
```

`token_limit` por conexão *por modelo*, com os limites da janela ao lado, é o
`C_window` em forma de banco de dados — e na granularidade que a observação do
Antigravity diz ser necessária, que é por família de modelos e não por conta. Ao
lado dela ficam `quota_snapshots` (`window_key`, `remaining_percentage`,
`is_exhausted`, `next_reset_at`, `window_duration_ms`, `raw_data`),
`provider_plans` (`dimensions_json`, `source` restrito a `auto` ou `manual`),
e `quota_pools` com `quota_pool_connections`. Repare em `window_key`: é a dimensão
por modelo da própria `quota_snapshots`, e ela importa abaixo.

**Contá-las pede dois comandos, e o segundo é o fácil de errar.** O contêiner não
traz `sqlite3`, e o banco roda em modo WAL — então um `docker cp` só do
`storage.sqlite` lê um arquivo desatualizado e conta a menos tudo o que ainda está
no write-ahead log. Medido numa única cópia, lida duas vezes: **188 `call_logs` sem
o `-wal` ao lado, 209 com ele**. Vinte e uma linhas, 10% da tabela, invisíveis para
o comando mais curto — e em silêncio, já que nada dá erro. Copie o `-wal` junto:

```bash
docker cp omnirtk-router:/app/data/storage.sqlite     /tmp/omniroute.sqlite
docker cp omnirtk-router:/app/data/storage.sqlite-wal /tmp/omniroute.sqlite-wal

sqlite3 -header -column /tmp/omniroute.sqlite "
SELECT 'provider_quota_state' AS table_name, count(*) AS row_count FROM provider_quota_state
UNION ALL SELECT 'quota_snapshots',      count(*) FROM quota_snapshots
UNION ALL SELECT 'provider_plans',       count(*) FROM provider_plans
UNION ALL SELECT 'quota_pools',          count(*) FROM quota_pools
UNION ALL SELECT 'daily_usage_summary',  count(*) FROM daily_usage_summary
UNION ALL SELECT 'usage_history',        count(*) FROM usage_history
UNION ALL SELECT 'call_logs',            count(*) FROM call_logs
UNION ALL SELECT 'combos',               count(*) FROM combos
UNION ALL SELECT 'provider_connections', count(*) FROM provider_connections;"
```

`[FONTE: saída do comando acima contra um `diegosouzapw/omniroute:latest` em execução, em 2026-09-13T02:20:53Z]`

```
table_name            row_count
--------------------  ---------
provider_quota_state  0
quota_snapshots       48
provider_plans        0
quota_pools           0
daily_usage_summary   0
usage_history         8
call_logs             209
combos                0
provider_connections  5
```

**Leia essa tabela como um instante, não como uma propriedade.** `call_logs` e
`quota_snapshots` sobem conforme o tráfego passa: rode o comando duas vezes, com
alguns minutos de intervalo, e as contagens mudam. Os zeros são a parte durável, e
os 48 snapshots são a parte interessante:

```bash
sqlite3 -header -column /tmp/omniroute.sqlite "
SELECT c.provider, c.auth_type, count(s.id) AS snapshots,
       count(DISTINCT s.window_key) AS models,
       min(s.created_at) AS first_seen, max(s.created_at) AS last_seen
FROM provider_connections c LEFT JOIN quota_snapshots s ON s.connection_id = c.id
GROUP BY c.id ORDER BY snapshots DESC;"
```

```
provider     auth_type  snapshots  models   first_seen                last_seen
-----------  ---------  ---------  -------  ------------------------  ------------------------
antigravity  oauth      48         16       2026-09-12T23:29:23.587Z  2026-09-13T01:55:03.806Z
openrouter   apikey     0          0
mistral      apikey     0          0
groq         apikey     0          0
gemini       apikey     0          0
```

**O OmniRoute preenche `quota_snapshots` sozinho, por chave de janela, na conexão
OAuth — e só nela.** Dezesseis valores distintos de `window_key` numa conta: nomes
de modelos (`claude-sonnet-4-6`, `gemini-3.1-pro-high`,
`gpt-oss-120b-medium`) ao lado de chaves agregadas (`claude_gpt_weekly`), mais duas
(`chat_20706`, `chat_23310`) que parecem contadores por conversa e não cabem em
nenhuma das duas descrições. As quatro conexões de chave de API não têm nenhum. Essa
é a dimensão por modelo, preenchida, sem que ninguém tenha declarado antes um plano
em `provider_plans`.

**E isso ainda não é o `C_window`.** Cada uma das 48 linhas diz
`remaining_percentage = 100.0`, `is_exhausted = 0`, com `window_duration_ms` e
`raw_data` NULL em todas — uma conta que ninguém usou o bastante para arranhar.
Mais importante que o vazio dos números é a *unidade* deles: um percentual é
`1 − p`, a fração consumida. É o lado esquerdo do procedimento de calibração no fim
desta página, não a resposta dele. Para obter o `C_window` em tokens você ainda
precisa casar esse percentual com os tokens que de fato moveu na mesma janela. O
que o OmniRoute dá de graça é o `p` — lido por máquina, por modelo, em vez de
estimado a olho numa barra de progresso. É um atalho de verdade, e vale exatamente
isso.

`provider_quota_state` — a tabela que carrega `token_limit`, o número absoluto —
continua em 0. Se o OmniRoute algum dia a grava, e a partir de qual resposta do
upstream, não foi verificado.
Este sincronizador não lê nenhuma dessas tabelas:
`git grep -n 'quota_snapshots\|provider_quota_state' -- src/` não devolve nada.

A mesma reserva vale para os ajustes por conexão
`max_concurrent INTEGER` e `rate_limit_protection INTEGER DEFAULT 0`, que são onde o
`c` se materializaria por conta:

```bash
sqlite3 -header -column /tmp/omniroute.sqlite "
SELECT provider, auth_type, max_concurrent, rate_limit_protection, backoff_level,
       expires_in
FROM provider_connections;"
```

```
provider     auth_type  max_concurrent  rate_limit_protection  backoff_level  expires_in
-----------  ---------  --------------  ---------------------  -------------  ----------
antigravity  oauth                      0                      0              3599
groq         apikey                     0                      0
openrouter   apikey                     0                      0
gemini       apikey                     0                      0
mistral      apikey                     0                      0
```

`[FONTE: saída do comando acima, no mesmo instante 2026-09-13T02:20:53Z]` — uma conta
OAuth contra quatro chaves de API, `max_concurrent` NULL nas cinco,
`rate_limit_protection` 0 nas cinco. O ajuste existe e ninguém mexeu nele.

Uma nota sobre granularidade, já que a documentação do projeto irmão se lê de outro
jeito: o 9Router guarda travas por família como chaves `modelLock_*` dentro do JSON
da conexão. **Não existe `modelLock_*` no OmniRoute.** Aqui a *trava* é um único
prazo para a conexão inteira (`rate_limited_until`). A granularidade por modelo
ainda existe: ela vive em `quota_snapshots.window_key`, que está preenchida, e
viveria em `provider_quota_state.model`, que não está.

---

## Meça a demanda aqui, não só no notebook de quem desenvolve

O script acima lê o histórico do Claude Code numa máquina. O OmniRoute tem algo
melhor para um time, porque é por conta: `usage_history` registra cada chamada que
passou pelo gateway com a divisão exata de tokens de que a fórmula precisa
`[FONTE: esquema lido de um diegosouzapw/omniroute:latest em execução, 12/09/2026]`.

```bash
# Instalação nativa. Num contêiner, copie o banco antes, como acima
# (com o arquivo `-wal`, ou a contagem sai a menos).
sqlite3 -header -column ~/.omniroute/data/storage.sqlite "
SELECT provider,
       count(*)                                  AS requests,
       sum(tokens_input + tokens_cache_creation) AS billed_input,
       sum(tokens_cache_read)                    AS cache_read,
       sum(tokens_output)                        AS output,
       min(timestamp)                            AS first_call,
       max(timestamp)                            AS last_call
FROM usage_history GROUP BY provider ORDER BY requests DESC;"
```

Rodado contra o banco em uso, ele responde:

```
provider    requests     billed_input       cache_read        output first_call                last_call
----------  -----------  -----------------  ----------------  -----  ------------------------  ------------------------
gemini      4            18                 0                 237    2026-09-12T22:47:04.218Z  2026-09-12T22:54:42.006Z
mistral     2            18                 0                 4      2026-09-12T22:47:03.788Z  2026-09-12T22:54:39.507Z
groq        1            18                 0                 2      2026-09-12T22:47:42.194Z  2026-09-12T22:47:42.194Z
openrouter  1            36                 0                 12     2026-09-12T22:48:00.963Z  2026-09-12T22:48:00.963Z
```

**São oito linhas de testes de fumaça, não uma carga de trabalho.** O formato da
consulta está provado; o volume não prova nada. Mapeado na fórmula:
`T_in = tokens_input + tokens_cache_creation`, `T_tot = T_in + tokens_cache_read`,
`T_out = tokens_output`, e o `R_h` sai de agrupar por
`strftime('%Y-%m-%dT%H', timestamp)` junto com `connection_id`.

Dois limites desta fonte. Ela só enxerga o tráfego que passou **pelo** gateway —
alguém que aponte o Claude Code direto para a própria assinatura é invisível para
ela. E a `usage_history` disputa os mesmos fatos com a `call_logs`; a `call_logs`
guarda a linha por requisição com `connection_id`, `status` e as mesmas colunas de
tokens, e é a fonte melhor quando você precisa separar sucessos de 429.

---

## O limite que não é de capacidade

Tudo acima dimensiona **capacidade técnica**. Nada disso autoriza dividir uma
assinatura, e o texto do fornecedor é explícito
`[FONTE: https://code.claude.com/docs/en/legal-and-compliance — lido em 12/09/2026]`:

> "Advertised usage limits for Pro and Max plans assume **ordinary, individual
> usage** of Claude Code and the Agent SDK."

> "**OAuth authentication is intended exclusively for purchasers** of Claude
> Free, Pro, Max, Team, and Enterprise subscription plans and is designed to
> support ordinary use of Claude Code and other native Anthropic applications."

> "Anthropic does not permit third-party developers to offer Claude.ai login
> into their own applications, or to **route requests through Free, Pro, or Max
> plan credentials on behalf of their users**."

> "**Customers may not pay for, resell, or intermediate Claude usage on their
> end users' behalf.** Each end user must authenticate with their own Anthropic
> API key, Claude subscription plan credentials, or 3P inference provider
> credential."

Isso fecha a pergunta original com uma resposta que **não depende de medir nada**:

> **Para Claude Pro/Max, `L = N`.** Doze devs, doze assinaturas, cada uma
> comprada e autenticada pelo próprio titular. O gateway não reduz esse número.
> Ele existe para roteamento, fallback entre famílias, renovação de credenciais e
> observabilidade sobre contas que **já são individuais** — e é exatamente aí que
> ele se paga.

O dimensionamento por chave de API vale por inteiro para o **caminho da API** — uma
chave de organização, cobrada da organização, distribuída internamente. O mesmo
documento permite isso com todas as letras: *"This does not restrict how customers provision and manage
their own API keys … for use by the customer's own authorized users."*

Para o **Google AI Pro / Antigravity** e para os planos da **OpenAI**, os termos
equivalentes não foram lidos. Não presuma simetria entre os fornecedores.

Uma consequência operacional, já que é a forma natural de qualquer gateway com
todas as contas cadastradas: várias sessões numa conta não chamam atenção, mas
várias contas saindo por um endereço só chamam. O OmniRoute modela a correção como
um vínculo de saída por conta, e um pool inativo ou sem endereço falha em silêncio
de volta para o do host — a página inteira
[Saída de rede e várias sessões](Egress-And-Multi-Session-pt-BR.md) trata disso, e
o [Teste de saída de rede](Egress-Testing-pt-BR.md) é a bancada que prova de onde o
tráfego realmente sai.

---

## Renovação de credencial não é cota

São dois relógios diferentes. Confundi-los produz o diagnóstico errado, e este
repositório existe em parte porque eles foram confundidos.

| | Validade da credencial | Cota |
| :--- | :--- | :--- |
| Duração | 3.599 s ≈ 1 h, lido da conexão | 5 h / semanal; 2 h por família, observado |
| Sintoma | 401, desconexão "espontânea" | 429 / 503 |
| Campo | `expires_at` | `rate_limited_until` |
| Quem resolve | renovação automática — o que este sincronizador faz | esperar a janela, ou comprar um assento |
| Escala com o time? | **Não** | **Sim** |

A hora da primeira coluna não é folclore: o gateway guarda o tempo de vida que o
provedor lhe entregou, e na conexão OAuth daqui ele diz
`expires_in = 3599` — a consulta está na seção sobre o subsistema de cota, na mesma saída.
`[FONTE: `SELECT provider, auth_type, expires_in FROM provider_connections WHERE auth_type='oauth'`, 2026-09-13T02:20:53Z]`
É **uma** conexão em **um** provedor, então leia como "esta credencial dura uma
hora", não como "tokens OAuth duram uma hora".

A reclamação de que "ele desloga sozinho depois de uma hora" é um problema de
**formato de gravação**, não de falta de cota: `expires_at` é uma coluna TEXT que o
OmniRoute sem a correção lia com `new Date(...)`, então um epoch numérico gravado como
texto virava uma data inválida, o gateway concluía que a conexão não tinha validade
conhecida, e a renovação proativa parava naquela conexão. A 3.8.56, a versão testada,
renova. O sincronizador grava ali ISO-8601, o formato nativo do próprio gateway
(`update_connection` em `src/omni_rtksync/gateway.py`). **Nenhum
dos dois relógios entra na fórmula de capacidade.** A página [Correções no upstream](Upstream-Fixes-pt-BR.md)
conta a história desse bug de interpretação do lado do gateway.

---

## Reproduzir tudo desta página

Os dois scripts estão versionados aqui, porque um número sem um script
reproduzível vira, com tempo suficiente, um número inventado. Confira a afirmação
antes de confiar na página: `git ls-files tools/` tem de listar os dois.

| Script | O que produz |
| :--- | :--- |
| `tools/measure_agent_usage.py` | O perfil de demanda medido. Lê **somente** os campos numéricos de `usage`, o `message.id` e o `timestamp` do histórico do Claude Code — nenhum conteúdo de conversa é lido, agregado ou impresso. Deduplica por `message.id` e imprime o fator de inflação que a deduplicação remove. `--until ISO` congela o corpus num instante passado, e é isso que torna um número publicado conferível. |
| `tools/sizing.py` | As duas tabelas de dimensionamento e a folga de rajada. As quatro primeiras linhas da saída rotulam cada entrada como `measured`, `published` ou `chosen`, com o comando de medição exato — a cadeia do histórico até a tabela é para ser percorrida de trás para a frente. Troque as constantes pelas suas e recalcule. |

Os números desta página vêm de três lugares diferentes, e a diferença é justamente
o ponto:

| Classe | De onde vem | Quanto vale |
| :--- | :--- | :--- |
| Publicado | uma página do fornecedor, com URL e data | cite, não tire média |
| Medido | um script deste repositório, com o comando dele | reproduzível — **naquele** corpus, **naquele** recorte |
| Arbitrado | uma escolha operacional (`c`, folga) | um exemplo resolvido; meça o seu |

O que não couber em nenhuma das três não tem lugar na página.

Para achar o `C_window` de uma assinatura, o único lugar onde ele aparece é
**Settings → Usage**, que mostra as barras de progresso das janelas de cinco horas
e semanal `[FONTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — lido em 12/09/2026]`:

1. Espere a janela zerar e anote o horário.
2. Trabalhe um período típico dentro da janela.
3. Leia a fração consumida `p` na barra e rode o script restrito àquele período,
   somando os tokens **totais** movidos — chame de `D_measured`. Numa conexão OAuth
   cadastrada no OmniRoute, `quota_snapshots.remaining_percentage` dá a você
   `1 − p` por chave de janela sem precisar estimar a olho — veja na seção acima o
   que ele diz e o que não diz.
4. `C_window ≈ D_measured / p`, em tokens totais.

É uma medição com procedimento declarado, não um palpite. E vale para *aquele*
plano, *aquele* modelo e *aquele* nível de esforço — a própria página do fornecedor
diz que os quatro fatores mexem no resultado.

Por fim, ao inspecionar a configuração de uma stack para confirmar o que foi
injetado, rode sempre `docker compose --no-interpolate config`. Sem a flag, o
comando imprime os segredos do ambiente direto no seu terminal.
