# Variantes del gateway

[English](Gateway-Variants.md) | [Português (Brasil)](Gateway-Variants-pt-BR.md) | Español

OmniRTKSync abre el `storage.sqlite` del gateway en lectura y escritura: escribe solo en
`provider_connections` y lee `combos`, `api_keys`, `key_value` y, cuando existen, las tablas de
proxy. Descifra y cifra las credenciales con el esquema `enc:v1` del gateway, y llama al gateway por
HTTP solo para saber si responde. Así que una variante funciona cuando conserva el mismo archivo, las
mismas tablas con los mismos tipos de columna, el mismo cifrado y la misma clave, y un usuario de
contenedor que pueda escribir en el archivo.

## Compatibilidad

«Como está documentado» significa `docker-compose.example.yml` cambiando solo el `image` del gateway.

| Gateway | Tipo | Probado | Resultado | Qué configurar |
| :--- | :--- | :--- | :--- | :--- |
| OmniRoute (`cheaper-inference/OmniRoute`) | El original, TypeScript | `cheaperinference/omniroute:3.8.56` | Funciona como está documentado | Nada. Vea «OmniRoute» abajo para el nombre de la imagen y la clave de cifrado |
| heterion-router (`Egorich-print/heterion-router`) | Reescritura en Rust; mismo `storage.sqlite`, mismo cifrado `enc:v1` | Binario de la release v0.1.0, `linux/amd64` (no hay imagen publicada) | Funciona con configuración, dentro de los límites del gateway | Vea «heterion-router» abajo |
| gomniroute (`kiliczsh/gomniroute`) | Reescritura en Go del núcleo de enrutamiento, una CLI | Release v1.1.1 | No compatible | Nada. Mismos nombres de archivo y de tabla, otros tipos de columna y otro cifrado: se rechaza, no se escribe nada |
| omniroute-rust (`liudasheng/omniroute-rust`) | Reescritura en Rust; estado en archivos JSON, sin SQLite | Compilado desde el código, commit `0cfd68e` (crate 1.2.4; sin binario de release ni imagen) | No compatible | Nada. No hay ningún `storage.sqlite` que abrir |

## Qué configurar

### OmniRoute

```yaml
  omnirtk-router:
    image: cheaperinference/omniroute:3.8.56
```

**Imagen.** `cheaperinference/omniroute` (Docker Hub) y `ghcr.io/cheaper-inference/omniroute` son los
nombres oficiales. Los composes de ejemplo fijan `3.8.56`: el esquema del gateway cambia entre
releases, y solo se probó esa. El nombre antiguo `diegosouzapw/omniroute` sigue recibiendo cada
release con el mismo digest; se ha anunciado que su espejo `ghcr.io/diegosouzapw/omniroute` dejará de
publicarse el 2027-06-30.

**Clave de cifrado.** Deje `STORAGE_ENCRYPTION_KEY` vacía, como hace el ejemplo. El gateway ignora un
valor vacío, genera su propia clave y la escribe en `server.env` en su carpeta de datos. El
sincronizador busca la clave en este orden:

1. la variable de entorno `STORAGE_ENCRYPTION_KEY`, cuando no está vacía;
2. la línea `STORAGE_ENCRYPTION_KEY=` de `server.env` en la carpeta de `DB_PATH`;
3. la misma línea de `.env` en esa carpeta.

El ciclo registra una vez de dónde salió la clave, nunca su valor:
`Storage encryption key (enc:v1): source = server.env (/app/data/server.env)`.

**Volumen existente.** Nunca defina una clave nueva: con una clave distinta el gateway deja de
descifrar sus propias credenciales. Si aun así quiere definir la variable, use la clave que generó el
gateway, en los dos servicios:

```bash
docker exec omnirtk-router grep '^STORAGE_ENCRYPTION_KEY=' /app/data/server.env
```

`REQUIRE_LOGIN` no tiene efecto en este gateway, ni en `true` ni en `false`: lo que decide es el
ajuste `requireLogin` del propio gateway, activado por defecto, y mientras está activado la API de
administración pide inicio de sesión. El sincronizador no usa esa API. Vea
[Acceso remoto](Remote-Access-es.md).

### heterion-router

El proyecto no publica ninguna imagen. Construya una a partir del binario de la release
`heterion-router-gateway-x86_64-unknown-linux-gnu.tar.gz`, con el proceso como uid `1000` y
`/app/data` propiedad suya. En un host arm64 se ejecuta bajo emulación.

Líneas que difieren de `docker-compose.example.yml`:

```yaml
services:
  omnirtk-router:
    image: <your image with the release binary>
    platform: linux/amd64
    environment:
      - HETERION_ROUTER_HOST=0.0.0.0   # no en el primer arranque, vea abajo
    healthcheck:
      test: ["CMD", "bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/20129 && printf 'GET /healthz HTTP/1.0\\r\\n\\r\\n' >&3 && head -n1 <&3 | grep -q ' 200'"]

  omnirtk-sync:
    environment:
      - OMNIROUTE_URL=http://omnirtk-router:20129/healthz
```

- **Dirección y puerto.** El gateway escucha en `127.0.0.1` salvo que `HETERION_ROUTER_HOST` diga otra cosa; `HOSTNAME` y `PORT` se ignoran. El puerto es `20129` (`HETERION_ROUTER_PORT` lo cambia): cambie también el lado del contenedor en `ports:`.
- **Primer arranque.** Con `HETERION_ROUTER_HOST=0.0.0.0` y sin ninguna clave de API en su base de datos, el gateway sale con `non-loopback gateway requires at least one usable API key`. Arránquelo una vez sin esa línea, cree una clave con `POST /api/keys` desde el propio espacio de red del contenedor del gateway (`docker run --rm --network container:omnirtk-router ...`) y después añada la línea.
- **Healthcheck.** La imagen no tiene `node`: el healthcheck del ejemplo sale con 127 y `depends_on: service_healthy` retiene al sincronizador para siempre. Use uno que la imagen pueda ejecutar, como la línea de arriba.
- **`OMNIROUTE_URL`.** Probado con `/healthz`. En este gateway `/` responde 404, y `/api` y `/v1` piden una clave.
- **Se mantiene del ejemplo, y es obligatorio.** `DATA_DIR=/app/data` y el volumen en `/app/data` en el gateway; `user: "1000:1000"`, el mismo volumen y `DB_PATH=/app/data/storage.sqlite` en el sincronizador. El gateway pone su carpeta en `0700` y sus archivos en `0600`, así que el sincronizador debe ejecutarse con el uid del proceso del gateway.
- **Clave de cifrado.** Este gateway escribe la clave que genera en `/app/data/.env`, no en `server.env`. El sincronizador la lee allí (`source = .env (/app/data/.env)`), así que la variable puede quedar vacía. Si la define, use el valor de ese archivo en los dos servicios. El mensaje de fallo sobre la clave nombra los dos archivos (`server.env or .env (in the database folder)`); aquí el archivo es `.env`.
- **Sin efecto en este gateway.** `INITIAL_PASSWORD`, `JWT_SECRET`, `REQUIRE_API_KEY`, `REQUIRE_LOGIN`, `NODE_ENV` y `NEXT_PUBLIC_BASE_URL`.

Límites de este gateway que ningún ajuste cambia:

- Carga las credenciales solo al arrancar. Un token que escribió el sincronizador se usa tras `docker restart omnirtk-router`; hasta entonces el gateway conserva el que cargó.
- No vuelve a leer la base de datos antes de su propia renovación: sobrescribe lo que escribió el sincronizador, y el proveedor rechaza por reutilizado un refresh token usado entretanto.
- Nunca escribe `test_status` ni enruta según él: lo que escribe allí el sincronizador es solo informativo. No lee `token_expires_at`.
- No guarda la lista que lee la tarjeta **Modelos registrados** (`key_value`, namespace `syncedAvailableModels`), aunque su `GET /v1/models` lista modelos. La tarjeta queda vacía y dice que la base de datos del gateway no guarda ningún modelo sincronizado.
- No tiene tablas de proxy: el panel no muestra ningún proxy, lo cual es correcto.

## Gateways no compatibles o que no se pueden usar

Antes de leer o escribir, el sincronizador comprueba el archivo de `DB_PATH`. Cuando no es la base de
datos de este gateway, la rechaza y da el motivo:

| Caso | Motivo |
| :--- | :--- |
| gomniroute, o cualquier base de datos cuyo `provider_connections.id` no sea texto | `<DB_PATH> does not have the OmniRoute schema: the provider_connections.id column is INTEGER and should be TEXT. Projects like gomniroute use the same file name with another schema and are not supported.` |
| Falta una tabla o una columna obligatoria (`id`, `provider`, `access_token`, `refresh_token`, `expires_at`, `test_status`, `updated_at`). Una base de datos que solo tiene la tabla `providerConnections`, la disposición de 9Router, es este caso | La misma frase con `the provider_connections table is missing` o `the provider_connections.<column> column is missing` |
| omniroute-rust: archivos de estado JSON en la carpeta de `DB_PATH` y ningún archivo SQLite | `This gateway keeps its state in JSON files (dashboard-auth.json in <folder>) and has no storage.sqlite: OmniRTKSync does not work with it.` |
| El archivo no es SQLite | `<DB_PATH> is not a SQLite database (...)` |
| El usuario del contenedor no puede leer el archivo o no puede entrar en su carpeta (heterion-router la pone en `0700`) | `No permission to read <DB_PATH>: this process runs with uid <uid> and the file belongs to uid <owner>.` o `No permission to access <DB_PATH>: this process runs with uid <uid> and the folder <folder> belongs to uid <owner> (...)` |
| No hay archivo ni estado JSON al lado | `Gateway SQLite database not found at: <DB_PATH>.` |

| Modo | Qué hace con el motivo |
| :--- | :--- |
| `--status` | Imprime `[ERROR] <reason>` y sale con `1` |
| `--once` | Imprime `[ERROR] Could not read or update the SQLite database: <reason>` y sale con `1` |
| Daemon | Registra `[FAILURE] <reason> Cycle skipped: nothing was written.` una vez y sigue en marcha sin leer ni escribir. Solo en el último caso de la tabla anterior espera, registrando `Waiting for the gateway to create the database at: <DB_PATH>`: puede que el gateway todavía esté arrancando |
| `/healthz` | Responde `503 DATABASE_NOT_READY`, también cuando el usuario del contenedor puede leer el archivo pero no escribirlo. Todos los cuerpos están en [Solución de problemas](Troubleshooting-es.md) |

Medido con `DATA_DIR` y `LOG_DIR` fuera de la carpeta del gateway: la base de datos de gomniroute
quedó idéntica byte a byte tras `--status`, dos ejecuciones de `--once` y 20 s de daemon; con
omniroute-rust no se creó ni se eliminó nada en la carpeta del gateway. Antes de la comprobación el
sincronizador sigue creando sus propios archivos: `.dashboard_recovery` en `DATA_DIR`, que por
defecto es la carpeta de `DB_PATH`, y el log en `LOG_DIR`.

## Revisar un despliegue

```bash
# Salida 0: conexiones y combos listados; salida 1: se imprime el motivo
docker exec omnirtk-sync omnirtksync --status; echo "exit=$?"

# 200 OK, o 503 DATABASE_NOT_READY / GATEWAY_SERVICE_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9092/healthz

# De dónde salió la clave de cifrado
docker logs omnirtk-sync 2>&1 | grep -F 'source =' | tail -1

# El motivo detrás de un rechazo o de una escritura que no ocurrió
docker logs omnirtk-sync 2>&1 | grep -F '[ERROR]' | tail -3
```

## Cómo se probó

En vivo el 2026-12-25, en Docker, con datos falsos y sin salida al exterior, usando OmniRTKSync 1.0.4
más los cambios que describe esta página, contra las versiones de la tabla; las renovaciones se
ejecutaron contra un endpoint de token falso. No medido: ningún proveedor real; versiones de
OmniRoute distintas de la 3.8.56, ni OmniRoute en amd64; heterion-router de forma nativa en arm64 (la
release no tiene binario Linux arm64); el descubrimiento de credenciales del host a través del montaje
del home del ejemplo; ejecuciones largas bajo carga; los paneles web de los propios gateways.
