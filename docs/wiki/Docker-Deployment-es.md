# Guía de despliegue con Docker y Docker Compose

[English](Docker-Deployment.md) | [Português (Brasil)](Docker-Deployment-pt-BR.md) | Español

Ejecute **OmniRTKSync** y **OmniRoute** con Docker y Docker Compose.

---

## 1. Paquetes oficiales y versiones de imagen

Las imágenes Docker multiarquitectura oficiales (`linux/amd64` y `linux/arm64`) se publican en GitHub Container Registry (GHCR).

Use una etiqueta numérica para fijar una release o `:latest` para seguir la release estable más reciente. La etiqueta de la release actual está en la [última release en GitHub](https://github.com/pathbit/OmniRTKSync/releases/latest). Para fijar la versión en Compose, use la misma etiqueta numérica en su campo `image`.

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.2.1
docker pull ghcr.io/pathbit/omnirtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/omnirtksync:1.2.1
```

El manifiesto lista `linux/amd64` y `linux/arm64`. Su `Digest` debe coincidir con el valor de las notas de la release en GitHub.

Para volver atrás, descargue la etiqueta numérica desplegada antes.

---

## Actualización a 1.2.1

La versión 1.2.1 actualiza las acciones de GitHub que ejecutan las pruebas y publican las imágenes Docker.

Si usa la 1.2.0, conserve la configuración y los volúmenes de datos. Si usa una etiqueta numérica,
cámbiela por `1.2.1`. Después, descargue la nueva imagen y vuelva a crear el sincronizador.

---

## Actualización a 1.2.0

La 1.2.0 pasa a inglés los nombres de archivos, identificadores, rutas y herramientas. Las rutas, los
campos de formulario, los parámetros de consulta antiguos y el perfil de compose `tunel` siguen
funcionando. Esto puede requerir una acción de su parte:

- **Ejecute esto una vez, en este orden:** descargue la imagen nueva y después recree. Si usa el
  túnel, añada `--profile tunnel` al segundo comando.

  ```bash
  docker compose -f docker-compose.example.yml pull omnirtk-sync
  docker compose -f docker-compose.example.yml up -d --remove-orphans
  ```

  Sin el `pull`, Compose sigue ejecutando el `:latest` en caché, todavía la 1.1.0. Si fijó una
  etiqueta numérica, cámbiela antes a `1.2.0`. El servicio del túnel ahora es `omnirtk-tunnel`:
  `--remove-orphans` elimina el que se inició con el nombre antiguo, que si no mantendría el gateway
  público.
- **Vuelva a iniciar sesión.** Las sesiones abiertas terminan cuando se reinicia el contenedor.
- **Cambiaron las etiquetas de log.** `[FALHA]` ahora es `[FAILURE]`, `[SUCESSO]` es `[SUCCESS]`,
  `[PAINEL]` es `[DASHBOARD]`, los avisos llevan solo el nivel `[WARNING]` en lugar de `[AVISO]`, y
  la línea de comandos imprime `[ERROR]` en lugar de `[ERRO]`. Actualice cualquier alerta que busque
  las etiquetas antiguas.
- **Herramientas renombradas, sin alias:** `tools/testa_saida_de_rede` ahora es
  `tools/check_egress.sh`, y `tools/valida_docs` ahora es `tools/validate_docs.py`.
- **Los mensajes de log están en inglés.** La 1.1.0 los escribía en portugués: actualice las alertas
  que comparan el texto.
- **Los inicios de sesión fallidos se registran dos veces,** con las palabras nuevas y con las de la
  1.1.0 (`[LOGIN] credential refused on the form, from …` y
  `[LOGIN] credencial recusada no formulário, de …`), para que filtros como fail2ban sigan
  coincidiendo. Un filtro que coincida con cualquier línea `[LOGIN]` cuenta cada fallo dos veces.
- **Idioma.** Las instalaciones nuevas empiezan en inglés. Una instalación existente donde nadie
  eligió idioma sigue en portugués. La actualización se reconoce por los archivos
  que dejó la 1.1.0, que pueden ser solo su log: conserve las carpetas de datos y de logs, o
  puede empezar en inglés.

---

## Actualización a 1.1.0

Esto puede requerir una acción de su parte:

- **Los logins del host** llegan solo a la conexión de OmniRoute de la misma cuenta (mismo correo o refresh token), y las claves de API del host ya no se escriben: añádalas en OmniRoute.
- **Instalaciones nativas**: ahora `HOST_HOME` se usa tal cual. Quite `HOST_HOME=/host` de un entorno copiado de `.env.example`.
- **`--status`** sale con 1 cuando la base de datos se puede leer pero no escribir.
- **Clave de API obligatoria**: el compose de ejemplo rechaza el chat sin clave (`REQUIRE_API_KEY=true`). Cree una en OmniRoute para sus clientes.
- **Imágenes fijadas**: el compose de ejemplo ejecuta `cheaperinference/omniroute:3.8.56` (antes `diegosouzapw/omniroute:latest`) y `headroom:0.46.0`. Si el suyo ya ejecuta una release más nueva, conserve su etiqueta.
- **Nombre de host del panel.** Un panel al que se accede por un nombre con punto (`panel.example.com`) necesita ese nombre en `ALLOWED_HOSTS`. Las direcciones IP, los nombres sin punto y la dirección pública del inicio de sesión federado se siguen aceptando.
- **Los scripts que reutilizan una cookie de sesión** deben enviar `Origin` en sus POST, y un cambio de contraseña hecho con una sesión pide la contraseña actual. Los scripts que usan Basic Auth no necesitan nada.
- **Inicio local desactivado** (inicio de sesión federado): Basic Auth acepta solo la credencial de recuperación, ya no la contraseña local.

---

## 2. Inicio rápido con Docker independiente

Si ya tiene un gateway OmniRoute en marcha en su máquina o en la red:

```bash
docker run -d \
  --name omnirtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9092:9090 \
  -v omniroute_data:/app/data \
  -v "${HOME}:/host:ro" \
  -v omnirtksync_logs:/app/logs \
  -e DB_PATH=/app/data/storage.sqlite \
  -e LOG_DIR=/app/logs \
  -e OMNIROUTE_URL=http://host.docker.internal:20128 \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=your-secure-password \
  ghcr.io/pathbit/omnirtksync:latest
```

`omniroute_data` representa el volumen o la carpeta que contiene el `storage.sqlite` de su gateway;
el stack de ejemplo lo llama `omnirtksync-stack_omniroute_data`.

---

## 3. Despliegue en producción con Docker Compose

La configuración de producción estándar ejecuta OmniRoute (gateway) y OmniRTKSync (sincronizador) en una red interna de gestión aislada (`omnirtksync-net`) y en la red de inferencia compartida `rtk-inference-net`. Esa red es externa: créela una vez con `docker network create rtk-inference-net`, o el stack no arranca.

### Paso 1: preparar la configuración

```bash
cp .env.example .env
# Edite .env y configure INITIAL_PASSWORD, JWT_SECRET y DASHBOARD_PASSWORD
```

### Paso 2: levantar el stack

```bash
docker compose -f docker-compose.example.yml up -d
```

### Mapa de servicios y puertos

| Servicio | Nombre del contenedor | Puerto interno | Puerto publicado en el host | Propósito |
| :--- | :--- | :--- | :--- | :--- |
| **OmniRoute** | `omnirtk-router` | `20128` | `127.0.0.1:8082` | API y administración del gateway |
| **OmniRTKSync** | `omnirtk-sync` | `9090` | `127.0.0.1:9092` | Panel del guardián y healthz |
| **Headroom** *(opcional)* | `omnirtk-headroom` | `8787` | `127.0.0.1:8787` | Proxy de compresión de tokens |

Acceso al panel: **http://localhost:9092**

El nombre de la imagen del gateway, la clave de cifrado y la línea `user:`, para OmniRoute y para sus forks y reescrituras, están en [Variantes del gateway](Gateway-Variants-es.md).

---

## 4. Headroom (opcional)

Headroom es un proxy que comprime lo que su herramienta de programación envía a OmniRoute. Inicie su
perfil y apunte la herramienta a `http://127.0.0.1:8787/v1` con su clave de OmniRoute:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

---

## 5. Acceso remoto

Los puertos están ligados a `127.0.0.1`. Lea [Acceso remoto](Remote-Access-es.md) antes de activar
cualquiera de los perfiles: en el orden equivocado, cualquiera que llegue a la dirección puede gastar
sus saldos de LLM.

```bash
# Cloudflare: sin TUNNEL_TOKEN, un túnel rápido; `docker logs omnirtk-tunnel` muestra la dirección
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: se une a su tailnet con TS_AUTHKEY y no publica nada en ella
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Para esta página no se ejecutó el perfil `tailnet`.

---

## 6. Healthchecks y monitorización de contenedores

Verifique el estado de todos los servicios:

```bash
docker compose -f docker-compose.example.yml ps
```

El sincronizador expone `/healthz` en el puerto 9090 (9092 en el host):
- `OK` (HTTP 200): la base de datos del gateway es utilizable y escribible, y el gateway responde.
- `DATABASE_NOT_READY` (HTTP 503): no hay una base de datos utilizable en `DB_PATH` (no existe, es de otro proyecto o el usuario del contenedor no puede escribir en ella).
- `GATEWAY_SERVICE_UNREACHABLE` (HTTP 503): el gateway no responde en `OMNIROUTE_URL`.

Causas y soluciones: [Solución de problemas](Troubleshooting-es.md#healthz-responde-503).
