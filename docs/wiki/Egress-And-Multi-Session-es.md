# Varias sesiones en una cuenta: desde dónde sale el tráfico

[English](Egress-And-Multi-Session.md) | [Português (Brasil)](Egress-And-Multi-Session-pt-BR.md) | Español

Los proveedores permiten que una cuenta mantenga varias sesiones simultáneas. Lo que causa
problemas no es el número de sesiones, sino **cómo se ven desde fuera**. Cuando un gateway reparte
muchas cuentas a través de una sola máquina, todas muestran la misma dirección de origen, y ese
patrón es lo que llama la atención.

Esta página documenta lo que el gateway ya le da para controlarlo y lo que el sincronizador muestra
al respecto. Cada detalle de esquema de abajo se leyó de las imágenes `decolua/9router` y
`diegosouzapw/omniroute` en ejecución; cada sección nombra el gateway que describe.
Nada de esto es una afirmación sobre la política de ningún proveedor, que no podemos verificar y no
repetimos.

---

## Lo que OmniRoute ya modela

Tres tablas, todas presentes en el esquema distribuido:

| Tabla | Qué guarda |
| --- | --- |
| `proxy_registry` | Los endpoints de salida: `host`, `port`, `username`, `password`, `region`, `country_code`, más los medidos `latency_ms`, `quality_score`, `anonymity` y `google_access`. |
| `proxy_assignments` | La vinculación: `proxy_id`, `scope`, `scope_id`, `position`. Única sobre `(scope, scope_id, proxy_id)`. |
| `proxy_scope_rotation` | Por scope: `strategy`, `cursor`, `sticky_window_minutes`, `rotated_at`. |

`scope` toma tres valores en el código: **`global`**, **`provider`** y **`account`**. Otros dos
interruptores viven en la propia fila de la conexión: `provider_connections.proxy_enabled` y
`per_key_proxy_enabled`.

### La propiedad que importa

El selector acorta camino cuando un scope se resuelve en exactamente un proxy: con una sola entrada,
se devuelve directamente, sin consultar la rotación.

Eso le da la disposición que busca sin maquinaria adicional:

> **Un proxy asignado en `scope='account'` para un id de conexión dado = esa cuenta sale siempre por
> esa dirección.**

Medido en OmniRoute 3.8.56, se cumplió para un proveedor en una dirección no privada, y la petición
falló cuando el proxy estaba caído. A un proveedor en un rango privado se llegó directamente, con el
proxy en marcha o detenido. La medición está en [Pruebas de salida de red](Egress-Testing-es.md).

Donde *sí* interviene la rotación, `sticky_window_minutes` mantiene la misma elección durante una
ventana; el valor por defecto que se guarda al crear una fila de scope es de **30 minutos**.
La rotación es lo contrario de lo que se quiere por cuenta: hace que una cuenta aparezca desde varias
direcciones con el tiempo.

### Cómo configurarlo

Con las pantallas y la API del propio OmniRoute; el sincronizador nunca escribe aquí:

1. Registre cada salida en la pantalla **Settings → Proxies** del propio OmniRoute (`/api/settings/proxies`, la API del gateway, no la de este panel).
2. Vincule una a la conexión eligiendo el scope de **cuenta**, para que la asignación quede con
   `scope='account'` y `scope_id` igual al id de la conexión.
3. Active `proxy_enabled` en esa conexión.
4. Deje exactamente **un** proxy en ese scope. Una sola entrada significa sin rotación.

Verificación, sin salir de la máquina:

```sql
SELECT c.name,
       COALESCE(NULLIF(r.name,''), r.host || ':' || r.port) AS egress
FROM provider_connections c
LEFT JOIN proxy_assignments a ON a.scope = 'account' AND a.scope_id = c.id
LEFT JOIN proxy_registry    r ON r.id = a.proxy_id
ORDER BY c.name;
```

Cualquier fila con `egress` NULL comparte la dirección del host con todas las demás filas así.

---

## Qué modela 9Router

9Router guarda los pools en la tabla `proxyPools` y la vinculación **dentro de la conexión**, bajo
`providerSpecificData`:

- `proxyPoolId`: por qué pool sale esta conexión;
- `connectionProxyEnabled`: el interruptor por conexión, que debe ser `true`.

Mismo principio, otro almacenamiento: la vinculación pertenece a la conexión y no a una tabla de
asignaciones aparte.

---

## Qué muestra el sincronizador

El panel muestra la vinculación en **solo lectura**, por conexión:

- **salida propia**: la cuenta tiene su propia salida, y el panel la nombra;
- **comparte la dirección del gateway con N cuentas**: no hay vinculación. El aviso aparece a partir
  de la segunda cuenta en esa situación; una sola muestra **dirección del gateway (única cuenta)**;
- **salida desconocida**: la base de datos no trae información de proxy para la cuenta.

El sincronizador nunca crea, edita ni elimina un proxy, una asignación o una estrategia de rotación.
Lee y le dice lo que encontró. El enrutamiento sigue siendo del gateway, el único componente que
puede aplicarlo de verdad a una petición.

---

## Tailscale: qué resuelve y qué no

Tailscale es una forma de *obtener* direcciones de salida; no sustituye a la vinculación anterior.

- Un **exit node** da al host del gateway una dirección de salida estable, la del nodo. Útil cuando
  quiere una dirección conocida y estable en lugar de la que le asigne su proveedor de internet. Pero
  es **una sola dirección para todo el host**: con varias cuentas en un gateway, todas la siguen
  compartiendo. Un exit node por sí solo no separa cuentas.
- **Varios exit nodes** sí las separan, pero solo si cada cuenta está vinculada a uno distinto, y esa
  vinculación es exactamente la asignación `scope='account'` descrita arriba. Tailscale aporta las
  direcciones; OmniRoute decide qué cuenta usa cuál.
- `--advertise-exit-node` y `--exit-node` son ajustes por host. Para enrutar por cuenta sigue
  haciendo falta un endpoint HTTP/SOCKS por nodo, registrado en `proxy_registry` igual que cualquier
  otra salida.

Lo mismo vale para cualquier proveedor de direcciones: un VPS, un proxy residencial, un segundo
enlace. Lo que separa las cuentas es la vinculación por cuenta, no la tecnología que produjo la
dirección.

### Valores razonables por defecto

- Una salida por cuenta cuando varias cuentas del mismo proveedor viven en un mismo gateway.
- Prefiera **la estabilidad a la rotación** en una cuenta con nombre: una cuenta cuya dirección
  cambia cada pocos minutos parece menos una persona, no más.
- Mantenga la salida y la cuenta en la misma región cuando el proveedor sea sensible a la región;
  `proxy_registry.country_code` está para eso.
- Revise `google_access` en la fila del registro antes de vincularle una conexión respaldada por
  Google: la columna existe porque no toda salida puede llegar a Google.
