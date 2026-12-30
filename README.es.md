# OmniRTKSync · OmniRoute Universal Token & Connection Synchronizer

[English](README.md) | [Português (Brasil)](README.pt-BR.md) | Español

[![CI](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/OmniRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Fomnirtksync-blue)](https://github.com/pathbit/OmniRTKSync/pkgs/container/omnirtksync)

**OmniRTKSync** mantiene en funcionamiento las cuentas de un gateway
[OmniRoute](https://github.com/cheaper-inference/OmniRoute). Renueva los tokens OAuth antes de que
expiren, reescribe las fechas de expiración que el gateway no puede leer, elimina los bloqueos por
límite de tasa ya vencidos y muestra por qué cada cuenta se renovó o no.

Proyectos hermanos: [9RTKSync](https://github.com/pathbit/9RTKSync) para 9Router y
[LiteLlmRTKSync](https://github.com/pathbit/LiteLlmRTKSync) para LiteLLM.

## Funciones

- **Esquema nativo.** Trabaja directamente sobre la tabla `provider_connections` del gateway en
  `storage.sqlite`, incluidas las credenciales que el gateway cifra (`enc:v1`). La ruta se detecta
  cuando `DB_PATH` no está definida.
- **Renovación OAuth.** Las cuentas de Google Antigravity, y las de Gemini CLI conservadas de un
  gateway anterior, se renuevan 15 minutos antes de expirar (`REFRESH_MARGIN`). Las claves de API
  del host se comparan, nunca se escriben.
- **Bloqueos por límite de tasa.** Un `rate_limited_until` vencido se limpia; un límite en curso no
  se toca.
- **Panel.** Generado en el servidor, en el puerto `9090` del contenedor, publicado en
  `127.0.0.1:9092`.

## Inicio rápido

Necesita [Docker con Compose](https://docs.docker.com/compose/install/) y [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/OmniRTKSync.git
cd OmniRTKSync
cp .env.example .env    # complete INITIAL_PASSWORD y JWT_SECRET
docker network create rtk-inference-net    # una vez; omítalo si ya existe
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Abra `http://127.0.0.1:9092`. `/healthz` responde 200 cuando OmniRoute está listo y accesible.

Qué forks y reescrituras de OmniRoute funcionan, el nombre de la imagen y de dónde sale la clave de
cifrado: [Variantes del gateway](docs/wiki/Gateway-Variants-es.md).

## Inicio de sesión

Usuario `admin` (o `DASHBOARD_USER`), contraseña `DASHBOARD_PASSWORD` del `.env`. No hay contraseña
de fábrica: si está vacía, lea la credencial de recuperación y defina una contraseña en la pantalla
([Autenticación](docs/wiki/Authentication-es.md)):

```bash
docker exec omnirtk-sync cat /app/data/.dashboard_recovery
```

## Imágenes

```bash
docker pull ghcr.io/pathbit/omnirtksync:1.2.2
docker pull ghcr.io/pathbit/omnirtksync:latest
```

Una etiqueta numérica fija una versión; `:latest` sigue la versión estable más reciente. La
[última release en GitHub](https://github.com/pathbit/OmniRTKSync/releases/latest) indica la versión
y el digest. [`docker-compose.example.yml`](docker-compose.example.yml) es el stack para copiar. Para
añadir el sincronizador a un gateway que ya tiene en marcha, copie su servicio `omnirtk-sync`: mismo volumen de datos y `user:`, `DB_PATH`, `OMNIROUTE_URL` y la `STORAGE_ENCRYPTION_KEY` del gateway.

## Documentación

Empiece por el [inicio de la wiki](docs/wiki/Home-es.md): instalación, todas las variables de
entorno, el panel, el inicio de sesión, los logs y la solución de problemas. Si actualiza desde la
1.1.0, descargue la imagen nueva (`pull`) antes de `up -d --remove-orphans` y lea
[Actualización a 1.2.0](docs/wiki/Docker-Deployment-es.md#actualización-a-120).

## Desarrollo

Requiere Python 3.10 o posterior. La CI prueba automáticamente las dos versiones menores estables más recientes de Python que aún tienen soporte.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

Para ejecutarlo en local, apunte `OMNIROUTE_URL` a su gateway, defina `WEB_HOST=127.0.0.1` y quite `DB_PATH`, `HOST_HOME` y `LOG_DIR`. Después:

```bash
OmniRTKSync --status --db-path /path/to/storage.sqlite
OmniRTKSync --once --db-path /path/to/storage.sqlite
OmniRTKSync --daemon --db-path /path/to/storage.sqlite
```

`docker-compose.test.yml` es un banco de pruebas en vivo (un gateway real más el sincronizador). Para comprobar una imagen construida: `pip install ".[test]"`, `docker build -t omnirtksync:test .` y después
`TEST_DOCKER_IMAGE=omnirtksync:test python3 -m unittest tests/test_container.py`.

Herramientas para agentes: [recursos de AgentDevKit](.pbai4devs/README.md),
[selección del proyecto](.pbai4devs/project.json), [guía](docs/agent-tools.es.md).

## Contribuir

- `main` es la única rama y está protegida: abra un pull request desde un fork y espere al CI.
- Los commits llevan la identidad de la persona que contribuye. Los agentes de código nunca firman
  commits ni añaden atribución de agente.
- Informe errores y pida proveedores en [GitHub Issues](https://github.com/pathbit/OmniRTKSync/issues).
- Gateway original: [OmniRoute en GitHub](https://github.com/cheaper-inference/OmniRoute).

## Licencia

MIT. Vea [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

Desarrollado con ❤️ por [Pathbit](https://www.pathbit.com.br/)
