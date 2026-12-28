# Panel

[English](Dashboard.md) | [Português (Brasil)](Dashboard-pt-BR.md) | Español

El panel se **genera en el servidor**. El HTML llega con los datos ya incrustados; el navegador nunca
consulta la base de datos SQLite, y la página funciona con JavaScript desactivado. jQuery y
Bootstrap solo aportan comodidad: modales, el desplegable y deshabilitar un botón tras pulsarlo.

Accesible en **http://localhost:9092** (puerto interno 9090), detrás del formulario `/login`; los
clientes que no piden HTML usan HTTP Basic Auth.

---

## Disposición

| Sección | Qué muestra |
| :--- | :--- |
| Aviso de seguridad | Solo mientras no se haya definido una contraseña, desde la pantalla o con `DASHBOARD_PASSWORD`. |
| Tarjetas de métricas | Conexiones totales, cuentas OAuth, claves de API, combos registrados. |
| Tarjeta del gateway | URL del gateway, estado HTTP, latencia, resumen de la base de datos, **Probar conexión**. |
| Tarjeta del programador | Estado, próxima ejecución, tokens renovados, último resultado, **Logs**. |
| Tabla de conexiones | Proveedor, nombre, tipo, salud, validez restante, **Detalles** (botón que abre el modal con el diagnóstico de la renovación). |
| Combos de resiliencia | Los combos registrados y su cascada de modelos. |
| Modelos registrados | Lo que OmniRoute ha sincronizado: vacío hasta que se sincronicen allí los modelos de una conexión. |

---

## Actualización

Cada control es una petición HTTP real que redirige de vuelta a la página recién generada
(POST-Redirect-GET), así que lo que ve tras una acción es el estado nuevo, nunca uno en caché.

| Control | Efecto |
| :--- | :--- |
| **Sincronizar ahora** | Dispara de inmediato un ciclo del programador y después informa qué cambió. La ejecución queda en el historial junto a las automáticas. |
| **Probar conexión** | Invalida la caché de 30 s de la sonda y llama de verdad al gateway. |

La página se sirve con `Cache-Control: no-store, must-revalidate`, así que recargar en el navegador
siempre llega al servidor.

---

## Diagnóstico de la renovación

Cada conexión dice por qué se renovó o no, en el modal que abre su botón **Detalles**:

| Diagnóstico | Significado |
| :--- | :--- |
| `Fuera del margen de 15 min: renovación prevista en ~9 min` | Sano. Al token todavía le falta mucho para expirar. |
| `Dentro del margen de 15 min: se renovará en el próximo barrido` | Toca renovar y se hará. |
| `Token expirado: se intentará renovar en el próximo barrido` | Ya venció: revise los logs del programador si persiste. |
| `Sin expiración registrada: se renovará en el próximo barrido` | El gateway no guardó ninguna expiración. |
| `La validez guardada no se puede leer` | El valor guardado no es una fecha; la fila muestra `Validez ilegible`. |
| `Clave estática: no expira, nada que renovar` | Proveedor de clave de API. |
| `La instancia local respondió con 4 modelo(s)` | Proveedor local, accesible. |
| `La instancia local no respondió al catálogo de modelos` | Proveedor local caído. |
| `No address stored for this connection: not checked` | Nada que sondear: el gateway guarda la dirección en otro sitio, o el proveedor no tiene ninguna. No se escribe nada. |

El margen viene de `REFRESH_MARGIN`.

Para una clave estática o una instancia local, la columna **Última renovación** y el modal de
detalles muestran cuándo se registró por última vez el resultado de su comprobación
(`Resultado registrado`). Un resultado que no cambió no se vuelve a escribir, así que la hora es la
del último cambio, o la de la prueba de conexión del propio OmniRoute, no la del último ciclo.

---

## Logs del programador

**Logs** en la tarjeta del programador abre el historial por ciclo. Cada entrada se despliega en las
acciones que produjo ese ciclo: renovaciones, autorreparaciones, errores del proveedor. Un ciclo que
falló se marca en rojo, tanto en la lista como con un distintivo en el propio botón.

Un ciclo sin nada que hacer se muestra exactamente así, en lugar de una pantalla vacía sobre la que
haya que adivinar.

El historial en memoria guarda los últimos ciclos; el registro duradero es el log en archivo (vea
[Logs](Logging-es.md)).

---

## Idioma

Las instalaciones nuevas empiezan en **inglés**; **Português** y **Español** están en el menú de la
bandera. Una instalación actualizada desde la 1.1.0 en la que nadie había elegido idioma sigue en
portugués. La elección se guarda en `ui_prefs.sqlite`, una base de datos propia del sincronizador,
nunca en la del gateway; el navegador conserva una copia en una cookie y en su propio almacenamiento.
Una traducción que falte recurre al inglés.

---

## Proveedores locales

Una instancia de Ollama, vLLM o LM Studio se reconoce como **Local**, incluso con una clave de API de
fachada, y su fila muestra el `baseUrl` y los modelos que la instancia sirve realmente, descubiertos
mediante `/api/tags` o `/v1/models`.

Una instancia que deja de responder se marca `unreachable` y muestra el distintivo **Inaccesible**,
en lugar de darse por sana.

Una conexión sin clave ni token se sondea en la dirección que tenga, sea cual sea. Aparece como
**Local** cuando esa dirección es `localhost`, `127.0.0.1`, `0.0.0.0`, `::1`,
`host.docker.internal`, un nombre `.local` o un nombre de host de una sola palabra, como un servicio
de Docker (`http://ollama:11434`).

---

## Seguridad

Nunca se dibuja ningún access token, refresh token ni clave de API. Publique el puerto solo en
`127.0.0.1`; vea [Autenticación](Authentication-es.md#endurecimiento).

---

## Endpoints JSON

Se mantienen para automatización; el propio panel no los usa.

| Endpoint | Método | Propósito |
| :--- | :--- | :--- |
| `/healthz` | GET | Sonda de salud sin autenticación: `200 OK`, `503 DATABASE_NOT_READY` o `503 GATEWAY_SERVICE_UNREACHABLE`. Qué significa cada una está en [Solución de problemas](Troubleshooting-es.md#healthz-responde-503). |
| `/api/status` | GET | Estado en JSON. `status` es siempre `online`; `gatewayReachable` dice si el gateway responde (`true`, `false`, o `null` cuando no hay ninguna dirección de gateway definida). |
| `/api/cron-status` | GET | Estado e historial del programador. |
| `/api/sync` | POST | Dispara una pasada de sincronización. |
| `/api/cron-run` | POST | Dispara un ciclo del programador. |
