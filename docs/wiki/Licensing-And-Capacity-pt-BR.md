# Licenciamento e capacidade: quantas assinaturas para quantas pessoas

[English](Licensing-And-Capacity.md) | Português (Brasil)

A pergunta chega sempre como uma conta de dividir: *somos doze, quantos planos
Max?* O problema é que **o divisor não é publicado por ninguém**. Nenhuma das
assinaturas de consumo envolvidas declara a capacidade absoluta de um assento —
o que existe é multiplicador relativo e janela de reset. Uma tabela dizendo "1
licença atende 4 devs" só poderia sair de um número inventado, e o número
inventado seria repetido por anos por quem não tem como conferir.

Então esta página entrega três coisas: a **fórmula**, a **demanda** medida de
verdade, e o **comando** que acha o divisor que falta no seu ambiente.

## O que os fornecedores publicam

Nada de absoluto, com uma exceção. A Anthropic publica janela de 5 h e
multiplicador (`Max 5x`, `Max 20x`) mais um limite semanal; a página de limites
diz que tamanho da conversa, recursos usados, modelo e nível de esforço afetam o
consumo. O Codex publica janela de cinco horas rolante e faixas por plano, e a
própria página avisa que não são limites fixos. O Gemini API remete ao painel.

A exceção é o **Gemini Code Assist**: Standard **1.500** requisições **por
usuário por dia**, Enterprise **2.000**, e **2** requisições por segundo **por
usuário**. Quando o fornecedor finalmente imprime um número, ele vem carimbado
*por usuário* — não existe um pote de 1.500 que doze devs dividem, existem doze
potes de 1.500. Essa é a forma da resposta inteira.

Fontes, todas lidas em 2026-09-12: a página do plano Max e a de limites da
Anthropic, a de preços do Codex, a de rate limits do Gemini API e a de quotas do
Gemini Code Assist, listadas com URL na seção em inglês.

## Onde o número existe: a API

A tabela de tiers da API da Anthropic é publicada `[FONTE:
https://platform.claude.com/docs/en/api/rate-limits — lido em 2026-09-12]`:
Start 1.000 RPM / 2 M entrada por minuto / 400 mil saída por minuto / US$ 500 de
teto mensal; Build 5.000 / 5 M / 1 M / US$ 1.000; Scale 10.000 / 10 M / 2 M /
US$ 200.000. A mesma página avisa que organizações novas podem começar num tier
de avaliação **abaixo** desses limites, e que um salto brusco de uso dispara
*acceleration limits* — doze devs entrando no mesmo dia acionam os dois.

E o detalhe que muda a conta: **só a entrada não-cacheada conta para o limite de
tokens por minuto da API**. No histórico medido, **98,3% de todos os tokens
trafegados são leitura de cache**, e a razão entre a mediana da entrada total e a
da entrada que conta é **21,1×**. Quem dimensiona o caminho de API somando cache
lido compra vinte vezes mais do que precisa. **Cuidado com o escopo**: essa
regra é da página da API. Nada do que foi lido diz que o medidor de 5 h de uma
assinatura ignora leitura de cache — por isso a tabela de assinatura usa **token
total**.

## A fórmula

`U_sim = N × c`, e a demanda dentro da janela é
`D = U_sim × R_h × tokens_por_requisição × W_h × (1 + F)` — com entrada
não-cacheada no caminho de API e token total no caminho de assinatura.
`L = max(ceil(D / C_janela), L_rajada)`, com a rajada conferida à parte, porque
quota por janela e limite por minuto são tetos diferentes e o segundo estoura
primeiro. **A unidade de `D` e a de `C_janela` têm de ser a mesma** — misturar as
duas é o erro silencioso mais provável aqui.

## Demanda medida

**Isto é um instantâneo, não uma constante.** O histórico do Claude Code é um
corpus vivo: cresce a cada sessão, e o mesmo script amanhã na mesma máquina dá
outro número sem que nenhum dos dois esteja errado. O que torna um número
publicado conferível é o corte — os arquivos de sessão são append-only, então
tudo que está antes de um instante passado parou de se mexer. Daí o `--until`:

```bash
./.venv/bin/python tools/measure_agent_usage.py --until 2026-09-13T00:00:00Z
```

`[FONTE: saída do comando acima, histórico de UMA máquina, corte em 2026-09-13T00:00:00Z]`
— 114 sessões, 6.648 turnos únicos: `T_in` mediana 4.178 e p90 8.227; `T_out`
mediana 706 e p90 1.361; `T_tot` mediana 88.353 e p90 303.214; `R_h` mediana 194
req/h e p90 343; pico de 13 sessões simultâneas. A saída completa, com os nomes
de campo do script, está na seção em inglês. Sem `--until` o script lê o
histórico de hoje — que é o que você quer ao dimensionar o seu próprio time.

Quatro ressalvas viajam junto, sempre:

1. **A deduplicação não é opcional.** Uma resposta da API é gravada em várias
   linhas `type: "assistant"`, repetindo o mesmo `message.id` e o mesmo `usage`.
   Contar linhas infla tudo em **2,16×** — 34.305 linhas de resposta contra
   15.905 ids distintos. Isso deixou de ser afirmação em prosa: o próprio script
   conta e imprime o fator nas últimas três linhas da saída.
2. **21,1× é razão entre duas medianas**, não a mediana das razões — serve para
   ordem de grandeza, não para contabilidade.
3. **A máquina medida roda orquestração com subagentes.** O pico de 13 sessões é
   paralelismo de um operador só. Trate `R_h ≈ 194 req/h` como **sessão de
   agente**, uma requisição a cada ~19 s, não como "um dev digitando". Rode o
   script no seu ambiente.
4. **É uma máquina, um operador, um jeito de trabalhar.** O corte torna o número
   *auditável*, não *geral*. As tabelas abaixo são exemplo resolvido do método,
   não tabela de consulta.

## Dimensionamento

`[FONTE: `./.venv/bin/python tools/sizing.py`, com as entradas medidas acima]` —
`W_h = 5 h` é publicado. Os outros dois parâmetros, não:

> **`c = 0,6` e folga de 30% são arbitrados.** Ninguém mediu isso aqui. `c` é a
> fração do time pedindo no mesmo instante, e a tabela da fórmula acima já diz
> que ele tem de ser medido — no seu time, contando sessões simultâneas, não
> lendo esta página. O `tools/sizing.py` imprime esse valor sob o rótulo
> `arbitrado` nas primeiras linhas da saída justamente para que ele nunca seja
> citado como achado. É o parâmetro que mais move o resultado: medir
> concorrência vale mais do que qualquer tabela desta página.

**Caminho de assinatura**, em token total, que é para o que o OmniRoute existe:

| Perfil | Devs | `U_sim` | Demanda numa janela de 5 h | Licenças |
| :--- | ---: | ---: | ---: | :--- |
| mediana | 3 | 1,8 | 202.146.118 tokens | `ceil(D / C_janela)` |
| mediana | 12 | 7,2 | 808.584.473 tokens | `ceil(D / C_janela)` |
| mediana | 40 | 24,0 | 2.695.281.576 tokens | `ceil(D / C_janela)` |
| p90 | 3 | 1,8 | 1.222.289.932 tokens | `ceil(D / C_janela)` |
| p90 | 12 | 7,2 | 4.889.159.730 tokens | `ceil(D / C_janela)` |
| p90 | 40 | 24,0 | 16.297.199.100 tokens | `ceil(D / C_janela)` |

A coluna da direita fica simbólica **porque nenhum fornecedor publica
`C_janela`**. É exatamente aí que método se diferencia de tabela inventada: o
método diz o que falta, em que unidade e como obter.

**Caminho de chave de API** — quatro das cinco conexões da instalação
inspecionada são chaves, não contas OAuth (o comando que mostra isso e a saída
dele estão na seção do subsistema de quota, mais abaixo). Aqui o teto é publicado
e a conta fecha, em entrada não-cacheada:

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

Um time de quarenta no perfil mediano **ainda cabe no tier Start**. Só o canto
extremo pede Build, e quem empurra é entrada por minuto (2,45 M contra 2,00 M),
não RPM. O teto de rajada raramente dói: contra os 1.000 RPM do Start sobram
132× para 3 devs, 33× para 12 e 9× para 40. E **`c` move mais o resultado que
`N`** — 40 devs a `c=0,4` e 12 a `c=1,0` caem no mesmo tier; medir concorrência
vale mais que contar cadeiras.

## O que este sincronizador te mostra sobre isso

**O sinal de saturação.** O OmniRoute grava a trava na coluna
`rate_limited_until` de `provider_connections`, ou como `rateLimitedUntil` dentro
da coluna JSON `data` em instalações migradas. O `get_all_connections` projeta as
duas numa chave só, `rateLimitedUntil` (`src/omni_rtksync/gateway.py`), e
`ConnectionRecord.rate_limit_active` a lê como **prazo, não bandeira**
(`src/omni_rtksync/models.py`): ela guarda o instante em que a janela do
provedor reabre, e tratar a presença do campo como "limitada" deixava a conexão
amarela para sempre depois do primeiro 429. Com o prazo no futuro, o
`health_status` vira `rate_limited` e a tela pinta o badge **Rate limit** na
coluna de saúde da tabela de conexões (chave `health.rate_limited` em `src/omni_rtksync/locales/pt.json`,
`HEALTH_PRESENTATION` em `src/omni_rtksync/render.py`). Onde essa coluna fica: [Dashboard](Dashboard.md).

**O contador que fecha o laço.** Vencido o prazo, o sincronizador limpa a trava e
registra `Trava de rate limit vencida removida`
(`OmniSyncEngine._sync_all_locked`, `src/omni_rtksync/cli.py`). Essas entradas se acumulam no modal de
**Logs** do agendador. Contá-las por conta por dia durante uma semana é a única
evidência que de fato fecha a conta: conta que trava todo dia está
subdimensionada, conta que nunca trava é folga que absorve mais gente. Todo o
resto desta página é projeção.

**O headcount.** Os cartões de métrica trazem **Contas OAuth** e **Chaves de
API** (chaves `metric.oauth_accounts` e `metric.api_keys` em `src/omni_rtksync/locales/pt.json`). O primeiro é o `L` da seção de
termos de uso; o segundo é o caminho dimensionado por tier.

**A alavanca mais barata.** **Combos registrados** e a seção **Combos de
resiliência** listam cada combo e sua cascata de modelos, lidos da tabela
`combos` do OmniRoute como `name`, `kind` e `models`
(`get_all_combos` em `src/omni_rtksync/gateway.py`). A quota pode se esgotar **por família
de modelo** com a conta seguindo saudável: durante um bloqueio do Antigravity,
todos os modelos da família Gemini devolveram 503 enquanto os Claude e os de
peso aberto da mesma conta continuaram respondendo `[FONTE:
https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L834-L870]`.
Um combo de fallback que atravessa famílias multiplica a capacidade efetiva
**sem comprar licença**, e é a única alavanca aqui que não esbarra no limite de
termos de uso. A instalação inspecionada tinha **0 combos** registrados — o
comando de contagem e a saída completa estão na seção do subsistema de quota.

**Automação.** O `POST /api/test-gateway` devolve `connectionsCount` e `combosCount`
(`handle_test_gateway` em `src/omni_rtksync/web.py`), e `omnirtksync --status --db-path
~/.omniroute/data/storage.sqlite` imprime o mesmo inventário. O produto tenta
cinco caminhos, nesta ordem, e fica com o primeiro que existir:
`/app/data/storage.sqlite`, `/app/data/data.sqlite`,
`~/.omniroute/data/storage.sqlite`, `~/.omniroute/storage.sqlite`,
`~/.omniroute/data.sqlite`
`[FONTE: src/omni_rtksync/config.py, Settings.from_env]`. Ou seja, o `data/` do meio não é
exigido — ele só vem antes. Escreva o caminho que a sua instalação realmente
tem: num contêiner é o primeiro, numa instalação local costuma ser o terceiro.

**O que o painel não mostra, e não vai fingir que mostra:** contagem de tokens,
percentual de quota consumida, janela restante ou `max_concurrent`. O
sincronizador lê saúde de credencial; não é produto de medição.

**Uma lacuna, registrada:** `provider_connections` tem também
`backoff_level INTEGER DEFAULT 0` `[FONTE: schema lido de
diegosouzapw/omniroute:latest em execução, 2026-09-12]`. O sincronizador limpa
`rate_limited_until` quando o prazo vence (`update_connection_health` em `src/omni_rtksync/gateway.py`)
mas **nunca zera `backoff_level`**. O irmão 9RTKSync zera o equivalente ao limpar a trava `[FONTE:
9RTKSync/src/nine_rtksync/normalizer.py, normalize_connection_data — `data["backoffLevel"] = 0`]`. Se o
OmniRoute decai o nível sozinho não foi verificado. Fica anotado porque um nível de backoff
velho faria uma conta parecer mais saturada do que está.

## O lugar com o formato de `C_janela` — existe, e está parcialmente preenchido

O schema do OmniRoute traz um subsistema de quota inteiro — e schema, ao
contrário de contagem de linha, é propriedade durável: vem da imagem, não do
tráfego, e sai de um comando só (`SELECT sql FROM sqlite_master`, na seção em
inglês). O centro dele é
`provider_quota_state(connection_id, model)` com `tokens_used`, `token_limit`,
`window_start` e `window_reset`: é o `C_janela` em forma de banco, e na
granularidade que a observação do Antigravity diz ser a necessária — por família
de modelo, não por conta. Ao lado ficam `quota_snapshots` (`window_key`,
`remaining_percentage`, `is_exhausted`, `next_reset_at`, `window_duration_ms`,
`raw_data`), `provider_plans` (`dimensions_json`, `source` restrito a `auto` ou
`manual`) e `quota_pools` com `quota_pool_connections`. Repare no `window_key`:
ele é a dimensão por modelo do próprio `quota_snapshots`.

**Contar exige dois comandos, e o segundo é fácil de errar.** O contêiner não tem
`sqlite3`, e o banco roda em modo WAL — um `docker cp` só do `storage.sqlite` lê
arquivo defasado e subconta o que ainda está no log de escrita (medido numa cópia
só, lida duas vezes: 188 `call_logs` sem o `-wal` ao lado, 209 com ele — 21
linhas, 10% da tabela, invisíveis ao comando mais curto, e sem erro nenhum na
tela). Os comandos com o `-wal`
junto, e a saída completa, estão na seção em inglês. O resultado, no instante
2026-09-13T02:20:53Z: `provider_quota_state` 0, `provider_plans` 0, `quota_pools`
0, `daily_usage_summary` 0, `combos` 0, `usage_history` 8, `provider_connections`
5, `call_logs` 209 — e **`quota_snapshots` com 48 linhas**.

**Leia isso como instante, não como propriedade.** `call_logs` e `quota_snapshots` sobem conforme
passa tráfego: rode o comando duas vezes, com alguns minutos de intervalo, e as contagens diferem.
Os zeros são a parte durável, e os 48 snapshots são a parte interessante.

Então o achado honesto é o oposto de "vazio": **o OmniRoute preenche
`quota_snapshots` sozinho, por chave de janela, na conexão OAuth — e só nela.**
São 16 `window_key` distintos numa conta só, misturando nomes de modelo
(`claude-sonnet-4-6`, `gemini-3.1-pro-high`, `gpt-oss-120b-medium`) e chaves
agregadas (`claude_gpt_weekly`), mais duas (`chat_20706`, `chat_23310`) que
parecem contadores por conversa e não se encaixam em nenhuma das descrições. As
quatro conexões por chave de API não têm
nenhum. É a dimensão por modelo, populada, sem ninguém ter declarado plano em
`provider_plans` antes.

**E mesmo assim não é o `C_janela`.** Todas as 48 linhas trazem
`remaining_percentage = 100.0`, `is_exhausted = 0`, com `window_duration_ms` e
`raw_data` NULL — conta que ninguém trabalhou o bastante para arranhar. Mais
importante que o número vazio é a **unidade**: porcentagem é `1 − p`, a fração
consumida. É o lado esquerdo do procedimento de calibração do fim desta página,
não a resposta dele. Para ter `C_janela` em tokens, ainda é preciso casar essa
porcentagem com o que você de fato trafegou na mesma janela. O que o OmniRoute dá
de graça é o `p` — lido por máquina, por modelo, em vez de estimado a olho numa
barra de progresso. É um atalho real, e vale exatamente isso.

O `provider_quota_state`, que é quem carrega o `token_limit` — o número absoluto
—, continua em 0. Se o OmniRoute chega a escrever ali, e a partir de qual
resposta do provedor, não foi verificado. Este
sincronizador não lê nenhuma dessas tabelas: `git grep -n
'quota_snapshots\|provider_quota_state' -- src/` não devolve nada.

Vale a mesma ressalva para `max_concurrent` e `rate_limit_protection`, que são
onde o `c` seria materializado por conta: `max_concurrent` NULL nas cinco
conexões e `rate_limit_protection` em 0 nas cinco, pelo mesmo comando, no mesmo
instante. O botão existe e ninguém girou.

**Sobre granularidade:** o 9Router guarda travas por família como chaves
`modelLock_*` dentro do JSON da conexão. **No OmniRoute não existe `modelLock_*`.**
Aqui a *trava* é um prazo único para a conexão inteira. A granularidade por
modelo continua existindo: ela vive em `quota_snapshots.window_key`, que está preenchido, e
viveria em `provider_quota_state.model`, que não está.

## Meça a demanda aqui, não só no laptop do dev

O script lê o histórico de uma máquina. O OmniRoute tem algo melhor para um
time, porque é por conta: `usage_history` registra cada chamada que passou pelo
gateway com exatamente a separação de tokens que a fórmula pede.

```bash
# Instalação local; em contêiner, copie antes com o `-wal` junto, como na seção
# do subsistema de quota -- sem ele a contagem sai menor do que é.
sqlite3 -header -column ~/.omniroute/data/storage.sqlite "
SELECT provider,
       count(*)                                  AS requisicoes,
       sum(tokens_input + tokens_cache_creation) AS entrada_que_conta,
       sum(tokens_cache_read)                    AS leitura_de_cache,
       sum(tokens_output)                        AS saida,
       min(timestamp)                            AS de,
       max(timestamp)                            AS ate
FROM usage_history GROUP BY provider ORDER BY requisicoes DESC;"
```

A saída real contra o banco vivo está na seção em inglês: quatro provedores,
oito requisições. **São oito linhas de teste de fumaça, não carga de trabalho** —
a forma da consulta está provada, o volume não prova nada. No mapeamento:
`T_in = tokens_input + tokens_cache_creation`,
`T_tot = T_in + tokens_cache_read`, `T_out = tokens_output`, e `R_h` sai de
agrupar por `strftime('%Y-%m-%dT%H', timestamp)` junto com `connection_id`.

Dois limites: a tabela só enxerga o que passou **pelo** gateway — um dev
apontando o Claude Code direto para a assinatura dele é invisível — e
`call_logs` é a fonte melhor quando você precisa separar sucesso de 429, porque
guarda a linha por requisição com `status` e `connection_id`.

## O limite que não é capacidade

Tudo acima dimensiona **capacidade técnica**. Nada disso autoriza compartilhar
assinatura, e o texto do fornecedor é explícito `[FONTE:
https://code.claude.com/docs/en/legal-and-compliance — lido em 2026-09-12]`: os
limites anunciados de Pro e Max pressupõem *"ordinary, individual usage"*; a
autenticação OAuth é *"intended exclusively for purchasers"* dos planos; a
Anthropic não permite *"route requests through Free, Pro, or Max plan
credentials on behalf of their users"*; e *"Customers may not pay for, resell, or
intermediate Claude usage on their end users' behalf. Each end user must
authenticate with their own Anthropic API key, Claude subscription plan
credentials, or 3P inference provider credential."*

Isso fecha a pergunta original com uma resposta que **não depende de medir nada**:

> **Para Claude Pro/Max, `L = N`.** Doze devs, doze assinaturas, cada uma
> comprada e autenticada pelo seu titular. O gateway não reduz esse número. Ele
> serve para roteamento, fallback entre famílias, renovação de credencial e
> observabilidade sobre contas que **já são individuais** — e é exatamente aí que
> paga o próprio custo.

O dimensionamento por tier se aplica integralmente ao **caminho de API** — chave
da organização, cobrada ao titular, distribuída internamente. O mesmo documento
ressalva isso como permitido: *"This does not restrict how customers provision
and manage their own API keys … for use by the customer's own authorized
users."*

Para **Google AI Pro / Antigravity** e para os planos da **OpenAI**, os termos
equivalentes não foram lidos. Não presuma simetria
entre fornecedores.

Uma consequência operacional, porque é o formato natural de um gateway com todas
as contas cadastradas: várias sessões na mesma conta não incomodam; o que chama
atenção é o inverso, várias contas saindo pelo mesmo endereço. O OmniRoute modela
o remédio como vínculo de saída por conta, e um pool inativo ou sem endereço cai
em silêncio para o endereço do host — é disso que trata
[Egress and Multi-Session](Egress-And-Multi-Session-pt-BR.md), e
[Egress Testing](Egress-Testing-pt-BR.md) é a bancada que prova por onde o tráfego sai de
verdade.

## Renovação de credencial não é quota

Dois relógios diferentes; confundi-los produz o diagnóstico errado.

| | Validade da credencial | Quota |
| :--- | :--- | :--- |
| Duração | 3.599 s ≈ 1 h, lido da conexão | 5 h / semanal; 2 h por família, observado |
| Sintoma | 401, desconexão "espontânea" | 429 / 503 |
| Campo | `expires_at` | `rate_limited_until` |
| Quem resolve | renovação automática — o que este sincronizador faz | esperar a janela, ou mais uma assinatura |
| Escala com o time? | **Não** | **Sim** |

A hora da primeira coluna não é folclore: o gateway guarda a validade que o
provedor entregou, e na conexão OAuth daqui ela vem como `expires_in = 3599`
`[FONTE: `SELECT provider, auth_type, expires_in FROM provider_connections WHERE auth_type='oauth'`, 2026-09-13T02:20:53Z]`.
É **uma** conexão de **um** provedor: leia como "esta credencial dura uma hora",
não como "token OAuth dura uma hora".

O "desconecta sozinho depois de uma hora" é **formato de gravação**, não falta de
cota: `expires_at` é coluna TEXT lida com `new Date(...)`, e um epoch numérico
gravado como texto vira data inválida, o gateway conclui que a conexão não tem
expiração conhecida e para de renovar preventivamente. O sincronizador grava
ISO-8601, o formato nativo do próprio gateway
(`update_connection` em `src/omni_rtksync/gateway.py`). **Nenhum dos dois relógios entra na
fórmula.** O [Upstream Fixes](Upstream-Fixes.md) conta o lado do gateway nesse bug
de parsing.

## Para reproduzir

Os dois scripts estão versionados aqui, porque número sem script que o reproduza
vira, com o tempo, número inventado. Confira antes de confiar na página: o
`git ls-files tools/` tem de listar os dois.

`tools/measure_agent_usage.py` produz o perfil de demanda — lê **apenas** os
campos numéricos de `usage`, o `message.id` e o `timestamp`, sem tocar em
conteúdo de conversa, deduplica por `message.id` e imprime o fator de inflação
que a deduplicação remove. O `--until ISO` congela o corpus num instante passado,
e é isso que torna um número publicado conferível. `tools/sizing.py` resolve as
tabelas acima e rotula cada entrada como `medido`, `publicado` ou `arbitrado` nas
primeiras linhas da saída, com o comando exato da medição: a cadeia da medição
até a tabela é para ser percorrida de trás para frente. Troque as constantes
pelas suas e recalcule.

Os números desta página vêm de três lugares diferentes, e a diferença é o ponto
inteiro: **publicado** (página do fornecedor, com URL e data — cite, não faça
média), **medido** (script deste repositório, com o comando — reproduzível
*naquele* corpus, *naquele* corte) e **arbitrado** (escolha de operação, como `c`
e a folga — exemplo resolvido, meça o seu). O que não couber em nenhum dos três
não entra na página.

Para achar `C_janela` de uma assinatura, o único lugar onde ela aparece é
**Settings → Usage**, com as barras da janela de 5 h e da semanal: espere o
reset, trabalhe uma jornada típica dentro da janela, leia a fração `p` consumida
na barra, rode o script restrito ao período somando o token **total** trafegado
(`D_medido`) e faça `C_janela ≈ D_medido / p`. É medição com procedimento
declarado, não palpite — e vale para *aquele* plano, *aquele* modelo e *aquele*
nível de esforço.

Por fim, ao conferir o que foi injetado numa stack, rode sempre
`docker compose --no-interpolate config`. Sem a flag o comando despeja os
segredos do ambiente direto no seu terminal.
