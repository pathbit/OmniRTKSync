# Licensing and capacity: how many subscriptions for how many developers

English | [Português (Brasil)](Licensing-And-Capacity-pt-BR.md) | [Español](Licensing-And-Capacity-es.md)

The question always arrives as arithmetic. *We are twelve developers — how many
Max plans do we buy?* It sounds like a division, and it is. The trouble is that
**the divisor is not published by anybody**.

Not one of the consumer subscriptions involved here states the absolute capacity
of a single seat. What they publish is a relative multiplier and a reset window.
So a table saying "1 licence covers 4 developers" could only be produced by
inventing the number nobody discloses — and the invented number would be
repeated for years by people who had no way to check it.

This page does the three things that can honestly be done instead:

1. it gives the **formula**, with every variable named;
2. it fills in the **demand** side with numbers that were actually measured;
3. it gives the **command** that finds the missing divisor in *your* install —
   and, for this gateway, it shows where OmniRoute keeps a slot shaped exactly
   like it.

For the routing, credential and egress side of the same accounts, see
[Architecture](Architecture.md), [Authentication](Authentication.md) and
[Egress and Multi-Session](Egress-And-Multi-Session.md).

---

## What the vendors publish, and what they withhold

| Vendor | What is published | Absolute number? |
| :--- | :--- | :--- |
| Anthropic Pro/Max | "Your session-based usage limit will reset every five hours." · "Max 5x provides five times more usage per session than the Pro plan." · "Max 20x provides 20 times more usage per session than the Pro plan." · "Max plans also have a weekly usage limit that applies across all models." | **No.** Multiplier and window only. |
| Anthropic (limits page) | "Your usage is affected by several factors, including the length and complexity of your conversations, the features you use, which Claude model you're chatting with, and the effort level you've selected." | **No.** |
| OpenAI Codex | "Local messages and cloud chats share your plan's usage allowance. Weekly limits may also apply." · a "rolling five-hour period" · per-plan bands (Plus 10–100 / 25–200 / 250–2,000 messages depending on model) | **No** — the page itself says: "These estimates are not fixed message limits; check your usage dashboard for current limits and reset times." |
| Google Gemini API | "Rate limits depend on a variety of factors (such as your usage tier) and can be viewed in Google AI Studio." | **No.** Defers to the console. |
| Google Gemini Code Assist | Standard: **1,500** requests **per user per day** · Enterprise: **2,000** requests **per user per day** · **2** requests per second **per user** | **Yes — and per user.** |

`[SOURCE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — read on 2026-09-12]`
`[SOURCE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — read on 2026-09-12]`
`[SOURCE: https://learn.chatgpt.com/docs/pricing — read on 2026-09-12]`
`[SOURCE: https://ai.google.dev/gemini-api/docs/rate-limits — read on 2026-09-12]`
`[SOURCE: https://docs.cloud.google.com/gemini/docs/quotas — read on 2026-09-12]`

The same Google page also lists "6000 requests per day for code generation and
completion" and "960 requests per day for chat and visualization in Cloud
Assist" **with no plan breakdown** — and the second is attributed to *Cloud*
Assist, not *Code* Assist. Quote them with that exact label or not at all.

**The Code Assist row is the instructive one.** The one time a vendor does print
a number, it comes stamped *per user*. There is no pot of 1,500 requests that
twelve developers share; there are twelve pots of 1,500. That is not a wording
detail — it is the shape of the whole answer, and the terms-of-use section below
arrives at the same shape from a completely different direction.

---

## The one place the number does exist: the API

`[SOURCE: https://platform.claude.com/docs/en/api/rate-limits — read on 2026-09-12]`

| Tier | RPM (Opus 5 / Sonnet 5) | Input tokens/min | Output tokens/min | Monthly spend cap |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1,000 | 2,000,000 | 400,000 | US$ 500 |
| Build | 5,000 | 5,000,000 | 1,000,000 | US$ 1,000 |
| Scale | 10,000 | 10,000,000 | 2,000,000 | US$ 200,000 |

Two warnings from the same page matter to a team that switches on all at once:

> "New organizations and organizations with limited usage history may start in
> the **Evaluation tier, with limits below the standard limits** shown on this
> page."

> "You might also encounter 429 errors because of **acceleration limits** on the
> API if your organization has a sharp increase in usage."

Twelve developers onboarding on the same morning trip both. The tier computed
below is the steady-state tier, not the first-day tier.

And the detail that changes the arithmetic by an order of magnitude:

> "**For most Claude models, only uncached input tokens count toward your ITPM
> rate limits.**"

So `input_tokens` counts, `cache_creation_input_tokens` counts, and
`cache_read_input_tokens` does **not**. In the measured history below, **98.3% of
all tokens moved are cache reads**, and the ratio between median total input and
median counting input is **21.1×**. Sizing the API path by summing cache reads
buys roughly twenty times more capacity than the workload needs.

**Watch the scope of that rule.** It is stated on the **API** rate-limit page.
Nothing read here says the five-hour meter on a Pro/Max subscription ignores
cache reads. That is why the API table below uses uncached input and the
subscription table uses **total** tokens — and why what a subscription actually
counts stays an open measurement.

---

## The formula

| Symbol | Name | Unit | Where it comes from |
| :--- | :--- | :--- | :--- |
| `N` | developers on the team | people | headcount |
| `c` | concurrency factor | 0–1 | measure it — the fraction of `N` requesting at the same moment |
| `U_sim` | simultaneous active users | sessions | `U_sim = N × c` |
| `R_h` | requests per hour per active session | req/h | measured below |
| `T_in` | **uncached** input tokens per request | tokens | measured below — API path only |
| `T_tot` | **total** input tokens per request | tokens | measured below — subscription path |
| `T_out` | output tokens per request | tokens | measured below |
| `W_h` | quota reset window | hours | published: 5 h (Anthropic, Codex). The two-hour per-family reset observed on Antigravity is **a log observation**, not a published window `[SOURCE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L839]` |
| `F` | slack | dimensionless | an operations decision; 0.30 in every table here |
| `C_window` | capacity of **one** licence inside `W_h` | tokens or requests | **not published** — measure it, see below |

```
U_sim   = N × c

# API path — the ceiling ignores cache reads
D_api   = U_sim × R_h × T_in × W_h × (1 + F)

# subscription path — what the meter counts is unknown, so use the total
D_sub   = U_sim × R_h × (T_tot + T_out) × W_h × (1 + F)

L       = max( ceil(D / C_window) , L_burst )
```

Burst is checked separately, because a per-window quota and a per-minute cap
are different caps and the second one blows first:

```
RPM_required   = U_sim × R_h / 60 × (1 + F)
input_per_min  = RPM_required × T_in
output_per_min = RPM_required × T_out
L_burst        = max over the three of ceil(required / licence ceiling)
```

**The unit of `D` and the unit of `C_window` have to match.** If you calibrated
`C_window` against a subscription's usage bar, it came out in total tokens, so
`D` has to be `D_sub`. Mixing the two is the most likely silent error in this
whole method.

---

## Measured demand

**This block is a snapshot, not a constant.** Claude Code history is a living
corpus: it grows with every session, so the same script run tomorrow on the same
machine returns different numbers, and neither run is wrong. What makes a
published number checkable is the cut — session files are append-only, so
everything before a past instant stops moving. Hence `--until`, and hence the
full command:

```bash
./.venv/bin/python tools/measure_agent_usage.py --until 2026-09-13T00:00:00Z
```

`[SOURCE: output of the command above, history of ONE machine, cut at 2026-09-13T00:00:00Z]`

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

Run it **without** `--until` and you get today's history instead — larger, and
the right thing to use when you are sizing your own team. Run it with the cut
above **on the machine measured** and you get exactly the block printed here,
twice in a row. On your machine you get your own numbers, which is the point.

Four caveats have to travel with those numbers, always:

1. **Deduplication is not optional.** One API response is written to several
   `type: "assistant"` lines — the text and each tool block — repeating the same
   `message.id` and the same `usage` object. Counting lines inflates everything
   by **2.16×** — 34,305 response lines against 15,905 distinct ids, the last
   three lines of the output above. That factor is no longer a claim in prose:
   the script counts it and prints it. Any consumption figure derived from Claude
   Code history without deduplicating by `message.id` is wrong by roughly two.
2. **21.1× is a ratio of two medians**, not the median of the ratios. It is good
   for an order of magnitude, not for accounting.
3. **The machine measured runs orchestration with subagents.** The peak of 13
   simultaneous sessions is one operator's parallelism, not a team's
   concurrency. Treat `R_h ≈ 194 req/h` as an **agent session** — one request
   every ~19 s — not as "a developer typing". Interactive CLI use without
   subagents measures lower. Run the script on your own machine.
4. **It is one machine, one operator, one working style.** The cut makes the
   number *auditable*; it does not make it *general*. Nothing here says your
   history looks like this one — which is why every table below is a worked
   example of the method, not a lookup table.

---

## Sizing: subscription path

This is the path OmniRoute is built for — it multiplexes **subscription
credentials**, one connection per account. Unit: **total tokens**, cache reads
included, per the rule above. `W_h = 5 h` is published; the other two inputs are
not measurements and are not dressed as such:

> **`c = 0.6` and slack 30% are chosen.** Nobody measured them here. `c` is
> the fraction of the team requesting at the same instant, and the formula table
> above says plainly that it has to be measured — on your own team, by counting
> concurrent sessions, not by reading this page. It is printed at the top of
> `tools/sizing.py`'s output under the label `chosen` precisely so it never
> gets quoted as a finding. The point "`c` moves the answer more than `N` does"
> below is the reason to care: this is the single input that most deserves your
> own measurement.

`[SOURCE: `./.venv/bin/python tools/sizing.py`, with the inputs measured above and c and headroom set by choice]`

| Profile | Developers | `U_sim` | Demand in one 5 h window | Licences |
| :--- | ---: | ---: | ---: | :--- |
| median | 3 | 1.8 | 202,146,118 tokens | `ceil(D / C_window)` |
| median | 12 | 7.2 | 808,584,473 tokens | `ceil(D / C_window)` |
| median | 40 | 24.0 | 2,695,281,576 tokens | `ceil(D / C_window)` |
| p90 | 3 | 1.8 | 1,222,289,932 tokens | `ceil(D / C_window)` |
| p90 | 12 | 7.2 | 4,889,159,730 tokens | `ceil(D / C_window)` |
| p90 | 40 | 24.0 | 16,297,199,100 tokens | `ceil(D / C_window)` |

The right column stays symbolic **because no vendor publishes `C_window`**. Fill
it in with your own measurement and the division closes in one line. This is
exactly where a method differs from an invented table: the method says what is
missing, in which unit, and how to obtain it.

## Sizing: API-key path

OmniRoute also holds plain API keys — four of the five connections in the
install inspected here are keys, not OAuth accounts (the query and its output are
both in the quota-subsystem section below). For those the cap **is**
published, so the table
resolves. Unit: **uncached input tokens**. Slack 30%, `c` chosen as above and
varied on purpose to show how much it moves.

| Profile | Developers | `c` | `U_sim` | RPM | Input/min | Output/min | Minimum tier |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| median | 3 | 0.6 | 1.8 | 8 | 31,611 | 5,342 | Start |
| median | 12 | 0.6 | 7.2 | 30 | 126,443 | 21,366 | Start |
| median | 12 | 1.0 | 12.0 | 50 | 210,738 | 35,611 | Start |
| median | 40 | 0.4 | 16.0 | 67 | 280,984 | 47,481 | Start |
| median | 40 | 0.6 | 24.0 | 101 | 421,477 | 71,221 | Start |
| median | 40 | 1.0 | 40.0 | 168 | 702,461 | 118,702 | Start |
| p90 | 3 | 0.6 | 1.8 | 13 | 110,053 | 18,206 | Start |
| p90 | 12 | 0.6 | 7.2 | 54 | 440,210 | 72,824 | Start |
| p90 | 40 | 0.6 | 24.0 | 178 | 1,467,368 | 242,748 | Start |
| p90 | 40 | 1.0 | 40.0 | 297 | 2,445,613 | 404,580 | **Build** |

Three things to read out of it:

- **A forty-person team on the median profile still fits inside the Start tier.**
  Only the extreme corner — forty developers, all concurrent, on the p90 profile
  — needs Build, and what pushes it there is input tokens per minute (2.45 M
  against 2.00 M), not requests per minute.
- **The burst cap is rarely what hurts.** Against Start's 1,000 RPM, three
  developers at `c = 0.6` need 8 RPM (132× slack), twelve need 30 (33×), forty
  need 101 (9×).
- **`c` moves the answer more than `N` does.** Forty developers at `c = 0.4` and
  twelve at `c = 1.0` land in the same tier. Measuring concurrency is worth more
  than counting chairs.

---

## What this synchronizer shows you about it

The capacity question reaches the dashboard through exactly one chain, and it is
worth naming each link, because the field names differ at every step.

**The saturation signal.** OmniRoute stores the hold as a column,
`rate_limited_until TEXT` on `provider_connections` — or as `rateLimitedUntil`
inside the JSON `data` column on installs migrated from the single-column schema.
`get_all_connections` projects both onto one key, `rateLimitedUntil`
(`src/omni_rtksync/gateway.py`). `ConnectionRecord.rate_limit_active`
reads it as **a deadline, not a flag** (`src/omni_rtksync/models.py`) — it
holds the instant the provider's window reopens, so treating the field's mere
presence as "limited" left a connection yellow forever after its first 429.
When the deadline is still in the future, `health_status` returns
`rate_limited`, which the dashboard paints as the **Rate limited** badge in the
health column of the connections table (key `health.rate_limited` in `src/omni_rtksync/locales/en.json`,
`HEALTH_PRESENTATION` in `src/omni_rtksync/render.py`). See [Dashboard](Dashboard.md) for where that
column sits.

**The counter that closes the loop.** When the deadline passes, the sync clears
the hold and records the action as `Expired rate-limit lock removed`
(`OmniSyncEngine._sync_all_locked`, `src/omni_rtksync/cli.py`). Those entries accumulate in the scheduler
**Logs** modal, one per cycle. Counting them per account per day for a week is
the only evidence that actually settles whether `L` was right: an account that
gets held every day is undersized; an account that never gets held is slack you
can put more people on. Everything before this section is projection.

**The headcount.** The metric cards carry **OAuth accounts** and **API keys**
(keys `metric.oauth_accounts` and `metric.api_keys` in `src/omni_rtksync/locales/en.json`). The first is the `L` of the terms-of-use
section below — accounts with their own account holder. The second is the
API-key path, which is sized by tier rather than by seat.

**The cheapest lever.** **Registered combos** and the **Resilience combos**
section list each combo and its model cascade, read from OmniRoute's `combos`
table as `name`, `kind` and `models`
(`get_all_combos` in `src/omni_rtksync/gateway.py`). This matters more than it looks:
quota can be exhausted **per model family** while the account itself stays
healthy. During an Antigravity block, every Gemini-family model returned 503
while Claude and the open-weight models on the same account kept answering
`[SOURCE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L834-L870]`.
A fallback combo that crosses families therefore multiplies effective capacity
**without buying a licence** — and it is the only lever here that does not run
into the terms-of-use limit below. The install inspected had **0 combos**
registered — the count command and its full output are in the quota-subsystem
section below.

**Automation.** `POST /api/test-gateway` returns `connectionsCount` and `combosCount`
(`handle_test_gateway` in `src/omni_rtksync/web.py`), and the command line prints the same
inventory:

```bash
omnirtksync --status --db-path ~/.omniroute/data/storage.sqlite
```

The product tries five paths, in this order, and takes the first that exists:
`/app/data/storage.sqlite`, `/app/data/data.sqlite`,
`~/.omniroute/data/storage.sqlite`, `~/.omniroute/storage.sqlite`,
`~/.omniroute/data.sqlite`
`[SOURCE: src/omni_rtksync/config.py, Settings.from_env]`. So the `data/` segment is not
required — it simply comes first. Write the path your install actually has; on
a container install that is the first, on a local one usually the third.

**What the dashboard does not show, and will not pretend to:** token counts, a
percentage of quota consumed, the remaining window, or `max_concurrent`. The
synchronizer reads credential health; it is not a metering product.

### One gap worth naming

`provider_connections` also carries `backoff_level INTEGER DEFAULT 0`
`[SOURCE: schema read from a running diegosouzapw/omniroute:latest, 2026-09-12]`.
The sync clears `rate_limited_until` when the deadline passes
(`update_connection_health` in `src/omni_rtksync/gateway.py`) but **never resets `backoff_level`**.
The sibling project
9RTKSync does zero its equivalent when it clears the hold
`[SOURCE: 9RTKSync/src/nine_rtksync/normalizer.py, normalize_connection_data — `data["backoffLevel"] = 0`]`.
Whether OmniRoute decays the level on its own was not checked. It is recorded here because a
stale backoff level would make an account look more saturated than it is, which
is precisely the kind of error this page exists to avoid.

---

## The slot shaped like `C_window` — present, and partly filled

This is the genuinely interesting find about OmniRoute, and it needs to be
stated without overclaiming.

The shipped schema contains a full quota subsystem. Schema, unlike a row count,
is a durable property — it comes from the image, not from the traffic — and it is
one command away `[SOURCE: `sqlite3 /tmp/omniroute.sqlite "SELECT sql FROM
sqlite_master WHERE name='provider_quota_state';"` against `diegosouzapw/omniroute:latest`, 2026-09-13]`:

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

`token_limit` per connection *per model*, with the window boundaries next to it,
is `C_window` in database form — and at the granularity the Antigravity
observation says it needs, which is per model family rather than per account.
Alongside it sit `quota_snapshots` (`window_key`, `remaining_percentage`,
`is_exhausted`, `next_reset_at`, `window_duration_ms`, `raw_data`),
`provider_plans` (`dimensions_json`, `source` constrained to `auto` or `manual`),
and `quota_pools` with `quota_pool_connections`. Note `window_key`: it is
`quota_snapshots`' own per-model dimension, and it matters below.

**Counting them takes two commands, and the second one is the one that is easy
to get wrong.** The container ships no `sqlite3`, and the database runs in WAL
mode — so a `docker cp` of `storage.sqlite` alone reads a stale file and
undercounts whatever is still in the write-ahead log. Measured on one single
copy, read twice: **188 `call_logs` without the `-wal` beside it, 209 with it**.
Twenty-one rows, 10% of the table, invisible to the shorter command — and
silently, since nothing errors. Copy the `-wal` with it:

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

`[SOURCE: output of the command above against a running `diegosouzapw/omniroute:latest`, at 2026-09-13T02:20:53Z]`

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

**Read that table as an instant, not as a property.** `call_logs` and `quota_snapshots` climb as
traffic goes through: run the command twice, some minutes apart, and the counts differ. The zeros
are the durable part, and the 48 snapshots are the interesting one:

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

**OmniRoute fills `quota_snapshots` by itself, per window key, on the OAuth
connection — and only there.** Sixteen distinct `window_key` values on one
account: model names (`claude-sonnet-4-6`, `gemini-3.1-pro-high`,
`gpt-oss-120b-medium`) next to aggregate keys (`claude_gpt_weekly`), plus two
(`chat_20706`, `chat_23310`) that look like per-conversation counters and fit
neither description. The four
API-key connections have none. That is the per-model dimension, populated,
without anybody declaring a plan in `provider_plans` first.

**And it still is not `C_window`.** Every one of the 48 rows reads
`remaining_percentage = 100.0`, `is_exhausted = 0`, with `window_duration_ms` and
`raw_data` NULL throughout — an account nobody has worked hard enough to dent.
More important than the emptiness of the numbers is their *unit*: a percentage is
`1 − p`, the consumed fraction. It is the left-hand side of the calibration
procedure at the end of this page, not its answer. To get `C_window` in tokens
you still have to pair that percentage with the tokens you actually moved in the
same window. What OmniRoute gives you for free is the `p` — read by machine, per
model, instead of eyeballed off a progress bar. That is a real shortcut, and it
is worth exactly that much.

`provider_quota_state` — the table that carries `token_limit`, the absolute
number — is still at 0. Whether OmniRoute ever writes it, and from which upstream
response, was not checked.
This synchronizer reads none of these tables: `git grep -n
'quota_snapshots\|provider_quota_state' -- src/` returns nothing.

The same reservation applies to the per-connection knobs
`max_concurrent INTEGER` and `rate_limit_protection INTEGER DEFAULT 0`, which
are where `c` would be materialised per account:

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

`[SOURCE: output of the command above, same instant 2026-09-13T02:20:53Z]` — one OAuth
account against four API keys, `max_concurrent` NULL on all five,
`rate_limit_protection` 0 on all five. The knob exists and nobody turned it.

A note on granularity, since the sibling documentation reads differently: 9Router
keeps per-family holds as `modelLock_*` keys inside the connection JSON. **There
is no `modelLock_*` in OmniRoute.** Here the *hold* is one deadline for the whole
connection (`rate_limited_until`). Per-model granularity still exists: it lives
in `quota_snapshots.window_key`, which is populated, and would live in
`provider_quota_state.model`, which is not.

---

## Measure demand here, not only on the developer's laptop

The script above reads Claude Code history on one machine. OmniRoute has
something better for a team, because it is per account: `usage_history` records
every call that went through the gateway with the exact token split the formula
needs `[SOURCE: schema read from a running diegosouzapw/omniroute:latest, 2026-09-12]`.

```bash
# Native install. For a container, copy the database first, as above
# (with the `-wal` file, or the count comes out short).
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

Run against the live database, it answers:

```
provider    requests     billed_input       cache_read        output first_call                last_call
----------  -----------  -----------------  ----------------  -----  ------------------------  ------------------------
gemini      4            18                 0                 237    2026-09-12T22:47:04.218Z  2026-09-12T22:54:42.006Z
mistral     2            18                 0                 4      2026-09-12T22:47:03.788Z  2026-09-12T22:54:39.507Z
groq        1            18                 0                 2      2026-09-12T22:47:42.194Z  2026-09-12T22:47:42.194Z
openrouter  1            36                 0                 12     2026-09-12T22:48:00.963Z  2026-09-12T22:48:00.963Z
```

**That is eight rows from smoke tests, not a workload.** The query shape is
proven; the volume proves nothing. Mapped onto the formula:
`T_in = tokens_input + tokens_cache_creation`, `T_tot = T_in + tokens_cache_read`,
`T_out = tokens_output`, and `R_h` comes from grouping by
`strftime('%Y-%m-%dT%H', timestamp)` together with `connection_id`.

Two limits on this source. It only sees traffic that went **through** the
gateway — a developer pointing Claude Code straight at their own subscription is
invisible to it. And `usage_history` competes with `call_logs` for the same
facts; `call_logs` carries the per-request row with `connection_id`, `status`
and the same token columns, which is the better source when you need to separate
successes from 429s.

---

## The limit that is not capacity

Everything above sizes **technical capacity**. None of it authorises sharing a
subscription, and the vendor text is explicit
`[SOURCE: https://code.claude.com/docs/en/legal-and-compliance — read on 2026-09-12]`:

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

That closes the original question with an answer that **does not depend on
measuring anything**:

> **For Claude Pro/Max, `L = N`.** Twelve developers, twelve subscriptions, each
> bought and authenticated by its own holder. The gateway does not reduce that
> number. It exists for routing, cross-family fallback, credential renewal and
> observability over accounts that are **already individual** — and that is
> exactly where it pays for itself.

The API-key sizing applies in full to the **API path** — an organisation key,
billed to the organisation, distributed internally. The same document allows it
in as many words: *"This does not restrict how customers provision and manage
their own API keys … for use by the customer's own authorized users."*

For **Google AI Pro / Antigravity** and for **OpenAI** plans, the equivalent
terms were not read. Do not assume symmetry
between vendors.

One operational consequence, since it is the natural shape of any gateway with
every account registered: several sessions on one account draw no attention, but
several accounts leaving through one address do. OmniRoute models the fix as a
per-account egress binding, and a pool that is inactive or missing its address
fails silently back to the host's — the whole of
[Egress and Multi-Session](Egress-And-Multi-Session.md) is about that, and
[Egress Testing](Egress-Testing.md) is the bench that proves where traffic really
leaves from.

---

## Credential renewal is not quota

Two different clocks. Confusing them produces the wrong diagnosis, and this
repository exists partly because they were confused.

| | Credential validity | Quota |
| :--- | :--- | :--- |
| Duration | 3,599 s ≈ 1 h, read off the connection | 5 h / weekly; 2 h per family, observed |
| Symptom | 401, "spontaneous" disconnection | 429 / 503 |
| Field | `expires_at` | `rate_limited_until` |
| Who fixes it | automatic renewal — what this synchronizer does | wait for the window, or buy a seat |
| Scales with the team? | **No** | **Yes** |

The hour in the first column is not folklore: the gateway stores the lifetime the
provider handed it, and on the OAuth connection here it reads
`expires_in = 3599` — the query is in the quota-subsystem section, same output.
`[SOURCE: `SELECT provider, auth_type, expires_in FROM provider_connections WHERE auth_type='oauth'`, 2026-09-13T02:20:53Z]`
That is **one** connection on **one** provider, so read it as "this credential
lasts an hour", not as "OAuth tokens last an hour".

The "it logs itself out after an hour" complaint is a **storage format** problem,
not a shortage of quota: `expires_at` is a TEXT column that OmniRoute releases
without the fix read with `new Date(...)`, so a numeric epoch written as text became
an invalid date, the gateway concluded the connection had no known expiry, and
proactive renewal stopped for that connection. 3.8.56, the version tested, renews it.
The synchronizer writes ISO-8601 there, the gateway's own native format
(`update_connection` in `src/omni_rtksync/gateway.py`). **Neither clock
belongs in the capacity formula.** [Upstream Fixes](Upstream-Fixes.md) has the
gateway-side story of that parsing bug.

---

## Reproducing everything on this page

Both scripts are versioned here, because a number without a reproducible script
becomes, given enough time, an invented number. Check the claim before you trust
the page: `git ls-files tools/` has to list both of them.

| Script | What it produces |
| :--- | :--- |
| `tools/measure_agent_usage.py` | The measured demand profile. Reads **only** the numeric `usage` fields, `message.id` and `timestamp` from Claude Code history — no conversation content is read, aggregated or printed. Deduplicates by `message.id`, and prints the inflation factor that deduplication removes. `--until ISO` freezes the corpus at a past instant, which is what makes a published number checkable. |
| `tools/sizing.py` | The two sizing tables and the burst slack. Its first four lines of output label every input as `measured`, `published` or `chosen`, with the exact measurement command — the chain from history to table is meant to be walked backwards. Replace the constants with your own and recalculate. |

The numbers on this page come from three different places and the difference is
the whole point:

| Class | Where it comes from | What it is worth |
| :--- | :--- | :--- |
| Published | a vendor page, with URL and date | quote it, do not average it |
| Measured | a script in this repository, with its command | reproducible — on **that** corpus, at **that** cut |
| Arbitrated | an operations choice (`c`, slack) | a worked example; measure your own |

Anything that fits none of the three does not belong on the page.

To find `C_window` for a subscription, the only place it surfaces is
**Settings → Usage**, which shows the progress bars for the five-hour and weekly
windows `[SOURCE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — read on 2026-09-12]`:

1. Wait for the window to reset and note the time.
2. Work a typical stretch inside the window.
3. Read the consumed fraction `p` from the bar, and run the script restricted to
   that period, summing **total** tokens moved — call it `D_measured`. On an
   OAuth connection registered in OmniRoute, `quota_snapshots.remaining_percentage`
   gives you `1 − p` per window key without the eyeballing — see the section
   above for what it does and does not tell you.
4. `C_window ≈ D_measured / p`, in total tokens.

It is a measurement with a stated procedure, not a guess. And it holds for *that*
plan, *that* model and *that* effort level — the vendor's own page says all four
factors move the result.

Finally, when inspecting a stack's configuration to confirm what was injected,
always run `docker compose --no-interpolate config`. Without the flag the command
prints the secrets from the environment straight to your terminal.
