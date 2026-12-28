# Correcciones upstream

[English](Upstream-Fixes.md) | [Português (Brasil)](Upstream-Fixes-pt-BR.md) | Español

Parte de lo que este sincronizador esquiva son errores de los propios gateways. Cuando es así, la
corrección corresponde upstream: un parche en un sidecar solo ayuda a quien ejecuta el sidecar.

Esta página registra qué se encontró y qué se envió.

---

## 9Router — un `expiresAt` en epoch numérico desactivaba en silencio la renovación OAuth

**PR upstream:** [decolua/9router#3997](https://github.com/decolua/9router/pull/3997)

`parseTimeMs()` en `open-sse/services/oauthCredentialManager.js` aceptaba un `number` y todo lo que
`Date` puede interpretar, pero un epoch numérico **en forma de cadena** caía en la rama de `Date`,
donde es una Invalid Date:

```js
new Date("1789012345678").getTime()  // NaN  -> parseTimeMs devuelve null
```

Una expiración `null` desactiva **las dos** vías de renovación proactiva:

| Punto de llamada | Efecto |
| :--- | :--- |
| `shouldRefreshCredentials()` | `expiresAtMs !== null` es falso: la renovación al recibir una petición nunca se dispara. |
| `selectConnectionsNeedingRefresh()` | `if (expiresAtMs === null) continue;`: el barrido en segundo plano omite la conexión. |

La conexión conserva entonces un access token expirado y da 401 hasta que el usuario vuelve a
autenticarse a mano. El mismo síntoma visible que la issue upstream #2546 (la sesión muere 40-45 min
después del inicio de sesión), alcanzado por otra forma de entrada.

**De dónde sale esa forma:** las rutas de importación masiva guardan literalmente el valor que aporta
el usuario (`grok-cli/bulk-import/route.js:77`, `codex/bulk-import/route.js:97`,
`kiro/import-cli-proxy/route.js:20`), mientras que `lib/oauth/kiroExternalIdp.js` ya normaliza a ISO.
La convención existía; el parser simplemente no aceptaba lo que esas rutas podían guardar.

**Corrección:** `parseTimeMs()` convierte cadenas numéricas con la misma heurística de segundos/ms que
ya aplicaba a los números, y se exporta para que `normalizeExpiresAt()` la reutilice: un epoch ya
guardado se repara solo a ISO en la siguiente renovación.

**Qué hace ahora este sincronizador:** nada. El error está en 9Router, el gateway del hermano
9RTKSync; OmniRTKSync rechaza una base de datos con la disposición de 9Router
([Variantes del gateway](Gateway-Variants-es.md)).

---

## OmniRoute — la expiración en epoch numérico rompía la comprobación de salud del token

**PR upstream:** [cheaper-inference/OmniRoute#13444](https://github.com/cheaper-inference/OmniRoute/pull/13444)

`provider_connections.expires_at` / `token_expires_at` son columnas **TEXT**, así que un epoch siempre
se lee como cadena. `getEffectiveTokenExpiryMs()` iba directo a `new Date()`:

```ts
new Date("1789012345678").getTime()  // NaN
new Date(1789012345).getTime()       // 1970-01-21: segundos leídos como milisegundos
```

El helper hermano justo debajo, `getCopilotTokenExpiryMs()`, ya trataba las dos formas numéricas. La
vía principal de las conexiones nunca recibió el mismo tratamiento.

Dos modos de fallo en `checkConnection()`:

1. **Cadena numérica → nunca se renueva.** `NaN` → `0` → `hasKnownExpiry` falso → `isAboutToExpire`
   falso. En un proveedor con rotación (`codex`, `claude`, `kiro`, `openai`, …)
   `shouldRefreshByInterval` también es falso, así que
   `if (!isAboutToExpire && !shouldRefreshByInterval) return;` sale antes de tiempo en cada barrido.
   La renovación guiada por la expiración que el comentario contiguo dice preferir está apagada en
   silencio.
2. **Segundos epoch como número → un bucle de renovación.** Interpretado como milisegundos cae en
   1970, así que `isAboutToExpire` es siempre verdadero y *cada* barrido renueva la conexión, quemando
   rotaciones de refresh token de un solo uso.

**Corrección:** extraer el tratamiento de números y cadenas a un único `parseTokenExpiryMs()`
exportado y pasar por él los dos puntos de llamada. OmniRoute 3.8.56, la versión probada, renueva una
conexión cuyo `expires_at` es una cadena numérica.

**Qué hace ahora este sincronizador:** en cada ciclo un `expires_at` numérico se reescribe como
ISO-8601, haya o no renovación después, y `token_expires_at` recibe el mismo valor cuando está vacío o
contiene el mismo número. Una renovación escribe las dos columnas con el mismo instante.

---

## Qué corregimos de nuestro lado

OmniRTKSync escribía `expires_at` como cadena numérica y `test_status = 'ok'`, que OmniRoute no
considera sano; ahora escribe ISO 8601 y `'active'`. Además respeta lo que decidió el gateway: no se
escribe `'active'` sobre `banned`, `expired`, `deactivated` ni `credits_exhausted`, ni mientras haya un
límite de tasa en curso, y no se sobrescribe un token que el gateway rotó durante el ciclo.
