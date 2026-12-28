# Inicio de sesión federado: entrar con un proveedor de identidad

[English](Single-Sign-On.md) | [Português (Brasil)](Single-Sign-On-pt-BR.md) | Español

**Proveedores OIDC privados.** Por defecto, el panel se conecta directamente a direcciones HTTPS públicas. Para un proveedor interno, defina `OIDC_PRIVATE_ORIGINS` en el entorno del servicio con los orígenes exactos separados por comas (por ejemplo, `https://idp.interno:8443`). Incluya el protocolo y el puerto explícito, sin la ruta. Reinicie el servicio antes de la prueba. HTTP solo se permite en orígenes de bucle local indicados expresamente.

El panel puede aceptar una segunda forma de entrar: un proveedor de identidad que usted ya opera
(Google Workspace, Microsoft Entra ID, Okta, Keycloak) mediante **OpenID Connect**, o SAML 2.0 en
una imagen compilada con él. Es opcional y está apagado por defecto. El formulario local de usuario y contraseña se mantiene salvo que desactive
**Inicio local (Usuario y contraseña)** en Configuración.

> **Mantenga activado el formulario local.** Con **Inicio local** desactivado y un proveedor
> configurado, el formulario rechaza toda contraseña, incluida la credencial de recuperación. HTTP
> Basic, la puerta que usan los scripts, acepta entonces solo la credencial de recuperación. Si el
> proveedor de identidad queda inaccesible, la forma de volver al formulario es `SSO_DISABLED=1` en el
> entorno. Un panel cuya única puerta es el servidor de otro es un panel que usted pierde cuando ese
> servidor tiene una mala mañana.

---

## Qué cubre esta página

| Sección | Qué obtiene |
|---|---|
| [Antes de empezar](#antes-de-empezar) | el único requisito que lo rompe todo si se lo salta |
| [Activarlo](#activarlo) | la pantalla, campo por campo |
| [Google Workspace](#configurarlo-en-google-workspace) | un proveedor real, de principio a fin |
| [Entra ID y Okta](#entra-id-y-okta) | qué cambia en los otros dos |
| [Cuando el proveedor se cae](#cuando-el-proveedor-se-cae) | cuatro formas de volver a entrar, por orden de esfuerzo |
| [Qué se comprueba a la vuelta](#qué-se-comprueba-a-la-vuelta) | la lista, y por qué está cada punto |
| [SAML 2.0](#saml-20) | compilación opcional del contenedor y configuración de Keycloak |

---

## Antes de empezar

**El panel necesita una dirección pública estable.** El inicio de sesión federado envía el navegador
al proveedor y lo hace volver a una dirección que usted registró allí de antemano. Si esa dirección
cambia, cada intento de entrar termina con el proveedor negándose a volver.

Esto descarta el túnel rápido de Cloudflare, que obtiene un nombre de host nuevo en cada arranque:
vea [Acceso remoto](Remote-Access-es.md). Use una de estas opciones:

- un túnel de Cloudflare **con nombre**, con un nombre de host propio;
- **Tailscale**, usando el nombre estable de la máquina en su tailnet;
- cualquier proxy inverso delante del panel con un nombre fijo.

Lo que elija será la **dirección pública del panel** en el formulario, y el panel construye la
dirección de retorno a partir de ella, nunca a partir de la cabecera `Host` que envía el navegador,
porque esa cabecera la elige quien hace la petición.

---

## Activarlo

Entre con su contraseña local y pulse **Configuración** en la barra superior. La ventana tiene dos
pestañas, OpenID Connect y SAML 2.0.

| Campo | Qué se pone en él |
|---|---|
| Dirección pública del panel | `https://panel.example.com`: exacta, sin barra final |
| Dirección de retorno a registrar en el proveedor | se muestra, no se escribe. Cópiela en el proveedor |
| Emisor (issuer) | `https://accounts.google.com`, o lo que publique su proveedor |
| Identificador del cliente | de la aplicación que registre en el proveedor |
| Secreto del cliente | del mismo sitio. Solo escritura: vea abajo |
| Ámbitos | deje `openid email profile` salvo que sepa por qué cambiarlo |
| Dominios autorizados | `example.com,branch.example.com` |
| Correos autorizados | `boss@example.com` |
| Habilitar OpenID Connect (OIDC) | actívelo al final, con el resto ya relleno |
| Inicio local (Usuario y contraseña) | déjelo activado; vea la nota del principio |
| Su contraseña actual del panel | obligatoria, vea abajo |

Tres de ellos se comportan de formas que conviene conocer.

**El secreto de cliente nunca vuelve.** El campo muestra puntos cuando hay un secreto guardado y queda
en blanco en caso contrario. Guardar con él en blanco conserva el que ya está; solo se escribe, nunca
se lee. Vive en un archivo con modo `0600` junto a la credencial de recuperación, no en la base de
datos de preferencias. También puede definirlo en el entorno como `OIDC_CLIENT_SECRET`, y entonces el
entorno prevalece y el campo queda bloqueado, la misma regla que ya sigue `DASHBOARD_PASSWORD`.

**La lista de autorizados es obligatoria y no puede estar vacía.** «Entrar con Google» sin filtro
significa que cualquier cuenta de Google del planeta entra en su panel. El panel se niega a activar el
SSO con las dos listas en blanco, y se niega a completar un inicio de sesión si de algún modo las
encuentra en blanco más tarde.

**Se vuelve a pedir su contraseña actual del panel.** Ya ha iniciado sesión, así que parece una
molestia sin motivo. No lo es: si no, una sesión de ocho horas robada bastaría para apuntar el panel a
un proveedor hostil y añadir al atacante a la lista de autorizados, un acceso permanente que sobrevive
a que usted cambie la contraseña.

---

## Configurarlo en Google Workspace

1. Abra la consola de Google Cloud y elija (o cree) un proyecto.
2. **APIs & Services → OAuth consent screen.** Elija **Internal** si el panel es solo para personas de
   su Workspace; eso por sí solo impide que cuentas externas lleguen siquiera a la pantalla de
   consentimiento. Rellene el nombre de la aplicación y el correo de soporte.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID.**
   Tipo de aplicación: **Web application**.
4. En **Authorized redirect URIs**, pegue la *Dirección de retorno a registrar en el proveedor* que
   muestra el panel. Termina en `/sso/oidc/callback`. Debe coincidir carácter por carácter, incluidos
   `https` y el puerto si lo hay.
5. Guarde. Google muestra el ID de cliente y el secreto de cliente una sola vez: copie ambos en el
   panel ahora.
6. En el panel: emisor `https://accounts.google.com`, dominios autorizados = el dominio de su
   Workspace, **Habilitar OpenID Connect (OIDC)** activado, escriba su contraseña del panel y guarde.
7. Cierre la sesión y mire la pantalla de inicio de sesión. Debajo del formulario de contraseña hay
   ahora un botón **Entrar con accounts.google.com**.

Si el botón no aparece, el panel no pudo llegar al documento de descubrimiento del proveedor. Es un
problema de red, no de configuración: el panel oculta el botón a propósito en lugar de ofrecer una
puerta que no abre.

## Entra ID y Okta

La forma es la misma; solo cambian los nombres.

**Microsoft Entra ID**: registre una aplicación en *App registrations*, añada la dirección de retorno
como URI de redirección **Web**, cree un secreto en *Certificates & secrets* y use el emisor del enlace
*OpenID Connect metadata document* (tiene la forma
`https://login.microsoftonline.com/<tenant>/v2.0`). Péguelo sin la parte
`/.well-known/openid-configuration`.

**Okta**: cree una *OIDC / Web Application*, ponga la dirección de retorno como sign-in redirect URI y
use la URL de su organización como emisor (`https://your-org.okta.com`, o la URL del servidor de
autorización personalizado si usa uno).

En los dos, el emisor que escriba debe ser **exactamente** el valor que el proveedor declara como
`issuer` en sus propios metadatos. El panel compara ambos y se niega a continuar si difieren: esa
comprobación es la que impide que la respuesta de un proveedor se acepte como si viniera de otro.

---

## Cuando el proveedor se cae

Por orden de lo poco que tiene que hacer:

1. **Entre simplemente con su contraseña.** El formulario está mientras **Inicio local** esté
   activado. Es la respuesta casi siempre, y por eso ese interruptor debe seguir activado.
2. **La credencial de recuperación sigue funcionando.** `admin` más la credencial de recuperación entra
   por el mismo formulario, así que también solo mientras **Inicio local** esté activado. Vea
   [Autenticación](Authentication-es.md).
3. **Los scripts y la monitorización nunca pasan por el proveedor.** Todo lo que no pide HTML (`curl`,
   cron, su comprobación de disponibilidad) se autentica con Basic Auth: con la contraseña del panel, o
   solo con la credencial de recuperación mientras **Inicio local** esté desactivado.
4. **Apagarlo sin abrir el panel.** Defina `SSO_DISABLED=1` en el entorno y vuelva a levantar el
   servicio. Prevalece sobre lo que haya en la base de datos, no toca nada y se revierte quitando la
   variable. Úselo cuando el proveedor no solo va lento, sino mal: envía a la gente al sitio
   equivocado o rechaza un dominio que antes aceptaba.

Para apagarlo desde la pantalla: Configuración → desactive **Habilitar OpenID Connect (OIDC)** y
**Habilitar SAML 2.0** → escriba su contraseña del panel → guarde.

> **Una cosa que no es un error.** *Salir* borra solo la sesión del panel. Su sesión en el proveedor de
> identidad sigue abierta, así que el siguiente clic en el botón de SSO puede volver a entrar sin pedir
> nada. El cierre de sesión federado no está implementado en esta versión.

---

## Qué se comprueba a la vuelta

Cuando el proveedor devuelve el navegador, el panel rechaza en la primera cosa que no cuadra, y todo
rechazo produce **el mismo mensaje en pantalla**. Decirle si fue el state o la lista de autorizados
también le diría a un atacante hasta dónde llegó; el motivo real va al log.

| Qué se comprueba | Por qué está en la lista |
|---|---|
| Límite de tasa para la dirección | las rutas del inicio de sesión federado son públicas, así que tienen un tope propio, del tamaño del formulario; una página de otro sitio que incruste una de ellas recibe 403 |
| Cookie de estado firmada | el identificador aleatorio vincula el navegador al inicio de sesión pendiente |
| State de la URL igual al valor del servidor | evita el CSRF de inicio de sesión |
| Identificador de un solo uso | el servidor consume la solicitud en el primer retorno |
| Sin error y con un código presente | |
| Canje del código con PKCE | el panel envía el verificador directamente al endpoint de tokens del proveedor |
| `iss` igual al emisor configurado | hay un solo emisor OpenID Connect configurado, así que hay una sola respuesta correcta |
| `aud` contiene el ID de cliente | un token válido emitido para *otro* servicio no debe funcionar aquí |
| No expirado y emitido en los últimos cinco minutos | una tolerancia generosa convierte un plazo en decoración |
| Nonce igual al valor del servidor | vincula el token a este inicio de sesión |
| La información del usuario y el token describen al mismo sujeto | demuestra que el canje ocurrió de verdad |
| Correo confirmado por el proveedor | si no, una dirección sin verificar basta para entrar |
| Correo o dominio en la lista de autorizados | |

Solo entonces se emite una sesión: **la misma cookie firmada** que emite el formulario de contraseña,
con la misma vida de ocho horas y las mismas propiedades. No hay un segundo tipo de sesión. La lista de
autorizados se vuelve a leer en cada petición: quitar a una persona de ella, o apagar el inicio de
sesión federado, termina de inmediato la sesión abierta de esa persona. La sesión se emite para
`sso:<e-mail>`, y al guardar las credenciales del panel se rechaza un nombre de usuario local con esa
forma.

La página de llegada es una página real con una redirección dentro, y no una redirección HTTP: los
navegadores no llevan una cookie same-site estricta a través de una cadena de redirecciones iniciada en
otro sitio, y usted acabaría de vuelta en el formulario de inicio de sesión con una sesión
perfectamente válida. El destino es siempre la raíz del panel: ningún parámetro de la URL se usa nunca
como destino.

Cada uno de estos rechazos tiene una prueba que lo ejercita con una entrada mala, en
`tests/test_sso_oidc.py`.

---

## SAML 2.0

El panel usa el extra `saml` de Python. Construya el contenedor con el extra desde la raíz del
repositorio.

```bash
docker build --build-arg ENABLE_SAML=1 -t omnirtksync:saml .
```

Defina `image: omnirtksync:saml` para el servicio de sincronización en Compose. La imagen estándar
ofrece OIDC.

El [ejemplo de Keycloak con Docker](https://github.com/pathbit/9RTKSync/tree/main/examples/saml-keycloak) registra los tres paneles de prueba. En ese ejemplo, el descriptor del realm está en `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

En Keycloak, cree un cliente SAML con el entity ID del panel en `/sso/saml/metadata` y el endpoint POST en `/sso/saml/acs`. Active las firmas tanto de la respuesta como de la aserción, use un NameID con formato de correo y deje la aserción sin cifrar. Desactive **Client signature required** en este cliente. El panel envía su AuthnRequest por HTTP-Redirect. Copie del descriptor del realm el entity ID del IdP, la URL de SSO HTTP-Redirect y el certificado de firma. Introdúzcalos en el panel junto con su URL base y la lista de correos o dominios autorizados. Los operadores autenticados pueden descargar los metadatos del SP.

---

## Dónde se guarda todo

| Qué | Dónde | Por qué ahí |
|---|---|---|
| Emisor, ID de cliente, dirección pública, listas de autorizados | la base de datos de preferencias del panel, claves con el prefijo `sso.` | nada de eso es secreto; es la misma tabla que el ajuste de idioma |
| Secreto de cliente | un archivo con modo `0600` en el directorio de datos | los secretos no van en una base de datos de la que lee la pantalla |
| Qué métodos de inicio de sesión están activados (OpenID Connect, SAML, inicio local) | preferencias | interruptores, no secretos |
| Inicio de sesión OIDC pendiente | el servidor guarda el state, el nonce y el verificador PKCE en memoria | caduca tras diez minutos o en el primer retorno |

El directorio de datos es el que ya usa el resto del panel: vea `DATA_DIR` en
[Configuración](Configuration-es.md).
