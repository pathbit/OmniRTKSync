# Single sign-on: signing in through an identity provider

English | [Português (Brasil)](Single-Sign-On-pt-BR.md) | [Español](Single-Sign-On-es.md)

**Private OIDC providers.** By default, the dashboard connects directly to public HTTPS addresses. For an internal provider, set `OIDC_PRIVATE_ORIGINS` in the service environment to its exact origins, separated by commas (for example, `https://idp.internal:8443`). Include the scheme and any explicit port. Omit the path. Restart the service before testing. HTTP is limited to explicitly listed loopback origins.

The dashboard can accept a second way in: an identity provider you already run — Google Workspace,
Microsoft Entra ID, Okta, Keycloak — through **OpenID Connect**, or SAML 2.0 in an image built with
it. It is optional and off by default.
The local user and password form stays unless you turn off **Local login (Username and password)**
in Settings.

> **Keep the local form on.** With **Local login** off and a provider configured, the form refuses
> every password, the recovery credential included. HTTP Basic, the door scripts use, then accepts
> only the recovery credential. If the identity provider is then unreachable, the way back
> into the form is `SSO_DISABLED=1` in the environment. A dashboard whose only door is somebody
> else's server is a dashboard you lose when that server has a bad morning.

---

## What this page covers

| Section | What you get |
|---|---|
| [Before you start](#before-you-start) | the one prerequisite that breaks everything if you skip it |
| [Turning it on](#turning-it-on) | the screen, field by field |
| [Google Workspace](#setting-it-up-in-google-workspace) | a real provider, start to finish |
| [Entra ID and Okta](#entra-id-and-okta) | what changes for the other two |
| [When the provider goes down](#when-the-provider-goes-down) | four ways back in, in order of effort |
| [What is checked on the way back](#what-is-checked-on-the-way-back) | the list, and why each item is on it |
| [SAML 2.0](#saml-20) | optional container build and Keycloak setup |

---

## Before you start

**The dashboard needs a stable public address.** Federated sign-in works by sending the browser to the
provider and having it come back to an address you registered there in advance. If that address
changes, every sign-in attempt ends with the provider refusing to come back.

This rules out the Cloudflare quick tunnel, which gets a brand new hostname on every start — see
[Remote Access](Remote-Access.md). Use one of:

- a **named** Cloudflare tunnel, with a hostname you own;
- **Tailscale**, using the stable machine name on your tailnet;
- any reverse proxy in front of the dashboard with a fixed name.

Whatever you pick becomes the **public dashboard address** in the form, and the dashboard builds the return
address from it — never from the `Host` header the browser sends, because that header is chosen by
whoever is making the request.

---

## Turning it on

Sign in with your local password, then press **Settings** in the header bar. The window has two
tabs, OpenID Connect and SAML 2.0.

| Field | What goes in it |
|---|---|
| Public dashboard address | `https://panel.example.com` — exact, no trailing slash |
| Redirect URI to register at the provider | shown, not typed. Copy it to the provider |
| Issuer | `https://accounts.google.com`, or whatever your provider publishes |
| Client ID | from the application you register at the provider |
| Client secret | from the same place. Write-only: see below |
| Scopes | leave `openid email profile` unless you know why not |
| Allowed domains | `example.com,branch.example.com` |
| Allowed e-mail addresses | `boss@example.com` |
| Enable OpenID Connect (OIDC) | switch it on last, once the rest is filled in |
| Local login (Username and password) | leave it on; see the note at the top |
| Your current dashboard password | required — see below |

Three of these behave in ways worth knowing about.

**The client secret never comes back.** The field shows dots when a secret is stored and stays
blank otherwise. Saving with it blank keeps the one already there; you only ever write, never read.
It lives in a file with mode `0600` next to the recovery credential, not in the preferences
database. You can also set it in the environment as `OIDC_CLIENT_SECRET`, and then the environment
wins and the field is locked — the same rule `DASHBOARD_PASSWORD` already follows.

**The allowed list is mandatory and cannot be empty.** "Sign in with Google" without a filter means
every Google account on the planet gets into your dashboard. The dashboard refuses to switch SSO on with
both lists blank, and refuses to complete a sign-in if it somehow finds them blank later.

**Your current dashboard password is asked for again.** You are already signed in, so this looks like
friction for nothing. It is not: a stolen eight-hour session would otherwise be enough to point the
dashboard at a hostile provider and add the attacker to the allowed list — permanent access that
survives you changing your password.

---

## Setting it up in Google Workspace

1. Open the Google Cloud console and pick (or create) a project.
2. **APIs & Services → OAuth consent screen.** Choose **Internal** if the dashboard is only for people
   in your Workspace; that alone stops outside accounts from ever reaching the consent screen.
   Fill in the app name and the support e-mail.
3. **APIs & Services → Credentials → Create credentials → OAuth client ID.**
   Application type: **Web application**.
4. Under **Authorized redirect URIs**, paste the *Redirect URI to register at the provider* shown by
   the dashboard. It ends in
   `/sso/oidc/callback`. It must match character for character, including `https` and the port if
   there is one.
5. Save. Google shows the client ID and client secret once — copy both into the dashboard now.
6. In the dashboard: issuer `https://accounts.google.com`, allowed domains = your Workspace domain,
   **Enable OpenID Connect (OIDC)** on, type your dashboard password, save.
7. Sign out and look at the sign-in screen. Below the password form there is now a
   **Sign in with accounts.google.com** button.

If the button is missing, the dashboard could not reach the provider's discovery document. That is a
network problem, not a configuration one — the dashboard deliberately hides the button instead of
offering a door that does not open.

## Entra ID and Okta

The shape is the same; only the names move.

**Microsoft Entra ID** — register an application under *App registrations*, add the return address
as a **Web** redirect URI, create a secret under *Certificates & secrets*, and use the issuer from
the *OpenID Connect metadata document* link (it looks like
`https://login.microsoftonline.com/<tenant>/v2.0`). Paste it without the
`/.well-known/openid-configuration` part.

**Okta** — create an *OIDC / Web Application*, set the sign-in redirect URI to the return address,
and use your org URL as the issuer (`https://your-org.okta.com`, or the custom authorisation server
URL if you use one).

For both, the issuer you type must be **exactly** the value the provider reports as `issuer` in its
own metadata. The dashboard compares the two and refuses to go on if they differ — that check is what
stops a response from one provider being accepted as if it came from another.

---

## When the provider goes down

In order of how little you have to do:

1. **Just sign in with your password.** The form is there while **Local login** is on. This is the
   answer almost every time, and it is why that switch should stay on.
2. **The recovery credential still works.** `admin` plus the recovery credential gets in through the
   same form, so also only while **Local login** is on. See [Authentication](Authentication.md).
3. **Scripts and monitoring never go through the provider.** Anything that does not ask for HTML —
   `curl`, cron, your uptime check — authenticates with Basic Auth: with the dashboard password, or only
   with the recovery credential while **Local login** is off.
4. **Switch it off without opening the dashboard.** Set `SSO_DISABLED=1` in the environment and bring
   the service back up. It beats whatever is in the database, touches nothing, and is reversible by
   removing the variable. Use it when the provider is not merely slow but wrong — sending people to
   the wrong place, or refusing a domain it used to accept.

To turn it off from the screen instead: Settings → switch off **Enable OpenID Connect (OIDC)** and
**Enable SAML 2.0** → type your dashboard password → save.

> **One thing that is not a bug.** *Sign out* clears the dashboard session only. Your session at the
> identity provider is still open, so the next click on the SSO button may walk straight back in
> without asking for anything. Federated logout is not implemented in this version.

---

## What is checked on the way back

When the provider sends the browser back, the dashboard refuses on the first thing that does not add
up, and every refusal produces **the same message on screen**. Telling you whether it was the state
or the allowed list would also tell an attacker how far they got; the real reason goes to the log.

| Checked | Why it is on the list |
|---|---|
| Rate limit for the address | the single sign-on routes are public, so they have a cap of their own, the size of the form's; a page of another site that embeds one of them gets 403 |
| Signed state cookie | the random identifier links the browser to a pending login |
| State in the URL matches the state on the server | prevents login CSRF |
| Single-use identifier | the server consumes the pending login on the first callback |
| No error, and a code is present | |
| PKCE code exchange | the dashboard sends the verifier directly to the provider's token endpoint |
| `iss` equals the configured issuer | one OpenID Connect issuer is configured, so there is one right answer |
| `aud` contains the client ID | a valid token issued for a *different* service must not work here |
| Not expired, and issued within five minutes | a generous tolerance turns a deadline into decoration |
| Nonce matches the one stored on the server | ties the token to this login |
| The user info and the token describe the same subject | proves the exchange actually happened |
| E-mail confirmed by the provider | otherwise an unverified address is enough to get in |
| E-mail or domain on the allowed list | |

Only then is a session issued — **the same signed cookie** the password form issues, with the same
eight-hour life and the same properties. There is no second kind of session. The allowed list is read again on every request: a person removed from it, or single sign-on switched off, ends that person's open session at once. The session is issued for `sso:<e-mail>`, and a local user name of that form is refused when the dashboard credentials are saved.

The landing page is a real page with a redirect in it, and not an HTTP redirect: browsers do not
carry a strict same-site cookie through a redirect chain that started on another site, and you
would land back on the sign-in form holding a perfectly good session. The destination is always the
dashboard root — no parameter in the URL is ever used as a destination.

Every one of these refusals has a test that exercises it with bad input, in
`tests/test_sso_oidc.py`.

---

## SAML 2.0

The dashboard uses the Python `saml` extra. Build the container with the extra from the repository root.

```bash
docker build --build-arg ENABLE_SAML=1 -t omnirtksync:saml .
```

Set `image: omnirtksync:saml` for the sync service in Compose. The standard image offers OIDC.

The [Docker Keycloak example](https://github.com/pathbit/9RTKSync/tree/main/examples/saml-keycloak) registers all three test dashboards. In that example, the realm descriptor is at `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

In Keycloak, create a SAML client with the dashboard entity ID at `/sso/saml/metadata` and the POST endpoint at `/sso/saml/acs`. Enable signatures for both the response and assertion, use an email-format NameID and leave the assertion unencrypted. Disable **Client signature required** for this client. The dashboard sends its AuthnRequest over HTTP-Redirect. Copy the IdP entity ID, HTTP-Redirect SSO URL and signing certificate from the realm descriptor. Enter them in the dashboard along with its base URL and the email or domain allowlist. Authenticated operators can download the SP metadata.

---

## Where everything is stored

| What | Where | Why there |
|---|---|---|
| Issuer, client ID, public address, allowed lists | the dashboard preferences database, keys prefixed `sso.` | none of it is secret; it is the same table as the language setting |
| Client secret | a file with mode `0600` in the data directory | secrets do not belong in a database that the screen reads from |
| Which sign-in methods are on (OpenID Connect, SAML, local login) | preferences | switches, not secrets |
| Pending OIDC login | the server keeps the state, nonce and PKCE verifier in memory | expires after ten minutes or the first callback |

The data directory is the one the rest of the dashboard already uses — see `DATA_DIR` in
[Configuration](Configuration.md).
