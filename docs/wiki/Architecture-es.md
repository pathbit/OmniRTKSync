# Arquitectura

[English](Architecture.md) | [Português (Brasil)](Architecture-pt-BR.md) | Español

OmniRTKSync es un sidecar. Comparte el archivo SQLite de OmniRoute a través de un volumen Docker y
repara el estado que el gateway guarda sobre sus propias conexiones.

```
          ┌───────────────────────────────┐
          │  home del host (solo lectura) │
          │  ~/.gemini, ~/.config/…       │
          └───────────────┬───────────────┘
                          │ descubrimiento
                          ▼
 ┌────────────┐   ┌───────────────┐  vol. compartido  ┌──────────────────────┐
 │  navegador │──►│  OmniRTKSync  │◄─────────────────►│ storage.sqlite       │
 │  :9092     │   │  :9090        │                   │ provider_connections │
 └────────────┘   └───────┬───────┘                   └──────▲───────────────┘
                          │ sonda HTTP                       │
                          ▼                                  │
                  ┌───────────────┐                          │
                  │  OmniRoute    │──────────────────────────┘
                  │  :20128       │
                  └───────────────┘
```

---

## Módulos

| Módulo | Responsabilidad |
| :--- | :--- |
| `cli.py` | Lectura de argumentos, arranque del logging y de la credencial de recuperación, puntos de entrada, y `OmniSyncEngine.sync_all()`: una pasada completa por todas las conexiones. |
| `cron.py` | Programador en segundo plano; guarda el historial de cada ciclo con las acciones que produjo. |
| `identity.py` | El único archivo que puede diferir de los proyectos hermanos: nombre, colores, icono, puertos, gateway. |
| `gateway.py` | Todo lo que este sincronizador sabe del gateway: lecturas y escrituras SQLite, descubrimiento de credenciales en el host y un handler por familia de credenciales (Google, OAuth genérico, clave de API, local). Los combos se leen, nunca se escriben. |
| `models.py` | `ConnectionRecord` y sus propiedades derivadas (`is_oauth`, `is_local`, `remaining_seconds`, `health_status`). |
| `normalizer.py` | `parse_expiry_to_ms()`: una expiración guardada en cualquier forma, en milisegundos. |
| `web.py` | Servidor HTTP, rutas, acciones. |
| `render.py` | Generación del HTML en el servidor. |
| `i18n.py`, `prefs.py` | Idioma de la interfaz y su persistencia en SQLite. |
| `auth.py`, `logs.py` | Reglas de credenciales y el log persistente en archivo. |
| `legacy.py` | Rutas, campos de formulario, parámetros de consulta y etiquetas de log antiguos que todavía se aceptan. |

---

## Una pasada de sincronización

`OmniSyncEngine.sync_all()`, en `cli.py`, comprueba primero que el archivo de `DB_PATH` es la base de
datos de este gateway; si no lo es, el ciclo se omite y no se escribe nada
([Variantes del gateway](Gateway-Variants-es.md)). Después, por cada conexión:

1. **No tocar lo que no se debe tocar.** Una conexión desactivada en el gateway (`is_active = 0`) no
   se renueva, ni se sondea ni se escribe. Una fila mal formada se notifica y se omite; las demás
   siguen.
2. **Autorreparar el formato.** Un `expires_at` numérico se reescribe como ISO-8601, y un
   `rate_limited_until` vencido se limpia. Un límite de tasa todavía en curso se deja como está.
3. **Elegir un handler.** Gana el primer provider cuyo `can_handle()` coincida:

   | Handler | Coincide con |
   | :--- | :--- |
   | `GoogleProvider` | Antigravity, Gemini CLI |
   | `GenericOAuthProvider` | Las demás familias OAuth. Renueva en el proveedor solo para Claude, GitHub, Kiro, Codex y Kimi, y solo cuando el ID de cliente OAuth de ese proveedor está definido en el entorno |
   | `ApiKeyProvider` | Claves de API estáticas |
   | `LocalProvider` | Ollama, vLLM, LM Studio, compatibles con OpenAI, cualquier `baseUrl` local |

4. **Renovar o sondear.** Los handlers OAuth renuevan cuando la validez restante baja de
   `REFRESH_MARGIN`. `LocalProvider` consulta el catálogo de modelos de la instancia.
   `ApiKeyProvider` pregunta al proveedor si la clave todavía se acepta; una clave distinta
   encontrada en el host se notifica y nunca se escribe.
5. **Escribir de vuelta.** Solo cuando algo cambió. Una renovación se escribe solo si los tokens
   guardados siguen siendo los que leyó el ciclo; escribe los tokens, `expires_at` y
   `token_expires_at`. Pone `test_status` en `active` salvo que siga en curso un límite de tasa o el
   gateway haya apartado la cuenta (`banned`, `expired`, `deactivated`, `credits_exhausted`): ese
   estado y sus campos de error se mantienen. Una credencial guardada que la clave en uso no puede
   descifrar nunca se sustituye.

Cada acción se registra dos veces: en el log en archivo y en la entrada del ciclo que muestra el
botón **Logs** del panel.

---

## Descubrimiento de credenciales en el host

`HostDiscoveryEngine` recorre el montaje de solo lectura del host en busca de archivos de
credenciales de proveedores: tokens de Antigravity y Gemini CLI en `~/.gemini/` y
`~/.config/antigravity/`, más cualquier ruta indicada en `ANTIGRAVITY_TOKEN_PATH`. Un login del host
solo cuenta para la conexión de la misma cuenta (mismo correo o mismo refresh token), y un login de
Antigravity solo para Antigravity. Para Antigravity y Gemini CLI aporta el refresh token cuando la
conexión no tiene ninguno, y el cliente OAuth que va con su propio refresh token. Para los demás
proveedores OAuth, un token del host distinto del guardado se escribe en el gateway. Una clave de API
del host solo se compara, nunca se escribe.

---

## Compatibilidad con el formato del gateway

El sincronizador y el gateway comparten una base de datos, así que deben coincidir en la forma de los
valores. Importan tres convenciones:

- **`expires_at`.** Una columna TEXT. Las versiones de OmniRoute sin la corrección la leían con
  `new Date(...)`, así que un epoch numérico escrito como texto se convertía en una Invalid Date y la
  conexión quedaba sin expiración conocida; la 3.8.56, la versión probada, lee ese valor.
  OmniRTKSync escribe **ISO-8601 UTC**.
- **`token_expires_at`.** El gateway lo prefiere a `expires_at`, así que una renovación escribe los
  dos con el mismo instante.
- **`test_status`.** OmniRoute solo considera sano `"active"`; `"ok"` no se reconoce y hace que la
  conexión parezca estar en estado de error.

El proyecto hermano apunta a un esquema con columna JSON en el que un número sobrevive a la ida y
vuelta, y las reglas son las contrarias. Equivocarse aquí desactiva en silencio la renovación
proactiva del gateway: vea [Correcciones upstream](Upstream-Fixes-es.md).

---

## Capa web

- `ThreadingHTTPServer` con `daemon_threads`, para que una petición lenta no bloquee la sonda de
  salud.
- La sonda del gateway se guarda en caché 30 s, así que `/healthz` no cuesta una llamada HTTP saliente
  cada vez.
- Las desconexiones del cliente (`BrokenPipe`, `ConnectionReset`, `ConnectionAborted`) se ignoran;
  los errores reales siguen llegando al handler por defecto.
- `render.py` construye cada página con los datos ya incrustados: la base de datos nunca sale del
  proceso del servidor.
- Las acciones son POST-Redirect-GET bajo `/actions/*`.

---

## Estado que pertenece al sincronizador

Se escribe junto a la base de datos (o en `DATA_DIR`), nunca dentro del esquema del gateway:

| Archivo | Contenido |
| :--- | :--- |
| `.dashboard_auth.json` | Heredado: credenciales definidas desde la pantalla por versiones anteriores; se lee solo cuando `ui_prefs.sqlite` no tiene ninguna. |
| `.dashboard_recovery` | Hash de emergencia, modo `0600`. |
| `ui_prefs.sqlite` | Idioma de la interfaz, las credenciales definidas desde la pantalla (la contraseña como hash PBKDF2) y la configuración del inicio federado. |
| `.sso_client_secret` | Secreto de cliente OIDC escrito en la pantalla, modo `0600`. |
| `logs/omnirtksync.log` | Log persistente con rotación. |

---

## Cifrado en reposo

OmniRoute puede cifrar `access_token`, `refresh_token` y `api_key` en el propio campo, anteponiendo
`enc:v1:` al valor guardado (`src/lib/db/encryption.ts`). El sincronizador usa la clave del propio
gateway para leer las credenciales cifradas y escribir los tokens renovados en el mismo formato. La
clave viene de `STORAGE_ENCRYPTION_KEY` o, cuando está vacía, del archivo que el gateway escribe
junto a su base de datos: vea [Variantes del gateway](Gateway-Variants-es.md).

El sincronizador sigue leyendo el texto plano heredado. Cuando un token guardado no se puede
descifrar, no se sustituye, no se envía nada al proveedor y el ciclo registra un `FAILURE`. Un token
que sigue guardado en texto plano tampoco se sustituye mientras la tabla tenga valores cifrados y la
clave en uso no abra ninguno.
Un valor con el prefijo `enc:v1:` ya es texto cifrado y el helper de cifrado lo deja intacto.
