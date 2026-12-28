# OmniRTKSync

[English](Home.md) | [Português (Brasil)](Home-pt-BR.md) | Español

**OmniRoute Universal Token & Connection Synchronizer**: un guardián de alta disponibilidad para
gateways [OmniRoute](https://github.com/cheaper-inference/OmniRoute). Mantiene vivas las cuentas
OAuth, repara los formatos de credenciales que el gateway no puede leer, limpia los bloqueos por
límite de tasa vencidos e informa exactamente por qué cada conexión se renovó o no.

La fuente de estas guías es [`docs/wiki/`](https://github.com/pathbit/OmniRTKSync/tree/main/docs/wiki) en el repositorio principal. Para actualizarlas, abra allí un pull request. GitHub Actions las republica cuando los cambios llegan a `main` una vez inicializada la Wiki.

---

## Páginas

| Página | Qué cubre |
| :--- | :--- |
| [Instalación](Installation-es.md) | Docker Compose y entorno virtual local |
| [Despliegue con Docker](Docker-Deployment-es.md) | Docker run, Compose, Headroom, túnel, Tailscale |
| [Variantes del gateway](Gateway-Variants-es.md) | OmniRoute, sus forks y reescrituras: cuáles funcionan y las líneas que hay que definir en cada uno |
| [Configuración](Configuration-es.md) | Todas las variables de entorno |
| [Panel](Dashboard-es.md) | El panel generado en el servidor, el selector de idioma, los logs del cron |
| [Autenticación](Authentication-es.md) | Credenciales, modo headless, recuperación de emergencia |
| [Inicio de sesión federado](Single-Sign-On-es.md) | Entrada con proveedor de identidad y recuperación para el panel |
| [Logs](Logging-es.md) | Log persistente en archivo, rotación, retención de 30 días |
| [Arquitectura](Architecture-es.md) | Cómo habla el motor de sincronización con la base de datos de OmniRoute |
| [Acceso remoto](Remote-Access-es.md) | Túnel, Tailscale y lo que debe estar activado antes de cualquiera de los dos |
| [Pruebas de salida de red](Egress-Testing-es.md) | Un banco que demuestra desde dónde sale realmente el tráfico |
| [Salida de red y multisesión](Egress-And-Multi-Session-es.md) | Por qué el riesgo está en varias cuentas compartiendo una dirección de salida, y qué modela el gateway |
| [Licencias y capacidad](Licensing-And-Capacity-es.md) | Cuántas suscripciones para cuántos desarrolladores: la fórmula, la demanda medida y el divisor que nadie publica |
| [Solución de problemas](Troubleshooting-es.md) | Síntomas concretos y qué significan en realidad |
| [Correcciones upstream](Upstream-Fixes-es.md) | Errores encontrados en los gateways y los parches enviados upstream |

---

## El proyecto hermano

Si usa el [9Router](https://github.com/decolua/9router) original en lugar de OmniRoute, use
[9RTKSync](https://github.com/pathbit/9RTKSync), que apunta al esquema con columna JSON de ese
gateway. Los dos proyectos comparten el mismo contrato de panel, logs, autenticación y
configuración; solo difieren la capa de base de datos y el conjunto de proveedores. Para un proxy
[LiteLLM](https://github.com/BerriAI/litellm) hay un tercer hermano,
[LiteLlmRTKSync](https://github.com/pathbit/LiteLlmRTKSync): comparte el código de autenticación,
sesión y logs, pero lee la API administrativa del proxy y nunca escribe en el gateway.

Los tres sincronizadores escuchan en el **puerto 9090 dentro de su contenedor**. Los puertos
publicados en el host difieren para que puedan convivir: `9091` para 9RTKSync, `9092` para
OmniRTKSync, `9093` para LiteLlmRTKSync.

---

## Licencia

MIT; vea [LICENSE](https://github.com/pathbit/OmniRTKSync/blob/main/LICENSE).

Creado por [Pathbit](https://www.pathbit.com.br/).
