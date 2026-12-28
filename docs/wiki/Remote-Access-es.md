# Acceso remoto: túnel, Tailscale y qué va primero

[English](Remote-Access.md) | [Português (Brasil)](Remote-Access-pt-BR.md) | Español

Llegar al gateway desde otra máquina (su portátil fuera de casa, un compañero, un teléfono) tiene
tres respuestas habituales. Se diferencian en quién puede llegar hasta usted, y el orden en que
activa las cosas decide si eso es seguro.

> **Esta página trata de ENTRAR.** Sacar el tráfico por una dirección elegida, para que cada cuenta
> tenga su propia IP de origen, es otro problema con otra respuesta: vea
> [Salida de red y multisesión](Egress-And-Multi-Session-es.md). Tailscale aparece en las dos páginas
> haciendo dos trabajos sin relación.

---

## Léalo antes de activar nada

El compose de ejemplo y el stack de pruebas (`docker-compose.test.yml`) definen
`REQUIRE_API_KEY=true`: la inferencia pide una clave creada en el panel del gateway.
Un puerto ligado a `127.0.0.1` deja fuera a otras máquinas, no a los contenedores de esta.

Antes de desactivar la clave, o de exponer el gateway, sepa lo que se midió en OmniRoute 3.8.56,
desde un segundo contenedor en la red del gateway y desde dentro del propio espacio de red del
gateway, con las mismas respuestas en ambos lados:

1. **La inferencia no necesita clave.** Con `REQUIRE_API_KEY=false` el gateway sirvió
   `POST /v1/chat/completions`, `/v1/responses`, `/api/v1/chat/completions`,
   `/chat/completions`, `/responses` y `/codex/responses` sin ninguna clave, y aceptó también una
   clave no válida. Con eso y el gateway en una URL pública,
   **cualquiera que se entere de la URL puede gastar sus cuentas**. Con `REQUIRE_API_KEY=true` todas
   respondieron `401`.
2. **`GET /v1/models` no demuestra nada.** Con el inicio de sesión del gateway activado respondió
   `401` con `REQUIRE_API_KEY` en `false` y en `true`; en `false`, el chat se estaba sirviendo sin
   clave.
3. **`REQUIRE_LOGIN` no tiene efecto en este gateway.** Con `INITIAL_PASSWORD` definida, que el
   compose de ejemplo exige, `/api/settings`, `/api/keys` y `/api/providers` respondieron `401` sin
   sesión con la variable en `true` y en `false`. Lo que decide es el ajuste `requireLogin` del propio
   gateway, guardado en su base de datos y activado por defecto. Desactivado allí
   (`POST /api/settings/require-login`), las mismas rutas respondieron `200` a un cliente sin sesión y
   `POST /api/keys` creó una clave: un gateway expuesto entrega su propia configuración.

Así que el orden no es una preferencia:

```
1. una contraseña elegida por usted + el requireLogin del gateway activado
2. REQUIRE_API_KEY=true             + una clave para sus herramientas
3. solo entonces, el túnel o Tailscale
```

Para servir chat sin clave solo en su propia máquina, ponga `REQUIRE_API_KEY` en `false` en
`docker-compose.example.yml`; una línea en `.env` no llega al gateway. El gateway guarda además esta
marca en su base de datos (`PUT /api/settings/feature-flags`), y el valor guardado allí prevalece sobre
la variable: guardado como `true` con la variable todavía en `false`, surtió efecto al instante;
guardado como `false` con la variable en `true`, el chat volvió a servirse sin clave, también tras un
reinicio.

---

## Ejecútelos como perfiles de Compose

OmniRoute 3.8.56 tiene controles de túnel propios (abajo), pero nada en el archivo compose registra lo
que activan. El compose de ejemplo declara el túnel y la tailnet como servicios opcionales:

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # URL pública a través de Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # solo su tailnet
```

Sin `--profile` no arranca ninguno. Siga antes el orden de arriba. Para esta página no se ejecutó
ninguno de los dos perfiles.

**Cloudflare.** Sin `TUNNEL_TOKEN` en `.env`, el servicio inicia un túnel rápido hacia el gateway, y
la dirección está en el log:

```bash
docker logs omnirtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esa dirección es nueva en cada arranque y pública para quien la tenga: sirve para una demo, no para
el uso diario. Con `TUNNEL_TOKEN` (un túnel con nombre creado en Cloudflare) la dirección es estable,
el destino es el configurado en el túnel y puede poner delante Cloudflare Access, que autentica antes
de que la petición llegue al gateway.

**Tailscale.** Cree una clave efímera en <https://login.tailscale.com/admin/settings/keys>, para que
el nodo salga de su tailnet cuando muera el contenedor, póngala en `.env` como `TS_AUTHKEY`, inicie
el perfil y lea el nombre del nodo:

```bash
docker exec omnirtk-tailnet tailscale status
```

El nodo se une a la tailnet y no publica ni el gateway ni el panel. Para tener en ella una dirección,
use la [Opción 2](#opción-2--tailscale-la-preferible).

---

## Opción 1 — túnel de Cloudflare

OmniRoute 3.8.56 tiene controles de túnel propios: la página Endpoint de su panel ofrece Cloudflare
Quick Tunnel, ngrok Tunnel y Tailscale Funnel. En la imagen probada `cloudflared` y `tailscale` no
están instalados, y aquí no se ejecutó la instalación que ofrecen esos controles. Para hacerlo sin
ellos, ejecute usted `cloudflared` contra el puerto publicado:

```bash
cloudflared tunnel --url http://127.0.0.1:8082
```

Imprime una dirección pública `https://…trycloudflare.com` que llega a su gateway sin abrir ningún
puerto en su router.

**Cuándo encaja:** necesita una URL accesible desde cualquier sitio, incluidos dispositivos que no
controla, y acepta que la dirección sea pública para quien la tenga.

**Qué hay que saber:**

- La URL es **pública**. No hay lista de autorizados: lo único entre internet y sus cuentas es el
  inicio de sesión del gateway y `REQUIRE_API_KEY`.
- La dirección cambia cada vez que se vuelve a activar el túnel, salvo que aporte su propio túnel con
  nombre de Cloudflare.
- Ejecutar usted mismo `cloudflared` significa que **nada comprueba antes el gateway**: el comando
  publica el gateway exactamente como está. Haga antes los pasos 1 y 2 del orden de arriba y la
  cuestión no se plantea.

---

## Opción 2 — Tailscale (la preferible)

Su máquina se une a su tailnet privada y el gateway queda accesible en una dirección `100.x.y.z`, o
en un nombre MagicDNS como `http://your-host:8082`.

**Cuándo encaja:** casi siempre. Solo los dispositivos que dio de alta en su tailnet pueden llegar al
gateway: la dirección no es pública y un extraño no tiene nada que encontrar.

**Configurarlo a mano:**

```bash
# 1. En el host que ejecuta el gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Averigüe la dirección que recibió
tailscale ip -4        # p. ej. 100.101.102.103

# 3. Publique el gateway en la interfaz de la tailnet en lugar de en loopback
#    (en el compose, sustituya 127.0.0.1 por la dirección de la tailnet)
ports:
  - "100.101.102.103:8082:20128"

# 4. Desde otro dispositivo que ya esté en la tailnet
curl http://100.101.102.103:8082/v1/models
```

Importa ligarlo a la dirección de la tailnet y no a `0.0.0.0`: `0.0.0.0` expone además el gateway a
la red local (la Wi-Fi de la cafetería, la VLAN de la oficina), que es justo lo que quería evitar.

**MagicDNS** lo hace legible: con él activado, `http://your-host:8082` funciona desde cualquier
dispositivo de la tailnet, y la dirección sobrevive a un cambio de IP.

---

## Opción 3 — su propio proxy inverso

Un VPS con Caddy o nginx delante, TLS terminado allí, y encima Basic Auth o mTLS. Más trabajo, y la
única opción que le permite poner su propia capa de autenticación delante del gateway en lugar de
depender de sus opciones.

Vale la pena cuando varias personas comparten un gateway y quiere logs de acceso y revocación por
persona, dos cosas que el inicio de sesión del propio gateway no le da.

---

## Cuál elegir

| | Túnel | Tailscale | Proxy inverso |
| :--- | :--- | :--- | :--- |
| Quién puede llegar | cualquiera con la URL | solo su tailnet | quien usted deje pasar |
| Configuración | un comando | 3 comandos | trabajo de verdad |
| Dirección estable | no (salvo con nombre) | sí (MagicDNS) | sí |
| Control en el panel del gateway (OmniRoute 3.8.56) | Cloudflare Quick Tunnel, ngrok Tunnel | Tailscale Funnel: ejecuta `tailscale funnel`, que no es la configuración de la Opción 2 | — |
| Valor por defecto sensato | para una demo puntual | **para el uso diario** | entornos compartidos o auditados |

---

## Después de exponerlo, revise qué expuso

```bash
# Desde otro dispositivo, SIN credenciales: ambos deben rechazar
curl -s -X POST https://<your-address>/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"x","messages":[{"role":"user","content":"ping"}]}'   # se espera "Authentication required"
curl -si https://<your-address>/api/settings | head -1   # se espera 401

# El panel del sincronizador no debe estar expuesto en absoluto
curl -si https://<your-address>:9092/       | head -1     # se espera conexión rechazada
```

La primera comprobación es a propósito una petición de chat. En OmniRoute 3.8.56
`GET /v1/models` respondió `401` mientras el chat se servía sin clave, y con
`REQUIRE_API_KEY=false` el estado del chat depende del modelo pedido (`200`, `404`, o un `401` que
dice `provider_not_configured`). Solo el mensaje `Authentication required` dice que se exige una
clave. La segunda comprobación pide una ruta de administración porque `/` respondió `307` con el
inicio de sesión del gateway activado y desactivado.

El panel de este sincronizador no tiene motivo para salir de la máquina: lee la base de datos del
gateway y muestra la salud de las credenciales. Mantenga su puerto en `127.0.0.1`. El perfil
`tunnel`, sin `TUNNEL_TOKEN`, apunta al gateway y no al panel; el panel solo necesita una dirección
pública estable para el [inicio de sesión federado](Single-Sign-On-es.md).

Si aun así lo expone, el inicio de sesión está preparado para ello: su propio formulario con cookie
de sesión, un tope de diez intentos por dirección cada cinco minutos (**429** con `Retry-After`), una
espera que se duplica en cada fallo y un desafío de clic en el formulario, que tras tres fallos
ningún cliente puede omitir. El formulario, el Basic Auth que usan los scripts y el inicio de sesión
federado tienen cada uno su propia ventana de diez. Cada credencial rechazada deja una línea
`[LOGIN]` en el log con la dirección, nunca el usuario ni la contraseña.

Cuando una dirección llena una ventana, esa puerta responde **429** a todo lo que venga de ella,
contraseña correcta y credencial de recuperación incluidas, hasta que menos de diez de sus intentos
tengan menos de cinco minutos. Un intento rechazado no se cuenta. Una sesión ya abierta sigue
funcionando. Detrás de un proxy inverso todos los visitantes llegan con la dirección del proxy:
liste el proxy en `TRUSTED_PROXIES` y el panel contará la dirección que el proxy declara en
`X-Forwarded-For`.

Un proxy tiene que hacer dos cosas más. Si termina TLS, haga que envíe `X-Forwarded-Proto: https`:
sin ello la cookie de sesión sale sin `Secure`, salvo que el inicio de sesión federado esté activado
y la petición llegue con el `Host` de su dirección pública. Y el panel solo responde a nombres que
conoce: ponga el nombre público en `ALLOWED_HOSTS`, o responde **421** (las direcciones IP, los
nombres sin punto y la dirección pública del inicio de sesión federado ya se aceptan).
