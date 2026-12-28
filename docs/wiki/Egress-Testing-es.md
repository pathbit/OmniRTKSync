# Probar desde dónde sale realmente el tráfico

[English](Egress-Testing.md) | [Português (Brasil)](Egress-Testing-pt-BR.md) | Español

Vincular una cuenta a un proxy es fácil de configurar y difícil de verificar. El panel muestra la
vinculación, la prueba del pool dice OK, y nada de eso responde a la pregunta que importa: **cuando
el proxy se cae, ¿el gateway se detiene, o sale en silencio en directo, por la dirección de la propia
máquina, llevando el token de la cuenta?**

La diferencia entre esas dos respuestas es la diferencia entre aislamiento y apariencia de
aislamiento. Esta página es un banco de pruebas que la responde empíricamente.

---

## El banco de pruebas

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Tres contenedores, ninguno de los cuales toca internet:

| Contenedor | Dirección | Función |
| :--- | :--- | :--- |
| `omnirtk-proxy-a` | `10.77.32.11` | un proxy HTTP |
| `omnirtk-proxy-b` | `10.77.32.12` | un segundo, para distinguir «pasó por *un* proxy» de «pasó por *este* proxy» |
| `omnirtk-echo` | `10.77.32.20` | el árbitro: responde con la dirección de origen que vio |

El árbitro es lo que hace esto verificable. Devuelve JSON:

```json
{"seen_from": "10.77.32.11", "via": "1.1 squid/6.13", "forwarded_for": "10.77.32.2"}
```

`seen_from` es lo esencial: sin adivinar, sin servicios de IP de terceros, sin depender de la suerte
de la red.

## Qué comprueba el script

1. **Línea base**: sin proxy, el árbitro ve la dirección de la máquina.
2. **A través de un proxy**: el árbitro ve la dirección del *proxy*.
3. **Dos proxies, dos direcciones**: lo que hace posible una dirección por cuenta.
4. **Proxy caído**: la petición debe **fallar**. Si aun así tiene éxito, salió en directo, y esa es
   la fuga silenciosa.
5. **Proxy de vuelta**: la salida regresa con él.

El paso 4 es el único que separa el aislamiento de su apariencia.

## Apuntarlo a un gateway real

El script tal como se distribuye usa `curl`, que verifica el propio banco. Para medir la decisión del
**gateway**, configure el proxy en el gateway y deje que él haga la petición:

```bash
# 1. ponga el gateway en la red del banco
docker network connect omnirtk-egress-net <gateway-container>

# 2. inicie sesión: la API de administración del gateway responde 401 sin sesión
curl -s -c cookies.txt -X POST http://127.0.0.1:8082/api/auth/login \
  -H 'Content-Type: application/json' -d '{"password":"<INITIAL_PASSWORD>"}'

# 3. registre el proxy con la API del propio gateway
curl -s -b cookies.txt -X POST http://127.0.0.1:8082/api/settings/proxies \
  -H 'Content-Type: application/json' \
  -d '{"name":"bench","type":"http","host":"10.77.32.11","port":3128}'

# 4. vincúlelo a una conexión del gateway (ids: paso 3 y GET /api/providers)
curl -s -b cookies.txt -X PUT http://127.0.0.1:8082/api/settings/proxies/assignments \
  -H 'Content-Type: application/json' \
  -d '{"scope":"account","scopeId":"<connection-id>","proxyId":"<proxy-id>"}'

# 5. observe el log del proxy mientras fluye tráfico
docker logs -f omnirtk-proxy-a
```

Estas son las peticiones que OmniRoute 3.8.56 aceptó. A un cuerpo con `proxyUrl`, `isActive` o
`strictProxy` responde `400`, `Unrecognized keys`.

Una línea como `10.77.32.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` es la dirección del
contenedor del gateway pasando por el proxy: la vinculación funciona.

Después detenga el proxy y vuelva a enviar tráfico. **Si la petición sigue teniendo éxito, el gateway
recurrió a la conexión directa.**

## Qué se midió aquí

Contra OmniRoute 3.8.56 (medido el 2026-12-25). Las funciones del banco se reconstruyeron en redes
Docker internas, con un proveedor falso como árbitro; el archivo compose y el script de arriba no se
ejecutaron contra el gateway, y no se llamó a ningún proveedor real:

- la vinculación de la cuenta funciona: el árbitro vio la dirección del proxy, y el proxy registró un
  `CONNECT` procedente del contenedor del gateway;
- con el proxy detenido, la **vía del chat** falló: `502` con
  `Proxy request failed: fetch failed (cause EHOSTUNREACH)`, y después `503` con
  `[Proxy Fast-Fail] Proxy unreachable`. El árbitro no vio nada: sin recurrir a la conexión directa;
- la **vía de prueba del proxy** del gateway, `POST /api/settings/proxy/test`, informa del proxy
  muerto: `{"success":false,"error":"Error: connect EHOSTUNREACH …"}`. Con el proxy en marcha también
  respondió `"success":false`, con `Connection timeout (10s)`: la prueba pidió al proxy
  `api64.ipify.org`, que el banco interno rechaza. Aquí solo el texto del error distingue los dos
  casos;
- con el proxy de vuelta, el tráfico volvió a salir por él.

Eso fue con el proveedor en un rango no privado (`203.0.113.0/24`, reservado para documentación) y
el proxy en ese rango o en uno privado (`10.77.33.0/24`). Lo que cambió el resultado fue la dirección
del proveedor: con el proveedor en el rango privado, el gateway llegó a él **directamente**, con el
proxy en marcha o detenido y en cualquiera de los dos rangos, mientras su propio log
(`GET /api/usage/proxy-logs`) registraba cada una de esas peticiones bajo el proxy de la cuenta.

Así que: **pruebe la vía por la que pasa su tráfico y lea la respuesta en el destino.** El log del
propio gateway no es esa respuesta.
