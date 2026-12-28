# Solución de problemas

[English](Troubleshooting.md) | [Português (Brasil)](Troubleshooting-pt-BR.md) | Español

Síntomas concretos, qué significan en realidad y qué hacer.

---

## "El cron se ejecutó varias veces y nunca renovó el token de Antigravity"

**Normalmente no es un error.** Un token solo se renueva cuando su validez restante baja de
`REFRESH_MARGIN` (por defecto 900 s = 15 min). Una conexión que muestra *24 min* restantes se deja
correctamente como está: renovar antes quemaría rotaciones de refresh token para nada.

El panel lo indica por conexión, en el modal de detalles que abre el botón **Detalles** de la tabla de
conexiones:

> Fuera del margen de 15 min: renovación prevista en ~9 min

**Cuándo *sí* es un problema:** el diagnóstico de ese modal dice otra cosa.

| Diagnóstico | Significado | Acción |
| :--- | :--- | :--- |
| `Sin expiración registrada` | La conexión no tiene `expires_at`. | Se renovará en el próximo barrido; si persiste, compruebe que el gateway escribió el campo. |
| `La validez guardada no se puede leer` | `expires_at` contiene un valor que no es una fecha. | Corríjalo en el gateway o vuelva a conectar la cuenta. |
| `Token expirado` | Toca renovar, pero no ha tenido éxito. | Abra **Logs** en la tarjeta del programador: el ciclo que falla lleva el error del proveedor. |
| `La instancia local no respondió al catálogo de modelos` | El Ollama/vLLM local está caído. | Compruebe la instancia y su `baseUrl`. |

Si quiere que la renovación ocurra antes, amplíe el margen en lugar de acortar el intervalo:

```
REFRESH_MARGIN=1800     # renueva durante los últimos 30 minutos
```

---

## El Ollama local aparece, pero sin sus modelos

La conexión se clasifica como **Local** y se sondea en `/api/tags` y `/v1/models`. Si la lista de
modelos está vacía:

- La conexión no tiene `baseUrl`: el gateway lo guarda en el registro del proveedor; compruébelo en la
  interfaz de OmniRoute.
- El contenedor no llega a la instancia del host. Desde dentro del contenedor, `localhost` es el
  contenedor, no su máquina. Use `host.docker.internal` (Docker Desktop), la IP de la LAN del host, o
  el nombre del servicio si la instancia se ejecuta en Docker en la misma red.
- La instancia exige una clave de API que la conexión no lleva.
- La instancia responde con una redirección (`http` a `https`, una barra final) y exige una clave. La
  clave se envía solo a la dirección guardada, nunca al destino de la redirección, y el mensaje
  termina con `after a redirect: the key is not sent to the address the instance pointed at`. Guarde
  la dirección final como `baseUrl`.

Una instancia local que no responde se marca `unreachable` y muestra el distintivo **Inaccesible**, a
propósito, para que una instancia muerta no se informe en silencio como sana.

---

## El panel muestra datos antiguos

La página se genera en el servidor y se sirve con `Cache-Control: no-store`, así que recargarla
siempre vuelve a leer la base de datos.

Si los números siguen pareciendo erróneos, puede que el sincronizador no esté escribiendo en
absoluto: revise `GET /healthz`, [abajo](#healthz-responde-503).

---

## `/healthz` responde 503

| Respuesta | Significado | Solución |
| :--- | :--- | :--- |
| `200 OK` | La base de datos es la de este gateway, este proceso puede leerla y escribirla, y el gateway responde. | — |
| `503 DATABASE_NOT_READY` | El archivo de `DB_PATH` todavía no existe, no es la base de datos de este gateway o el usuario del contenedor no puede leerlo y escribirlo. | Ejecute `--status`: imprime el motivo. Los casos están en [Variantes del gateway](Gateway-Variants-es.md). |
| `503 GATEWAY_SERVICE_UNREACHABLE` | La base de datos está bien y el gateway no responde en `OMNIROUTE_URL`. Cualquier estado HTTP inferior a 500 cuenta como respuesta; el resultado se guarda en caché 30 s. | Corrija la dirección o arranque el gateway. |

---

## Log: `Nothing was written: the stored credential could not be decrypted with the key in use`

**Causa.** La clave en uso no es la que el gateway usó para cifrar; normalmente, una
`STORAGE_ENCRYPTION_KEY` que se escribió a mano o se generó en lugar de copiarse. No se escribe nada,
y `--once` sale con `1`. La misma causa produce `Encrypted refresh token (enc:v1) that the key in use
cannot decrypt: nothing was sent to the provider`. Una cuenta cuyos tokens siguen guardados en texto
plano recibe la misma línea cuando la clave en uso, o ninguna clave, no abre ninguno de los valores que
el gateway cifró en la tabla: el texto plano no demuestra ninguna clave, así que se pregunta al resto
de la tabla.

**Solución.** Deje la variable vacía, o defínala con la clave del propio gateway; nunca defina una
clave nueva en un volumen que ya tiene datos. De dónde se lee la clave, según el gateway:
[Variantes del gateway](Gateway-Variants-es.md).

---

## `... does not have the OmniRoute schema`

**Causa.** El archivo de `DB_PATH` es la base de datos de otro proyecto, o falta una tabla o una
columna que este sincronizador necesita. No se lee ni se escribe nada.

**Solución.** Apunte `DB_PATH` al `storage.sqlite` de un gateway compatible. La lista, y los mensajes
exactos, están en [Variantes del gateway](Gateway-Variants-es.md).

---

## `This gateway keeps its state in JSON files`

**Causa.** La carpeta de `DB_PATH` contiene los archivos de estado JSON de omniroute-rust y ningún
`storage.sqlite`. **Solución.** Ninguna: ese gateway no es compatible. Vea
[Variantes del gateway](Gateway-Variants-es.md).

---

## `No permission to read ...` o `No permission to access ...`

**Causa.** El usuario del contenedor no es el usuario propietario de los archivos del gateway; el
mensaje nombra los dos uid. **Solución.** Ponga en `user:` del servicio del sincronizador el uid del
proceso del gateway (`"1000:1000"` en el ejemplo). Con un archivo que se puede leer pero no escribir,
`--status` lista las conexiones y sale con `1`, `/healthz` responde `503 DATABASE_NOT_READY` y toda
escritura falla.

---

## `Recovery credential generated ..., but it could not be written`

**Causa.** El proceso no puede escribir en `DATA_DIR` (por defecto, la carpeta de `DB_PATH`). La
credencial de recuperación existe solo hasta que termina el proceso y no se puede leer.

**Solución.** Dé al servicio un `user:` que pueda escribir allí, apunte `DATA_DIR` a una carpeta en la
que pueda escribir o defina `DASHBOARD_RECOVERY_HASH`. `DATA_DIR` debe estar en el `environment:` del
servicio: el compose de ejemplo no la pasa desde `.env`.

---

## La tarjeta de modelos dice que la base de datos del gateway no guarda ningún modelo sincronizado

**Causa.** La tarjeta lee la lista que el gateway guarda en su base de datos (`key_value`, namespace
`syncedAvailableModels`), no `/v1/models`. Está vacía hasta que el gateway registra un modelo allí.

**Solución.** Nada en el sincronizador. heterion-router nunca guarda esa lista: vea
[Variantes del gateway](Gateway-Variants-es.md).

---

## Olvidé la contraseña del panel

Entre con el usuario `admin` y la **credencial de recuperación** como contraseña. El valor nunca se
escribe en el log; está en un archivo junto a la base de datos:

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

Para fijar el suyo en lugar de depender del generado, defina `DASHBOARD_RECOVERY_HASH` en `.env` y
recree el contenedor. Vea [Autenticación](Authentication-es.md).

---

## El panel se niega a cambiar la contraseña (`409 Conflict` en la API)

El servicio está en modo headless: `DASHBOARD_PASSWORD` está definida en el entorno, lo que convierte
al entorno en la fuente de verdad. Cámbiela allí y reinicie, o déjela vacía para devolver el control
al panel.

---

## No se escriben los archivos de log

El log en archivo es de mejor esfuerzo: el sincronizador nunca se niega a arrancar por él. Al arrancar
verá:

```
[LOG] Log file unavailable in /app/logs: [Errno 13] Permission denied: '/app/logs/omnirtksync.log'
```

Corrija los permisos del volumen, o apunte `LOG_DIR` a un sitio en el que se pueda escribir. Los
eventos siguen yendo a stdout mientras `LOG_TO_STDOUT=1`.

---

## Los sincronizadores se pelean por el mismo puerto

Escuchan en el **9090 dentro de su propio contenedor** por diseño. Solo difiere el puerto publicado en
el host: `9091` para 9RTKSync, `9092` para OmniRTKSync, `9093` para LiteLlmRTKSync. Si cambió
`WEB_PORT`, cámbielo solo en un contenedor: no hay motivo para que los puertos internos difieran.

---

## El gateway sigue omitiendo conexiones

Tres causas distintas que conviene distinguir:

- **Bloqueo por límite de tasa vencido.** El sincronizador limpia `rate_limited_until` una vez pasado
  su plazo; busque en **Logs** del programador `Expired rate-limit lock removed`. Un límite todavía en
  curso no se toca, y una renovación no lo limpia.
- **Un estado que decidió el gateway.** El sincronizador no restablece una cuenta que el gateway marcó
  como `banned`, `expired`, `deactivated` o `credits_exhausted`, ni una desactivada en el gateway.
  Corríjalo en el gateway.
- **Un error de interpretación del lado del gateway.** Los dos gateways upstream tenían un error por
  el que una expiración de credencial con ciertas formas desactivaba en silencio su propia renovación
  proactiva. Vea [Correcciones upstream](Upstream-Fixes-es.md).
