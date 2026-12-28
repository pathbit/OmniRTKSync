# Configuración

[English](Configuration.md) | [Português (Brasil)](Configuration-pt-BR.md) | Español

Todo se define con variables de entorno; nunca hace falta el panel para configurar el servicio.

Los valores se leen primero del entorno del proceso y después de un archivo `.env` en el directorio
de trabajo (`load_dotenv` nunca sobrescribe una variable ya definida).

---

## Base de datos y descubrimiento en el host

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `DB_PATH` | detección automática | Ruta del archivo SQLite de OmniRoute. Si no está definida, gana el primer candidato que exista: `/app/data/storage.sqlite`, `/app/data/data.sqlite`, y después `.omniroute/data/storage.sqlite`, `.omniroute/storage.sqlite` y `.omniroute/data.sqlite` bajo `HOST_HOME`. |
| `HOST_HOME` | detección automática | Directorio home del host montado en el contenedor. Un valor definido por usted se usa tal cual: cuando esa carpeta no existe, o el usuario del contenedor no puede llegar a ella porque no puede atravesar una carpeta superior, no se descubre ninguna credencial del host y el log lo dice una vez. Una carpeta a la que puede llegar pero no abrir no da ninguna credencial ni ninguna línea de log, y tampoco un archivo de credenciales que el usuario del contenedor no puede leer (suele tener modo `0600` y pertenecer a su usuario en el host): en un host cuyo usuario no es el uid de la línea `user:`, no se descubre nada hasta que se dé a ese uid acceso de lectura a los archivos y a las carpetas superiores. Sin definir, se usa `/root/host` o `/host` cuando existe; si no, el home del proceso. El ejemplo lo monta en `/host`: un usuario del contenedor distinto de root no puede entrar en `/root`, así que un home montado debajo nunca se lee. |
| `DATA_DIR` | — | Directorio base para los archivos de estado del propio panel (`ui_prefs.sqlite`, con las credenciales y preferencias del panel, y `.dashboard_recovery`). Por defecto, el directorio que contiene `DB_PATH`. |
| `ANTIGRAVITY_TOKEN_PATH` | — | Ruta adicional a un archivo de credenciales de Antigravity/Gemini, que se busca antes que la lista integrada. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | — | Cliente OAuth usado para renovar cuentas de Google, cuando ni la conexión ni el login del host traen uno. |
| `ANTIGRAVITY_CLIENT_ID`/`_SECRET`, `GEMINI_CLI_CLIENT_ID`/`_SECRET` | — | Un par por herramienta, que prevalece sobre `GOOGLE_CLIENT_*`. |

---

## Conectividad con el gateway

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `OMNIROUTE_URL` | `http://127.0.0.1:20128` | URL base del gateway OmniRoute, usada por `/healthz` y por el botón **Probar conexión**. |

---

## Sincronización y programación

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `SYNC_INTERVAL` | `300` | Segundos entre pasadas de sincronización. |
| `REFRESH_MARGIN` | `900` | Segundos de validez restante por debajo de los cuales se renueva un token. |
| `CRON_INTERVAL` | hereda `SYNC_INTERVAL` | Sustituye a `SYNC_INTERVAL` cuando está definido. Hay un solo bucle, y este es su intervalo. |
| `CRON_ENABLED` | `1` | `0` desactiva por completo el programador automático. La sincronización solo ocurre entonces con un disparo manual (`--once`, el botón **Sincronizar ahora** o `POST /api/sync`). |
| `CREDENTIAL_CHECK_ENABLED` | `1` | Pregunta a cada proveedor si todavía acepta la credencial guardada. `0` desactiva la comprobación en vivo y el panel pasa a informar `Sin verificar`. La credencial va solo a la dirección para la que está guardada: cuando esa dirección redirige, incluso a sí misma (`http` a `https`, una barra final), la clave no la sigue y la comprobación informa `unreachable` con `Redirected: the credential is not sent to another address`. Guarde la dirección final en la conexión. |
| `CREDENTIAL_CHECK_TIMEOUT` | `8` | Segundos permitidos por sonda de credencial. |
| `STORAGE_ENCRYPTION_KEY` | *(vacía)* | La clave con la que el gateway cifra las credenciales (`enc:v1`, AES-256-GCM). Puede estar vacía: la clave se lee entonces de `server.env` y luego de `.env`, en la carpeta de `DB_PATH`, donde el gateway escribe la que genera. Nunca invente una clave para un volumen existente. Si no se encuentra ninguna clave, una credencial cifrada no se sustituye y no se envía nada al proveedor. Vea [Variantes del gateway](Gateway-Variants-es.md). |

> **Un token solo se renueva dentro del margen.** Con los valores por defecto, un token al que le
> quedan 24 minutos *no* se renueva, porque 24 min > 15 min. Es el comportamiento correcto, no un
> fallo: el panel indica el motivo por conexión. Vea [Solución de problemas](Troubleshooting-es.md).

---

## Panel web

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `ENABLE_WEB_DASHBOARD` | `1` | `0` ejecuta el sincronizador headless, sin ningún servidor HTTP. |
| `WEB_HOST` | `0.0.0.0` | Interfaz de escucha **dentro** del contenedor. Mantenga el puerto publicado ligado a `127.0.0.1` en el host. |
| `WEB_PORT` | `9090` | Puerto interno. Idéntico en los tres sincronizadores; lo que cambia es el puerto publicado en el host (`9092` aquí, `9091` para 9RTKSync, `9093` para LiteLlmRTKSync). |
| `ALLOWED_HOSTS` | *(vacía)* | Nombres adicionales a los que responde el panel, separados por comas (`*` acepta cualquiera). Las direcciones IP, los nombres sin punto y la dirección pública del inicio de sesión federado se aceptan siempre; cualquier otro `Host` recibe `421`. |
| `TRUSTED_PROXIES` | *(vacía)* | Proxies inversos cuyo `X-Forwarded-For` se cree, como direcciones o redes (`172.18.0.0/16`), para que el tope de intentos cuente al visitante y no al proxy. |

---

## Autenticación

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `DASHBOARD_USER` | `admin` | Usuario del panel. |
| `DASHBOARD_PASSWORD` | *(vacía)* | Contraseña del panel. Si se deja vacía, el primer inicio de sesión usa la credencial de recuperación generada en el primer arranque. |
| `DASHBOARD_RECOVERY_HASH` | generada | Credencial de emergencia: entre como `admin` con este valor como contraseña. Si no está definida, se genera un valor aleatorio en el primer arranque y se guarda con modo `0600`; el log nombra el archivo, nunca el valor. |

**Modo headless.** Definir `DASHBOARD_PASSWORD` convierte al entorno en la fuente de verdad: las
credenciales guardadas desde la pantalla se ignoran, y el panel se niega a cambiar la contraseña
(`POST /api/change-password` responde `409 Conflict`). Déjela vacía para devolver el control al
panel.

Las reglas completas en [Autenticación](Authentication-es.md).

---

## Logs

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `LOG_DIR` | `<DB_PATH dir>/logs` | Directorio de los archivos de log. Sin definir, recurre a `~/.omnirtksync/logs` cuando no se puede escribir en la carpeta de `DB_PATH`. El compose de ejemplo define `/app/logs`, donde monta el volumen de logs. |
| `LOG_RETENTION_DAYS` | `30` | Días antes de purgar los archivos rotados. Mínimo `1`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` o `ERROR`. |
| `LOG_TO_STDOUT` | `1` | `0` deja de replicar los eventos en el stdout del contenedor. |

Detalles en [Logs](Logging-es.md).

---

## Opciones de la línea de comandos

Las opciones de la línea de comandos tienen prioridad sobre el entorno en una ejecución:

```bash
OmniRTKSync --status  --db-path /path/to/storage.sqlite
OmniRTKSync --once    --db-path /path/to/storage.sqlite
OmniRTKSync --daemon  --db-path /path/to/storage.sqlite --interval 60 --margin 1200 --port 9090
OmniRTKSync --daemon  --no-web
```

---

## Ejemplo totalmente headless

Sin panel, sin configuración interactiva, programador cada minuto, logs conservados 90 días:

```yaml
environment:
  - DB_PATH=/app/data/storage.sqlite
  - OMNIROUTE_URL=http://omnirtk-router:20128
  - SYNC_INTERVAL=60
  - REFRESH_MARGIN=1200
  - ENABLE_WEB_DASHBOARD=0
  - LOG_DIR=/app/logs
  - LOG_RETENTION_DAYS=90
  - LOG_TO_STDOUT=0
# La imagen trae un HEALTHCHECK que sondea /healthz, que solo sirve el panel.
# Con el panel apagado, esa sonda nunca puede tener éxito y el contenedor se
# marca como unhealthy para siempre, lo que además impide que se cumpla
# cualquier `depends_on: service_healthy`. Desactive la comprobación junto con
# el panel:
healthcheck:
  disable: true
```
