# Licencias y capacidad: cuántas suscripciones para cuántos desarrolladores

[English](Licensing-And-Capacity.md) | [Português (Brasil)](Licensing-And-Capacity-pt-BR.md) | Español

La pregunta siempre llega como una cuenta. *Somos doce desarrolladores, ¿cuántos planes Max
compramos?* Suena a división, y lo es. El problema es que **nadie publica el divisor**.

Ninguna de las suscripciones de consumo implicadas aquí indica la capacidad absoluta de una sola
plaza. Lo que publican es un multiplicador relativo y una ventana de reinicio. Así que una tabla que
diga «1 licencia cubre 4 desarrolladores» solo podría producirse inventando el número que nadie
revela, y el número inventado lo repetirían durante años personas que no tendrían forma de
comprobarlo.

Esta página hace las tres cosas que sí se pueden hacer honestamente:

1. da la **fórmula**, con cada variable nombrada;
2. rellena el lado de la **demanda** con números medidos de verdad;
3. da el **comando** que encuentra el divisor que falta en *su* instalación, y, para este gateway,
   muestra dónde OmniRoute guarda un hueco con exactamente esa forma.

Para el enrutamiento, las credenciales y la salida de red de esas mismas cuentas, vea
[Arquitectura](Architecture-es.md), [Autenticación](Authentication-es.md) y
[Salida de red y multisesión](Egress-And-Multi-Session-es.md).

---

## Lo que publican los proveedores y lo que se callan

| Proveedor | Qué está publicado | ¿Número absoluto? |
| :--- | :--- | :--- |
| Anthropic Pro/Max | "Your session-based usage limit will reset every five hours." · "Max 5x provides five times more usage per session than the Pro plan." · "Max 20x provides 20 times more usage per session than the Pro plan." · "Max plans also have a weekly usage limit that applies across all models." | **No.** Solo multiplicador y ventana. |
| Anthropic (página de límites) | "Your usage is affected by several factors, including the length and complexity of your conversations, the features you use, which Claude model you're chatting with, and the effort level you've selected." | **No.** |
| OpenAI Codex | "Local messages and cloud chats share your plan's usage allowance. Weekly limits may also apply." · una "rolling five-hour period" · bandas por plan (Plus 10–100 / 25–200 / 250–2,000 mensajes según el modelo) | **No**: la propia página dice: "These estimates are not fixed message limits; check your usage dashboard for current limits and reset times." |
| Google Gemini API | "Rate limits depend on a variety of factors (such as your usage tier) and can be viewed in Google AI Studio." | **No.** Remite a la consola. |
| Google Gemini Code Assist | Standard: **1.500** peticiones **por usuario y día** · Enterprise: **2.000** peticiones **por usuario y día** · **2** peticiones por segundo **por usuario** | **Sí, y por usuario.** |

`[FUENTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — leído el 2026-09-12]`
`[FUENTE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — leído el 2026-09-12]`
`[FUENTE: https://learn.chatgpt.com/docs/pricing — leído el 2026-09-12]`
`[FUENTE: https://ai.google.dev/gemini-api/docs/rate-limits — leído el 2026-09-12]`
`[FUENTE: https://docs.cloud.google.com/gemini/docs/quotas — leído el 2026-09-12]`

La misma página de Google también lista "6000 requests per day for code generation and
completion" y "960 requests per day for chat and visualization in Cloud
Assist" **sin desglose por plan**, y la segunda se atribuye a *Cloud*
Assist, no a *Code* Assist. Cítelas con esa etiqueta exacta o no las cite.

**La fila de Code Assist es la instructiva.** La única vez que un proveedor imprime un número, llega
sellado *por usuario*. No hay una bolsa de 1.500 peticiones que compartan doce desarrolladores; hay
doce bolsas de 1.500. No es un detalle de redacción: es la forma de toda la respuesta, y la sección
de condiciones de uso de abajo llega a la misma forma por un camino completamente distinto.

---

## El único sitio donde el número existe: la API

`[FUENTE: https://platform.claude.com/docs/en/api/rate-limits — leído el 2026-09-12]`

| Nivel | RPM (Opus 5 / Sonnet 5) | Tokens de entrada/min | Tokens de salida/min | Tope de gasto mensual |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1.000 | 2.000.000 | 400.000 | US$ 500 |
| Build | 5.000 | 5.000.000 | 1.000.000 | US$ 1.000 |
| Scale | 10.000 | 10.000.000 | 2.000.000 | US$ 200.000 |

Dos avisos de la misma página importan a un equipo que se activa todo a la vez:

> "New organizations and organizations with limited usage history may start in
> the **Evaluation tier, with limits below the standard limits** shown on this
> page."

> "You might also encounter 429 errors because of **acceleration limits** on the
> API if your organization has a sharp increase in usage."

Doce desarrolladores incorporándose la misma mañana disparan los dos. El nivel que se calcula abajo
es el de régimen estable, no el del primer día.

Y el detalle que cambia la aritmética en un orden de magnitud:

> "**For most Claude models, only uncached input tokens count toward your ITPM
> rate limits.**"

Así que `input_tokens` cuenta, `cache_creation_input_tokens` cuenta y
`cache_read_input_tokens` **no**. En el historial medido abajo, **el 98,3 % de todos los tokens
movidos son lecturas de caché**, y la razón entre la mediana de la entrada total y la mediana de la
entrada que cuenta es **21,1×**. Dimensionar la vía de API sumando las lecturas de caché compra unas
veinte veces más capacidad de la que necesita la carga.

**Ojo con el alcance de esa regla.** Figura en la página de límites de tasa de la **API**. Nada de lo
leído aquí dice que el medidor de cinco horas de una suscripción Pro/Max ignore las lecturas de
caché. Por eso la tabla de la API de abajo usa la entrada no cacheada y la tabla de suscripción usa
tokens **totales**, y por eso lo que una suscripción cuenta de verdad sigue siendo una medición
abierta.

---

## La fórmula

| Símbolo | Nombre | Unidad | De dónde sale |
| :--- | :--- | :--- | :--- |
| `N` | desarrolladores del equipo | personas | plantilla |
| `c` | factor de concurrencia | 0–1 | hay que medirlo: la fracción de `N` que hace peticiones en el mismo momento |
| `U_sim` | usuarios activos simultáneos | sesiones | `U_sim = N × c` |
| `R_h` | peticiones por hora y sesión activa | pet./h | medido abajo |
| `T_in` | tokens de entrada **no cacheados** por petición | tokens | medido abajo; solo la vía de API |
| `T_tot` | tokens de entrada **totales** por petición | tokens | medido abajo; vía de suscripción |
| `T_out` | tokens de salida por petición | tokens | medido abajo |
| `W_h` | ventana de reinicio de la cuota | horas | publicado: 5 h (Anthropic, Codex). El reinicio de dos horas por familia observado en Antigravity es **una observación de logs**, no una ventana publicada `[FUENTE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L839]` |
| `F` | holgura | adimensional | una decisión operativa; 0,30 en todas las tablas de aquí |
| `C_window` | capacidad de **una** licencia dentro de `W_h` | tokens o peticiones | **no publicado**: hay que medirlo, vea abajo |

```
U_sim   = N × c

# vía de API: el tope ignora las lecturas de caché
D_api   = U_sim × R_h × T_in × W_h × (1 + F)

# vía de suscripción: no se sabe qué cuenta el medidor, así que use el total
D_sub   = U_sim × R_h × (T_tot + T_out) × W_h × (1 + F)

L       = max( ceil(D / C_window) , L_burst )
```

La ráfaga se comprueba aparte, porque una cuota por ventana y un tope por minuto son topes distintos
y el segundo revienta primero:

```
RPM_required   = U_sim × R_h / 60 × (1 + F)
input_per_min  = RPM_required × T_in
output_per_min = RPM_required × T_out
L_burst        = max over the three of ceil(required / licence ceiling)
```

**La unidad de `D` y la de `C_window` tienen que coincidir.** Si calibró `C_window` contra la barra de
uso de una suscripción, salió en tokens totales, así que `D` tiene que ser `D_sub`. Mezclar las dos
es el error silencioso más probable de todo este método.

---

## La demanda medida

**Este bloque es una foto, no una constante.** El historial de Claude Code es un corpus vivo: crece
con cada sesión, así que el mismo script ejecutado mañana en la misma máquina devuelve números
distintos, y ninguna de las dos ejecuciones está mal. Lo que hace comprobable un número publicado es
el corte: los archivos de sesión son de solo anexado, así que todo lo anterior a un instante pasado
deja de moverse. De ahí `--until`, y de ahí el comando completo:

```bash
./.venv/bin/python tools/measure_agent_usage.py --until 2026-09-13T00:00:00Z
```

`[FUENTE: salida del comando de arriba, historial de UNA máquina, cortado en 2026-09-13T00:00:00Z]`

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

Ejecútelo **sin** `--until` y obtendrá el historial de hoy: mayor, y lo correcto cuando dimensiona su
propio equipo. Ejecútelo con el corte de arriba **en la máquina medida** y obtendrá exactamente el
bloque impreso aquí, dos veces seguidas. En su máquina obtiene sus propios números, que es de lo que
se trata.

Cuatro salvedades tienen que viajar con esos números, siempre:

1. **La deduplicación no es opcional.** Una respuesta de la API se escribe en varias líneas
   `type: "assistant"` (el texto y cada bloque de herramienta), repitiendo el mismo `message.id` y el
   mismo objeto `usage`. Contar líneas infla todo en **2,16×**: 34.305 líneas de respuesta frente a
   15.905 ids distintos, las tres últimas líneas de la salida anterior. Ese factor ya no es una
   afirmación en prosa: el script lo cuenta y lo imprime. Cualquier cifra de consumo derivada del
   historial de Claude Code sin deduplicar por `message.id` está mal por aproximadamente dos.
2. **21,1× es una razón entre dos medianas**, no la mediana de las razones. Sirve para un orden de
   magnitud, no para contabilidad.
3. **La máquina medida ejecuta orquestación con subagentes.** El pico de 13 sesiones simultáneas es el
   paralelismo de un operador, no la concurrencia de un equipo. Trate `R_h ≈ 194 req/h` como una
   **sesión de agente** (una petición cada ~19 s), no como «un desarrollador tecleando». El uso
   interactivo de la CLI sin subagentes mide menos. Ejecute el script en su propia máquina.
4. **Es una máquina, un operador, un estilo de trabajo.** El corte hace el número *auditable*; no lo
   hace *general*. Nada de aquí dice que su historial se parezca a este, y por eso cada tabla de abajo
   es un ejemplo resuelto del método, no una tabla de consulta.

---

## Dimensionamiento: vía de suscripción

Es la vía para la que está hecho OmniRoute: multiplexa **credenciales de suscripción**, una conexión
por cuenta. Unidad: **tokens totales**, lecturas de caché incluidas, según la regla anterior.
`W_h = 5 h` está publicado; las otras dos entradas no son mediciones ni se disfrazan de tales:

> **`c = 0,6` y holgura del 30 % son elegidos.** Nadie los midió aquí. `c` es la fracción del equipo
> que hace peticiones en el mismo instante, y la tabla de la fórmula de arriba dice claramente que
> hay que medirlo: en su propio equipo, contando sesiones simultáneas, no leyendo esta página. Se
> imprime al principio de la salida de `tools/sizing.py` con la etiqueta `chosen` precisamente para
> que nunca se cite como un hallazgo. El punto «`c` mueve la respuesta más que `N`» de abajo es el
> motivo para que le importe: esta es la entrada que más merece una medición propia.

`[FUENTE: `./.venv/bin/python tools/sizing.py`, con las entradas medidas arriba y c y la holgura fijados por elección]`

| Perfil | Desarrolladores | `U_sim` | Demanda en una ventana de 5 h | Licencias |
| :--- | ---: | ---: | ---: | :--- |
| mediana | 3 | 1,8 | 202.146.118 tokens | `ceil(D / C_window)` |
| mediana | 12 | 7,2 | 808.584.473 tokens | `ceil(D / C_window)` |
| mediana | 40 | 24,0 | 2.695.281.576 tokens | `ceil(D / C_window)` |
| p90 | 3 | 1,8 | 1.222.289.932 tokens | `ceil(D / C_window)` |
| p90 | 12 | 7,2 | 4.889.159.730 tokens | `ceil(D / C_window)` |
| p90 | 40 | 24,0 | 16.297.199.100 tokens | `ceil(D / C_window)` |

La columna de la derecha queda simbólica **porque ningún proveedor publica `C_window`**. Rellénela con
su propia medición y la división se cierra en una línea. Ahí es exactamente donde un método se
distingue de una tabla inventada: el método dice qué falta, en qué unidad y cómo obtenerlo.

## Dimensionamiento: vía de clave de API

OmniRoute también guarda claves de API simples: cuatro de las cinco conexiones de la instalación
inspeccionada aquí son claves, no cuentas OAuth (la consulta y su salida están en la sección del
subsistema de cuotas, abajo). Para ellas el tope **sí** está publicado, así que la tabla se resuelve.
Unidad: **tokens de entrada no cacheados**. Holgura del 30 %, `c` elegido como arriba y variado a
propósito para mostrar cuánto mueve el resultado.

| Perfil | Desarrolladores | `c` | `U_sim` | RPM | Entrada/min | Salida/min | Nivel mínimo |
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

Tres cosas que leer en ella:

- **Un equipo de cuarenta personas con el perfil mediano todavía cabe en el nivel Start.** Solo el
  extremo (cuarenta desarrolladores, todos simultáneos, con el perfil p90) necesita Build, y lo que
  lo empuja allí son los tokens de entrada por minuto (2,45 M frente a 2,00 M), no las peticiones por
  minuto.
- **El tope de ráfaga rara vez es lo que duele.** Frente a las 1.000 RPM de Start, tres
  desarrolladores con `c = 0,6` necesitan 8 RPM (132× de holgura), doce necesitan 30 (33×), cuarenta
  necesitan 101 (9×).
- **`c` mueve la respuesta más que `N`.** Cuarenta desarrolladores con `c = 0,4` y doce con `c = 1,0`
  caen en el mismo nivel. Medir la concurrencia vale más que contar sillas.

---

## Lo que este sincronizador le muestra al respecto

La pregunta de capacidad llega al panel por una sola cadena, y conviene nombrar cada eslabón, porque
los nombres de los campos cambian en cada paso.

**La señal de saturación.** OmniRoute guarda la retención como una columna,
`rate_limited_until TEXT` en `provider_connections`, o como `rateLimitedUntil` dentro de la columna
JSON `data` en las instalaciones migradas desde el esquema de columna única.
`get_all_connections` proyecta las dos en una sola clave, `rateLimitedUntil`
(`src/omni_rtksync/gateway.py`). `ConnectionRecord.rate_limit_active` la lee como **un plazo, no una
marca** (`src/omni_rtksync/models.py`): contiene el instante en que se reabre la ventana del
proveedor, así que tratar la mera presencia del campo como «limitada» dejaba una conexión en amarillo
para siempre tras su primer 429. Cuando el plazo todavía está en el futuro, `health_status` devuelve
`rate_limited`, que el panel pinta como el distintivo **Límite de tasa** en la columna de salud de la
tabla de conexiones (clave `health.rate_limited` en `src/omni_rtksync/locales/en.json`,
`HEALTH_PRESENTATION` en `src/omni_rtksync/render.py`). Vea en [Panel](Dashboard-es.md) dónde está
esa columna.

**El contador que cierra el círculo.** Cuando pasa el plazo, la sincronización limpia la retención y
registra la acción como `Expired rate-limit lock removed`
(`OmniSyncEngine._sync_all_locked`, `src/omni_rtksync/cli.py`). Esas entradas se acumulan en el modal
**Logs** del programador, una por ciclo. Contarlas por cuenta y día durante una semana es la única
prueba que de verdad decide si `L` era correcto: una cuenta retenida todos los días está
infradimensionada; una cuenta que nunca queda retenida es holgura en la que puede meter más gente.
Todo lo anterior a esta sección es proyección.

**La plantilla.** Las tarjetas de métricas muestran **Cuentas OAuth** y **Claves de API**
(claves `metric.oauth_accounts` y `metric.api_keys` en `src/omni_rtksync/locales/en.json`). La primera
es la `L` de la sección de condiciones de uso de abajo: cuentas con su propio titular. La segunda es la
vía de clave de API, que se dimensiona por nivel y no por plaza.

**La palanca más barata.** **Combos registrados** y la sección **Combos de resiliencia** listan cada
combo y su cascada de modelos, leídos de la tabla `combos` de OmniRoute como `name`, `kind` y `models`
(`get_all_combos` en `src/omni_rtksync/gateway.py`). Importa más de lo que parece: la cuota puede
agotarse **por familia de modelos** mientras la cuenta en sí sigue sana. Durante un bloqueo de
Antigravity, todos los modelos de la familia Gemini devolvían 503 mientras Claude y los modelos de
pesos abiertos de la misma cuenta seguían respondiendo
`[FUENTE: https://github.com/pathbit/pathbit-ai-for-devs/blob/2cf1d7c1c9e62547d73cdf3433eb2cbade1ed299/0002_claude_gravity_utilizando_9router/article/ARTICLE.md#L834-L870]`.
Por tanto, un combo de respaldo que cruza familias multiplica la capacidad efectiva **sin comprar una
licencia**, y es la única palanca de aquí que no choca con el límite de las condiciones de uso de
abajo. La instalación inspeccionada tenía **0 combos** registrados; el comando de recuento y su salida
completa están en la sección del subsistema de cuotas, abajo.

**Automatización.** `POST /api/test-gateway` devuelve `connectionsCount` y `combosCount`
(`handle_test_gateway` en `src/omni_rtksync/web.py`), y la línea de comandos imprime el mismo
inventario:

```bash
omnirtksync --status --db-path ~/.omniroute/data/storage.sqlite
```

El producto prueba cinco rutas, en este orden, y toma la primera que existe:
`/app/data/storage.sqlite`, `/app/data/data.sqlite`,
`~/.omniroute/data/storage.sqlite`, `~/.omniroute/storage.sqlite`,
`~/.omniroute/data.sqlite`
`[FUENTE: src/omni_rtksync/config.py, Settings.from_env]`. Así que el segmento `data/` no es
obligatorio: simplemente va primero. Escriba la ruta que su instalación tiene de verdad; en una
instalación en contenedor es la primera, en una local suele ser la tercera.

**Lo que el panel no muestra ni finge mostrar:** recuento de tokens, porcentaje de cuota consumida,
ventana restante ni `max_concurrent`. El sincronizador lee la salud de las credenciales; no es un
producto de medición.

### Un hueco que conviene nombrar

`provider_connections` también tiene `backoff_level INTEGER DEFAULT 0`
`[FUENTE: esquema leído de un diegosouzapw/omniroute:latest en ejecución, 2026-09-12]`.
La sincronización limpia `rate_limited_until` cuando pasa el plazo
(`update_connection_health` en `src/omni_rtksync/gateway.py`) pero **nunca pone a cero
`backoff_level`**. El proyecto hermano 9RTKSync sí pone a cero su equivalente cuando limpia la
retención
`[FUENTE: 9RTKSync/src/nine_rtksync/normalizer.py, normalize_connection_data — `data["backoffLevel"] = 0`]`.
No se comprobó si OmniRoute hace decaer el nivel por su cuenta. Se anota aquí porque un nivel de
backoff obsoleto haría que una cuenta pareciera más saturada de lo que está, que es precisamente el
tipo de error que esta página existe para evitar.

---

## El hueco con forma de `C_window`: presente y parcialmente relleno

Este es el hallazgo realmente interesante sobre OmniRoute, y hay que enunciarlo sin exagerar.

El esquema distribuido contiene un subsistema de cuotas completo. El esquema, a diferencia de un
recuento de filas, es una propiedad duradera (viene de la imagen, no del tráfico), y está a un
comando de distancia `[FUENTE: `sqlite3 /tmp/omniroute.sqlite "SELECT sql FROM
sqlite_master WHERE name='provider_quota_state';"` contra `diegosouzapw/omniroute:latest`, 2026-09-13]`:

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

`token_limit` por conexión *y por modelo*, con los límites de la ventana al lado, es `C_window` en
forma de base de datos, y con la granularidad que la observación de Antigravity dice que necesita, que
es por familia de modelos y no por cuenta. Junto a ella están `quota_snapshots` (`window_key`,
`remaining_percentage`, `is_exhausted`, `next_reset_at`, `window_duration_ms`, `raw_data`),
`provider_plans` (`dimensions_json`, `source` limitado a `auto` o `manual`) y `quota_pools` con
`quota_pool_connections`. Fíjese en `window_key`: es la dimensión por modelo propia de
`quota_snapshots`, e importa más abajo.

**Contarlas requiere dos comandos, y el segundo es el que es fácil equivocar.** El contenedor no trae
`sqlite3`, y la base de datos funciona en modo WAL, así que un `docker cp` de `storage.sqlite` solo
lee un archivo desactualizado y cuenta de menos lo que todavía está en el write-ahead log. Medido sobre
una sola copia, leída dos veces: **188 `call_logs` sin el `-wal` al lado, 209 con él**. Veintiuna
filas, el 10 % de la tabla, invisibles para el comando corto, y en silencio, porque nada da error.
Copie el `-wal` junto con ella:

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

`[FUENTE: salida del comando de arriba contra un `diegosouzapw/omniroute:latest` en ejecución, a las 2026-09-13T02:20:53Z]`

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

**Lea esa tabla como un instante, no como una propiedad.** `call_logs` y `quota_snapshots` suben según
pasa tráfico: ejecute el comando dos veces, con unos minutos de diferencia, y los recuentos difieren.
Los ceros son la parte duradera, y las 48 instantáneas son la interesante:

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

**OmniRoute rellena `quota_snapshots` por sí solo, por clave de ventana, en la conexión OAuth, y solo
ahí.** Dieciséis valores distintos de `window_key` en una cuenta: nombres de modelos
(`claude-sonnet-4-6`, `gemini-3.1-pro-high`, `gpt-oss-120b-medium`) junto a claves agregadas
(`claude_gpt_weekly`), más dos (`chat_20706`, `chat_23310`) que parecen contadores por conversación y
no encajan en ninguna de las dos descripciones. Las cuatro conexiones con clave de API no tienen
ninguna. Esa es la dimensión por modelo, poblada, sin que nadie declare antes un plan en
`provider_plans`.

**Y aun así no es `C_window`.** Cada una de las 48 filas dice `remaining_percentage = 100.0`,
`is_exhausted = 0`, con `window_duration_ms` y `raw_data` NULL en todas: una cuenta que nadie ha hecho
trabajar lo bastante como para hacerle mella. Más importante que el vacío de los números es su
*unidad*: un porcentaje es `1 − p`, la fracción consumida. Es el lado izquierdo del procedimiento de
calibración del final de esta página, no su respuesta. Para obtener `C_window` en tokens todavía tiene
que emparejar ese porcentaje con los tokens que realmente movió en la misma ventana. Lo que OmniRoute
le da gratis es la `p`, leída por máquina y por modelo, en lugar de estimada a ojo en una barra de
progreso. Es un atajo real, y vale exactamente eso.

`provider_quota_state`, la tabla que lleva `token_limit`, el número absoluto, sigue en 0. No se
comprobó si OmniRoute llega a escribirla alguna vez, ni a partir de qué respuesta upstream.
Este sincronizador no lee ninguna de estas tablas: `git grep -n
'quota_snapshots\|provider_quota_state' -- src/` no devuelve nada.

La misma reserva vale para los mandos por conexión `max_concurrent INTEGER` y
`rate_limit_protection INTEGER DEFAULT 0`, que es donde `c` se materializaría por cuenta:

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

`[FUENTE: salida del comando de arriba, mismo instante 2026-09-13T02:20:53Z]`: una cuenta OAuth frente
a cuatro claves de API, `max_concurrent` NULL en las cinco, `rate_limit_protection` 0 en las cinco. El
mando existe y nadie lo ha girado.

Una nota sobre la granularidad, ya que la documentación del hermano dice otra cosa: 9Router guarda las
retenciones por familia como claves `modelLock_*` dentro del JSON de la conexión. **En OmniRoute no
hay ningún `modelLock_*`.** Aquí la *retención* es un solo plazo para toda la conexión
(`rate_limited_until`). La granularidad por modelo sigue existiendo: vive en
`quota_snapshots.window_key`, que está poblada, y viviría en `provider_quota_state.model`, que no lo
está.

---

## Mida la demanda aquí, no solo en el portátil del desarrollador

El script de arriba lee el historial de Claude Code en una máquina. OmniRoute tiene algo mejor para un
equipo, porque es por cuenta: `usage_history` registra cada llamada que pasó por el gateway con el
desglose exacto de tokens que necesita la fórmula
`[FUENTE: esquema leído de un diegosouzapw/omniroute:latest en ejecución, 2026-09-12]`.

```bash
# Instalación nativa. Con un contenedor, copie antes la base de datos, como arriba
# (con el archivo `-wal`, o el recuento sale corto).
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

Ejecutado contra la base de datos en vivo, responde:

```
provider    requests     billed_input       cache_read        output first_call                last_call
----------  -----------  -----------------  ----------------  -----  ------------------------  ------------------------
gemini      4            18                 0                 237    2026-09-12T22:47:04.218Z  2026-09-12T22:54:42.006Z
mistral     2            18                 0                 4      2026-09-12T22:47:03.788Z  2026-09-12T22:54:39.507Z
groq        1            18                 0                 2      2026-09-12T22:47:42.194Z  2026-09-12T22:47:42.194Z
openrouter  1            36                 0                 12     2026-09-12T22:48:00.963Z  2026-09-12T22:48:00.963Z
```

**Son ocho filas de pruebas de humo, no una carga de trabajo.** La forma de la consulta queda
demostrada; el volumen no demuestra nada. Trasladado a la fórmula:
`T_in = tokens_input + tokens_cache_creation`, `T_tot = T_in + tokens_cache_read`,
`T_out = tokens_output`, y `R_h` sale de agrupar por
`strftime('%Y-%m-%dT%H', timestamp)` junto con `connection_id`.

Dos límites de esta fuente. Solo ve el tráfico que pasó **a través** del gateway: un desarrollador que
apunte Claude Code directamente a su propia suscripción le es invisible. Y `usage_history` compite con
`call_logs` por los mismos hechos; `call_logs` tiene la fila por petición con `connection_id`,
`status` y las mismas columnas de tokens, que es la mejor fuente cuando necesita separar los éxitos de
los 429.

---

## El límite que no es de capacidad

Todo lo anterior dimensiona **capacidad técnica**. Nada de ello autoriza a compartir una suscripción,
y el texto del proveedor es explícito
`[FUENTE: https://code.claude.com/docs/en/legal-and-compliance — leído el 2026-09-12]`:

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

Eso cierra la pregunta original con una respuesta que **no depende de medir nada**:

> **Para Claude Pro/Max, `L = N`.** Doce desarrolladores, doce suscripciones, cada una comprada y
> autenticada por su propio titular. El gateway no reduce ese número. Existe para el enrutamiento, el
> respaldo entre familias, la renovación de credenciales y la observabilidad sobre cuentas que **ya
> son individuales**, y ahí es exactamente donde se amortiza.

El dimensionamiento por clave de API se aplica por completo a la **vía de API**: una clave de
organización, facturada a la organización, repartida internamente. El mismo documento lo permite con
estas palabras: *"This does not restrict how customers provision and manage
their own API keys … for use by the customer's own authorized users."*

Para los planes **Google AI Pro / Antigravity** y **OpenAI**, los términos equivalentes no se leyeron.
No dé por hecha la simetría entre proveedores.

Una consecuencia operativa, ya que es la forma natural de cualquier gateway con todas las cuentas
registradas: varias sesiones en una cuenta no llaman la atención, pero varias cuentas saliendo por una
misma dirección sí. OmniRoute modela la solución como una vinculación de salida por cuenta, y un pool
inactivo o sin dirección vuelve en silencio a la del host: de eso trata
[Salida de red y multisesión](Egress-And-Multi-Session-es.md), y
[Pruebas de salida de red](Egress-Testing-es.md) es el banco que demuestra desde dónde sale realmente
el tráfico.

---

## Renovar la credencial no es cuota

Dos relojes distintos. Confundirlos produce el diagnóstico equivocado, y este repositorio existe en
parte porque se confundieron.

| | Validez de la credencial | Cuota |
| :--- | :--- | :--- |
| Duración | 3.599 s ≈ 1 h, leído de la conexión | 5 h / semanal; 2 h por familia, observado |
| Síntoma | 401, desconexión «espontánea» | 429 / 503 |
| Campo | `expires_at` | `rate_limited_until` |
| Quién lo arregla | la renovación automática: lo que hace este sincronizador | esperar la ventana, o comprar una plaza |
| ¿Crece con el equipo? | **No** | **Sí** |

La hora de la primera columna no es folclore: el gateway guarda la vida útil que le entregó el
proveedor, y en la conexión OAuth de aquí dice `expires_in = 3599`; la consulta está en la sección del
subsistema de cuotas, en la misma salida.
`[FUENTE: `SELECT provider, auth_type, expires_in FROM provider_connections WHERE auth_type='oauth'`, 2026-09-13T02:20:53Z]`
Es **una** conexión en **un** proveedor, así que léalo como «esta credencial dura una hora», no como
«los tokens OAuth duran una hora».

La queja de «se desconecta solo al cabo de una hora» es un problema de **formato de almacenamiento**,
no falta de cuota: `expires_at` es una columna TEXT que OmniRoute sin la corrección leía con
`new Date(...)`, así que un epoch numérico escrito como texto se convertía en una fecha inválida, el
gateway concluía que la conexión no tenía expiración conocida y la renovación proactiva se detenía
para esa conexión. La 3.8.56, la versión probada, la renueva. El sincronizador escribe allí
ISO-8601, el formato nativo del propio gateway (`update_connection` en
`src/omni_rtksync/gateway.py`). **Ninguno de los dos relojes va en la fórmula de capacidad.**
[Correcciones upstream](Upstream-Fixes-es.md) cuenta la historia de ese error de interpretación del
lado del gateway.

---

## Reproducir todo lo de esta página

Los dos scripts están versionados aquí, porque un número sin un script reproducible acaba, con el
tiempo suficiente, siendo un número inventado. Compruebe la afirmación antes de fiarse de la página:
`git ls-files tools/` tiene que listar los dos.

| Script | Qué produce |
| :--- | :--- |
| `tools/measure_agent_usage.py` | El perfil de demanda medido. Lee **solo** los campos numéricos de `usage`, el `message.id` y el `timestamp` del historial de Claude Code; no lee, agrega ni imprime ningún contenido de las conversaciones. Deduplica por `message.id` e imprime el factor de inflación que elimina la deduplicación. `--until ISO` congela el corpus en un instante pasado, que es lo que hace comprobable un número publicado. |
| `tools/sizing.py` | Las dos tablas de dimensionamiento y la holgura de ráfaga. Sus cuatro primeras líneas de salida etiquetan cada entrada como `measured`, `published` o `chosen`, con el comando de medición exacto: la cadena del historial a la tabla está pensada para recorrerse hacia atrás. Sustituya las constantes por las suyas y recalcule. |

Los números de esta página vienen de tres sitios distintos, y la diferencia es lo esencial:

| Clase | De dónde sale | Lo que vale |
| :--- | :--- | :--- |
| Publicado | una página del proveedor, con URL y fecha | cítelo, no lo promedie |
| Medido | un script de este repositorio, con su comando | reproducible: sobre **ese** corpus, con **ese** corte |
| Arbitrado | una decisión operativa (`c`, holgura) | un ejemplo resuelto; mida el suyo |

Lo que no encaje en ninguna de las tres no pertenece a la página.

Para hallar `C_window` de una suscripción, el único sitio donde aparece es **Settings → Usage**, que
muestra las barras de progreso de las ventanas de cinco horas y semanal
`[FUENTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — leído el 2026-09-12]`:

1. Espere a que la ventana se reinicie y anote la hora.
2. Trabaje un tramo típico dentro de la ventana.
3. Lea en la barra la fracción `p` consumida y ejecute el script restringido a ese periodo, sumando
   los tokens **totales** movidos; llámelo `D_measured`. En una conexión OAuth registrada en
   OmniRoute, `quota_snapshots.remaining_percentage` le da `1 − p` por clave de ventana sin tener que
   estimarlo a ojo; vea en la sección de arriba lo que sí y lo que no le dice.
4. `C_window ≈ D_measured / p`, en tokens totales.

Es una medición con un procedimiento declarado, no una conjetura. Y vale para *ese* plan, *ese* modelo
y *ese* nivel de esfuerzo: la propia página del proveedor dice que los cuatro factores mueven el
resultado.

Por último, al inspeccionar la configuración de un stack para confirmar qué se inyectó, ejecute siempre
`docker compose --no-interpolate config`. Sin la opción, el comando imprime los secretos del entorno
directamente en su terminal.
