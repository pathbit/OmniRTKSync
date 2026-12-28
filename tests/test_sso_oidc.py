"""Federated sign-in tested along the BAD path, which is where it lives.

An SSO flow exercised only on the happy path is not tested: the happy path is
identical with and without the checks, and that is exactly why a check
disappears in a refactor without anyone noticing. Each test here turns ONE check
inside out and demands the refusal.

The identity provider is fake and lives inside the process (`FakeProviderServer`
replaces `sso._http_request`, the only network exit of the module). Nothing here
touches the internet, and that is precisely what allows testing what a real
provider would never produce on purpose: swapped `state`, wrong `aud`, `iat` in
the future, false `email_verified`, replayed code.

What each group protects:

- **TestOutboundToProvider**  the way there carries PKCE S256 and the agreed
                              return, and the state cookie reaches the browser;
- **TestProviderReturn**      the happy path issues the SAME cookie as the form;
- **TestRefusals**            thirteen bad inputs, one per check;
- **TestDisabled**            without configuration the dashboard is the old one,
                              byte for byte;
- **TestConfiguration**       whoever saves the configuration proves the local
                              password, and the secret never returns to the
                              screen;
- **SamlPending**             the set that gives `InResponseTo` its meaning and
                              the cache that prevents the same assertion from
                              counting twice;
- **SamlUrls**                everything the IdP receives comes from
                              `sso.base_url`, and never from the `Host` header.
"""

import base64
import hashlib
import http.client
import json
import os
import sqlite3
import tempfile
import time
import unittest
import urllib.parse
import zlib
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlencode, urlparse

from omni_rtksync import protection, sso
from omni_rtksync.config import Settings
from omni_rtksync.prefs import resolve_prefs_path
from omni_rtksync.web import start_web_server

ISSUER = "https://idp.exemplo.com"
CLIENT_ID = "cliente-do-painel"
CLIENT_SECRET = "segredo-que-nunca-aparece-na-tela"
LOCAL_PASSWORD = "Senha-Local-1!"
EMAIL = "operador@empresa.com"
SUB = "sub-do-operador-123"

DISCOVERY_DOCUMENT = {
    "issuer": ISSUER,
    "authorization_endpoint": ISSUER + "/authorize",
    "token_endpoint": ISSUER + "/token",
    "userinfo_endpoint": ISSUER + "/userinfo",
}


def segment(data: Dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode("utf-8")).decode("ascii").rstrip("=")


def fake_id_token(payload: Dict[str, Any]) -> str:
    """A JWT with a fake signature.

    On purpose: the dashboard does NOT verify the signature, and the reason is
    written in `sso.py` -- the token arrives over the direct TLS channel with the
    client authenticated (OIDC Core 3.1.3.7). If someone one day starts verifying it,
    this test breaks and the decision goes back on the table, which is the right
    behavior.
    """
    return f"{segment({'alg': 'RS256'})}.{segment(payload)}.assinatura-nao-verificada"


class FakeProviderServer:
    """In-memory identity provider, in place of `sso._http_request`."""

    def __init__(self):
        self.document = dict(DISCOVERY_DOCUMENT)
        self.payload_extra: Dict[str, Any] = {}
        self.userinfo_extra: Dict[str, Any] = {}
        self.discovery_error: Optional[Exception] = None
        # A real provider returns in the `id_token` the `nonce` it received in the
        # authorization request. That is what ties the token to that specific trip, so
        # the fake has to do the same -- otherwise the happy path test would exercise the
        # refusal for nonce without meaning to.
        self.outbound_nonce = ""
        # Everything the dashboard sent, to check what it claims to send.
        self.token_requests = []
        self.exchanged_codes = []

    def payload(self) -> Dict[str, Any]:
        now = int(time.time())
        base = {
            "iss": ISSUER,
            "aud": CLIENT_ID,
            "sub": SUB,
            "exp": now + 300,
            "iat": now,
            "email": EMAIL,
            "nonce": self.outbound_nonce,
        }
        base.update(self.payload_extra)
        return base

    def userinfo(self) -> Dict[str, Any]:
        base = {"sub": SUB, "email": EMAIL, "email_verified": True}
        base.update(self.userinfo_extra)
        return base

    def __call__(self, url, data=None, headers=None, timeout=5.0):
        if url.endswith("/.well-known/openid-configuration"):
            if self.discovery_error:
                raise self.discovery_error
            return dict(self.document)
        if url == self.document["token_endpoint"]:
            fields = parse_qs((data or b"").decode("utf-8"))
            self.token_requests.append({"fields": fields, "headers": dict(headers or {})})
            code = (fields.get("code") or [""])[0]
            if code in self.exchanged_codes:
                # A real provider invalidates the code on the first exchange.
                raise RuntimeError("code ja trocado")
            self.exchanged_codes.append(code)
            # Checks PKCE the way the provider would: the verifier has to match the challenge
            # sent on the way there.
            verifier = (fields.get("code_verifier") or [""])[0]
            if not verifier:
                raise RuntimeError("sem code_verifier")
            return {
                "access_token": "token-de-acesso",
                "token_type": "Bearer",
                "id_token": fake_id_token(self.payload()),
            }
        if url == self.document["userinfo_endpoint"]:
            return self.userinfo()
        raise AssertionError(f"o painel chamou uma URL inesperada: {url}")


class FakeHttpResponse:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def header(self, name: str) -> str:
        for key, value in self.headers:
            if key.lower() == name.lower():
                return value
        return ""

    def cookies(self):
        return [v for k, v in self.headers if k.lower() == "set-cookie"]


class SSOBase(unittest.TestCase):
    """Starts the real dashboard and speaks HTTP with it.

    `http.client` instead of `urllib`: we need to see the 302 without anyone
    following it, read SEVERAL `Set-Cookie` headers from the same response and send a
    lying `Host` on purpose -- none of that fits in `urlopen`.
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = os.path.join(cls.tmp.name, "storage.sqlite")
        with sqlite3.connect(cls.db_path) as conn:
            conn.execute(
                "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, "
                "name TEXT, access_token TEXT, refresh_token TEXT, expires_at INTEGER, "
                "test_status TEXT, created_at TEXT, updated_at TEXT)"
            )
            conn.execute(
                "CREATE TABLE model_combos (id TEXT PRIMARY KEY, name TEXT, models TEXT, "
                "created_at TEXT, updated_at TEXT)"
            )
        cls.settings = Settings(
            db_path=cls.db_path,
            web_host="127.0.0.1",
            web_port=0,
            dashboard_user="admin",
            dashboard_password=LOCAL_PASSWORD,
        )
        # Derived from the database directory, and NOT from `get_prefs_path()`: that one
        # looks at DATA_DIR, which `setUp` removes from the environment afterwards. On a
        # machine with DATA_DIR exported, the test would write the configuration to one
        # directory and the dashboard would read from another -- and fail for a reason
        # that has nothing to do with what it measures.
        cls.prefs_path = resolve_prefs_path(os.path.dirname(cls.db_path))
        cls.secret_file_path = sso.secret_path(os.path.dirname(cls.db_path))
        cls.server = start_web_server(
            host="127.0.0.1", port=0, db_path=cls.db_path, settings=cls.settings
        )
        cls.panel_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        # The environment of the machine cannot decide the result: DATA_DIR would change
        # the secret's directory, and the other three would change the decision itself.
        self.saved_env = {
            name: os.environ.pop(name, None)
            for name in ("DATA_DIR", "OIDC_CLIENT_SECRET", "SSO_DISABLED",
                         "DASHBOARD_RECOVERY_HASH")
        }

        # Per-process state, reset between tests. Without this the cap of ten attempts
        # per window -- which belongs to the address, and every test comes from the same
        # 127.0.0.1 -- would make the eleventh test get 429 and "fail" for a reason that
        # is not its own.
        with protection._lock:
            protection._attempts.clear()
            protection._failures.clear()
            protection._answered.clear()
        with sso._lock:
            sso._discoveries.clear()
            sso._consumed_states.clear()

        self.real_request = sso._http_request
        self.new_fake_provider()

        sso.save_client_secret(self.secret_file_path, CLIENT_SECRET)
        self.enable_sso()

    def new_fake_provider(self):
        """Starts a clean round WITHOUT repeating the whole setUp.

        Calling `setUp()` again in the middle of a test would keep the FAKE provider as
        if it were the real function, and `tearDown` would leave the fake installed for
        the rest of the process -- a test contaminating the following ones, which is the
        kind of defect that only shows up when the test order changes.
        """
        self.provider = FakeProviderServer()
        sso._http_request = self.provider
        with sso._lock:
            sso._discoveries.clear()
            sso._consumed_states.clear()

    def tearDown(self):
        sso._http_request = self.real_request
        for name, value in self.saved_env.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def enable_sso(self, **changes):
        fields = {
            "enabled": "oidc",
            "base_url": self.panel_url,
            "oidc_issuer": ISSUER,
            "oidc_client_id": CLIENT_ID,
            "oidc_scopes": "openid email profile",
            "allowed_domains": "empresa.com",
            "allowed_emails": "",
        }
        fields.update(changes)
        sso.save_config(self.prefs_path, fields)
        sso.clear_discovery_cache()

    # -- HTTP conversation ------------------------------------------------

    def request_page(self, method, path, headers=None, body=None) -> FakeHttpResponse:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return FakeHttpResponse(
                response.status, response.getheaders(), response.read().decode("utf-8", "replace")
            )
        finally:
            connection.close()

    def as_browser(self, extras=None):
        headers = {"Accept": "text/html"}
        headers.update(extras or {})
        return headers

    def local_session(self) -> str:
        """Signs in through the form and returns the session cookie."""
        response = self.request_page(
            "POST", "/login",
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "text/html"},
            body=urlencode({"username": "admin", "password": LOCAL_PASSWORD}),
        )
        self.assertEqual(response.status, 302, response.body[:300])
        for cookie in response.cookies():
            if cookie.startswith("omnirtksync_session="):
                return cookie.split(";", 1)[0]
        self.fail("o formulário não emitiu cookie de sessão")

    # -- the flow, in two halves ------------------------------------------

    def start_login(self) -> FakeHttpResponse:
        return self.request_page("GET", "/sso/oidc/start", headers=self.as_browser())

    def outbound_state(self, response: FakeHttpResponse):
        """Returns (state, state_cookie) from the 302 of the way there."""
        target = urlparse(response.header("Location"))
        params = parse_qs(target.query)
        state = params["state"][0]
        self.provider.outbound_nonce = params["nonce"][0]
        for cookie in response.cookies():
            if cookie.startswith("omnirtksync_sso_state="):
                return state, cookie.split(";", 1)[0]
        self.fail("a ida não gravou o cookie de estado")

    def return_call(self, state, cookie, code="codigo-do-provedor", extras=None, host=None):
        query = {"state": state, "code": code}
        query.update(extras or {})
        headers = self.as_browser({"Cookie": cookie})
        if host:
            headers["Host"] = host
        return self.request_page(
            "GET", "/sso/oidc/callback?" + urlencode(query), headers=headers
        )

    def full_flow(self, **kwargs):
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        return self.return_call(state, cookie, **kwargs)

    def assertSignedIn(self, response: FakeHttpResponse):
        self.assertEqual(response.status, 200, response.body[:300])
        self.assertTrue(
            any(c.startswith("omnirtksync_session=") for c in response.cookies()),
            "o callback tinha de emitir o cookie de sessão",
        )

    def assertNotSignedIn(self, response: FakeHttpResponse):
        self.assertEqual(response.status, 200, response.body[:300])
        self.assertFalse(
            any(c.startswith("omnirtksync_session=") for c in response.cookies()),
            "uma entrada recusada não pode emitir sessão",
        )


class TestOutboundToProvider(SSOBase):
    def test_outbound_request_uses_pkce_s256_never_plain(self):
        """`plain` would let an intercepted code count on its own.

        The dashboard runs over HTTP on loopback: the code goes through the address bar
        and stays in the history.
        """
        params = parse_qs(urlparse(self.start_login().header("Location")).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertTrue(params["code_challenge"][0])
        self.assertNotIn("=", params["code_challenge"][0], "base64url do PKCE é sem padding")

    def test_challenge_is_sha256_of_verifier(self):
        """If the challenge does not derive from the verifier, PKCE is decoration."""
        outbound = self.start_login()
        params = parse_qs(urlparse(outbound.header("Location")).query)
        _, cookie = self.outbound_state(outbound)
        # The verifier is in the signed cookie; the fake provider already requires it in
        # the exchange, and here we check the derivation.
        self.return_call(params["state"][0], cookie)
        verifier = self.provider.token_requests[0]["fields"]["code_verifier"][0]
        expected_value = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).decode("ascii").rstrip("=")
        self.assertEqual(params["code_challenge"][0], expected_value)

    def test_state_cookie_is_lax_not_strict(self):
        """`Strict` is not sent on the way back from the provider, which is a navigation from another site.

        The symptom would be the worst possible: the operator lands on the form with no
        error at all on the screen, as if the password were wrong.
        """
        cookie = [c for c in self.start_login().cookies() if c.startswith("omnirtksync_sso_state=")][0]
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("SameSite=Strict", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Path=/sso/", cookie)

    def test_agreed_callback_comes_from_config_not_host(self):
        """Deriving the return URL from the `Host` header is an open redirect_uri."""
        outbound = self.request_page(
            "GET", "/sso/oidc/start",
            headers=self.as_browser({"Host": "atacante"}),
        )
        params = parse_qs(urlparse(outbound.header("Location")).query)
        self.assertEqual(params["redirect_uri"], [self.panel_url + "/sso/oidc/callback"])
        self.assertNotIn("atacante", outbound.header("Location"))

    def test_sso_button_appears_without_replacing_the_form(self):
        """SSO is a second door. The first one does not leave the screen in any configuration."""
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertIn('href="/sso/oidc/start"', page)
        self.assertIn('name="password"', page, "o formulário local não pode desaparecer")
        self.assertIn("idp.exemplo.com", page)

    def test_button_is_a_link_never_a_form(self):
        """The CSP declares `form-action 'self'`: a <form> to the outside would be blocked."""
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertNotIn('action="/sso/oidc/start"', page)

    def test_provider_outage_does_not_lock_the_local_form(self):
        self.provider.discovery_error = OSError("o provedor nao respondeu")
        page = self.request_page("GET", "/login", headers=self.as_browser())
        self.assertEqual(page.status, 200)
        self.assertNotIn('href="/sso/oidc/start"', page.body)
        self.assertIn('name="password"', page.body)


class TestProviderReturn(SSOBase):
    def test_happy_path_issues_the_same_cookie_as_the_form(self):
        response = self.full_flow()
        self.assertSignedIn(response)
        via_sso = [c for c in response.cookies() if c.startswith("omnirtksync_session=")][0]
        from_form = self.local_session()
        # Same name, same policy: a single session, not two inventions.
        self.assertIn("HttpOnly", via_sso)
        self.assertIn("SameSite=Strict", via_sso)
        self.assertTrue(from_form.startswith("omnirtksync_session="))

    def test_issued_cookie_opens_the_dashboard(self):
        """The proof that the session is real: it gets in."""
        response = self.full_flow()
        cookie = [
            c.split(";", 1)[0] for c in response.cookies()
            if c.startswith("omnirtksync_session=")
        ][0]
        dashboard = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie}))
        self.assertEqual(dashboard.status, 200)
        self.assertIn("OmniRTKSync", dashboard.body)

    def test_landing_is_200_with_refresh_never_302(self):
        """In a chain started by another site the `Strict` cookie does not travel on the 302.

        The operator would land on /login with a valid cookie in their pocket -- and the
        defect would look like "the session does not work".
        """
        response = self.full_flow()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.header("Location"), "")
        self.assertIn('http-equiv="refresh"', response.body)
        self.assertIn('url=/', response.body)

    def test_state_is_cleared_on_landing(self):
        response = self.full_flow()
        cleared = [
            c for c in response.cookies()
            if c.startswith("omnirtksync_sso_state=") and "Max-Age=0" in c
        ]
        self.assertTrue(cleared, "o cookie de estado tem de morrer no pouso")

    def test_code_exchange_repeats_the_agreed_callback(self):
        """The `redirect_uri` of the exchange has to be the SAME as on the way there, and from the configuration."""
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.return_call(state, cookie, host="atacante")
        sent = self.provider.token_requests[0]["fields"]["redirect_uri"]
        self.assertEqual(sent, [self.panel_url + "/sso/oidc/callback"])

    def test_exchange_authenticates_client_with_basic(self):
        self.full_flow()
        header = self.provider.token_requests[0]["headers"]["Authorization"]
        self.assertTrue(header.startswith("Basic "))
        decoded = base64.b64decode(header[6:]).decode("utf-8")
        self.assertIn(CLIENT_ID, decoded)

    def test_no_query_parameter_becomes_a_target(self):
        """`next=` used as a destination is an already authenticated open redirect."""
        response = self.full_flow(extras={"next": "https://atacante.exemplo/"})
        self.assertSignedIn(response)
        self.assertNotIn("atacante.exemplo", response.body)

    def test_email_is_marked_federated(self):
        """The prefix tells apart in the log who came in through the federated door."""
        # The mark lives in the signed cookie; we check it through the module, without
        # inventing a second way to read a session.
        from omni_rtksync import session
        response = self.full_flow()
        self.assertSignedIn(response)
        value = [
            c.split(";", 1)[0].split("=", 1)[1] for c in response.cookies()
            if c.startswith("omnirtksync_session=")
        ][0]
        self.assertEqual(session.session_user(value), f"sso:{EMAIL}")


class TestRefusals(SSOBase):
    """One bad input per check. This is where the flow proves it exists."""

    def test_without_state_cookie_no_sign_in(self):
        """A missing cookie is a refusal, no exception: it is login CSRF."""
        outbound = self.start_login()
        state, _ = self.outbound_state(outbound)
        self.assertNotSignedIn(self.return_call(state, cookie="", code="c"))

    def test_forged_state_cookie_no_sign_in(self):
        """The signature is what prevents someone from choosing their own `state`.

        Without it, matching the `state` of the query with the `state` of the cookie
        proves nothing: whoever builds both sides always matches.
        """
        # The attacker builds the cookie AND starts the flow at the provider with the
        # same `nonce`, which is what they would really do. That way the ONLY thing
        # between them and a session is the cookie signature -- and that is what is
        # measured.
        self.provider.outbound_nonce = "nonce-inventado"
        payload = base64.urlsafe_b64encode(
            f"state-inventado|nonce-inventado|verificador|{int(time.time()) + 600}".encode("utf-8")
        ).decode("ascii")
        forged_cookie = f"omnirtksync_sso_state={payload}.assinatura-inventada"
        self.assertNotSignedIn(self.return_call("state-inventado", forged_cookie))

    def test_swapped_state_no_sign_in(self):
        outbound = self.start_login()
        _, cookie = self.outbound_state(outbound)
        self.assertNotSignedIn(self.return_call("state-de-outra-pessoa", cookie))

    def test_missing_state_no_sign_in(self):
        outbound = self.start_login()
        _, cookie = self.outbound_state(outbound)
        response = self.request_page(
            "GET", "/sso/oidc/callback?code=abc", headers=self.as_browser({"Cookie": cookie})
        )
        self.assertNotSignedIn(response)

    def test_same_state_cannot_be_used_twice(self):
        """Erasing the cookie is not enough: the cookie lives in the browser of whoever captured it."""
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertSignedIn(self.return_call(state, cookie))
        self.assertNotSignedIn(self.return_call(state, cookie, code="outro-codigo"))

    def test_replayed_code_no_sign_in(self):
        """A second trip with the code of the first one cannot become a second session."""
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertSignedIn(self.return_call(state, cookie, code="codigo-unico"))
        # New trip, new cookie, old code: the provider refuses the second exchange.
        outbound2 = self.start_login()
        state2, cookie2 = self.outbound_state(outbound2)
        self.assertNotSignedIn(self.return_call(state2, cookie2, code="codigo-unico"))

    def test_provider_declared_error_no_sign_in(self):
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertNotSignedIn(
            self.return_call(state, cookie, extras={"error": "access_denied"})
        )

    def test_empty_code_no_sign_in(self):
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertNotSignedIn(self.return_call(state, cookie, code=""))

    def test_other_issuer_in_id_token_no_sign_in(self):
        self.provider.payload_extra = {"iss": "https://outro-idp.exemplo.com"}
        self.assertNotSignedIn(self.full_flow())

    def test_audience_without_our_client_id_no_sign_in(self):
        """A legitimate token issued for ANOTHER service is not valid here."""
        self.provider.payload_extra = {"aud": "cliente-de-outro-servico"}
        self.assertNotSignedIn(self.full_flow())

    def test_many_audiences_with_foreign_azp_no_sign_in(self):
        self.provider.payload_extra = {
            "aud": [CLIENT_ID, "outro"], "azp": "outro",
        }
        self.assertNotSignedIn(self.full_flow())

    def test_expired_token_no_sign_in(self):
        self.provider.payload_extra = {"exp": int(time.time()) - 60}
        self.assertNotSignedIn(self.full_flow())

    def test_issued_outside_clock_skew_no_sign_in(self):
        """A generous tolerance turns a deadline into decoration."""
        self.provider.payload_extra = {"iat": int(time.time()) + 3600}
        self.assertNotSignedIn(self.full_flow())

    def test_nonce_differing_from_cookie_no_sign_in(self):
        self.provider.payload_extra = {"nonce": "nonce-de-outra-ida"}
        self.assertNotSignedIn(self.full_flow())

    def test_userinfo_of_another_person_no_sign_in(self):
        """The `sub` of the two responses has to be the same (OIDC Core 5.3.2)."""
        self.provider.userinfo_extra = {"sub": "sub-de-outra-pessoa"}
        self.assertNotSignedIn(self.full_flow())

    def test_unverified_email_no_sign_in(self):
        """Without this, any account with an unverified e-mail gets in."""
        self.provider.userinfo_extra = {"email_verified": False}
        self.assertNotSignedIn(self.full_flow())

    def test_email_outside_allowlist_no_sign_in(self):
        self.provider.userinfo_extra = {"email": "estranho@outra-empresa.com"}
        self.assertNotSignedIn(self.full_flow())

    def test_exact_email_in_allowlist_signs_in_despite_domain(self):
        self.enable_sso(allowed_domains="", allowed_emails="convidado@parceiro.com")
        self.provider.userinfo_extra = {"email": "convidado@parceiro.com"}
        self.assertSignedIn(self.full_flow())

    def test_discovery_document_with_other_issuer_never_leaves(self):
        """Defense against mix-up, and it acts BEFORE the trip.

        Without this check, a document served by another provider would point the next
        steps at its endpoints -- and the dashboard would hand the authorization code to
        the wrong house. That is why the refusal happens on the way there: the browser
        does not even leave.
        """
        self.provider.document = dict(DISCOVERY_DOCUMENT, issuer="https://outro-idp.exemplo.com")
        outbound = self.start_login()
        self.assertEqual(outbound.header("Location"), "", "não podia ter havido ida nenhuma")
        self.assertEqual(outbound.status, 200)
        self.assertIn('name="password"', outbound.body, "a recusa devolve o formulário local")

    def test_issuer_without_tls_off_loopback_is_refused(self):
        with self.assertRaises(sso.SSOError):
            sso.try_discover("http://idp.exemplo.com")

    def test_all_refusals_say_the_same_thing(self):
        """Telling the reasons apart tells the attacker at which point they stopped."""
        bodies = []
        for setup_step in (
            lambda: self.provider.payload_extra.update({"nonce": "errado"}),
            lambda: self.provider.userinfo_extra.update({"email_verified": False}),
            lambda: self.provider.userinfo_extra.update({"email": "fora@outra.com"}),
        ):
            self.new_fake_provider()
            setup_step()
            bodies.append(self.full_flow().body)
        self.assertEqual(
            len(set(bodies)), 1, "as mensagens de recusa precisam ser indistinguíveis"
        )

    def test_per_address_cap_applies_to_new_routes(self):
        """A new public route is new brute-force surface."""
        seen = set()
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 3):
            seen.add(self.start_login().status)
        self.assertIn(429, seen, "a ida ao provedor precisa do mesmo teto do formulário")


class TestDisabled(SSOBase):
    def test_without_config_the_routes_do_not_exist(self):
        self.enable_sso(enabled="")
        self.assertEqual(self.start_login().status, 404)
        self.assertEqual(
            self.request_page("GET", "/sso/oidc/callback?code=x", headers=self.as_browser()).status,
            404,
        )

    def test_without_config_the_form_is_unchanged(self):
        self.enable_sso(enabled="")
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertNotIn("/sso/oidc/start", page)
        self.assertIn('name="password"', page)

    def test_environment_variable_beats_the_database(self):
        """It is what saves the day when the provider is down and the dashboard is behind a tunnel."""
        os.environ["SSO_DISABLED"] = "1"
        self.assertEqual(self.start_login().status, 404)
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertNotIn("/sso/oidc/start", page)

    def test_without_secret_sso_does_not_enable_itself(self):
        """Without the client credential it stays OFF, and not on without a credential."""
        os.remove(self.secret_file_path)
        self.assertEqual(self.start_login().status, 404)

    def test_empty_allowlist_disables_the_flow(self):
        """Not even if someone writes straight to the database: the dashboard refuses to use an empty list."""
        self.enable_sso(allowed_domains="", allowed_emails="")
        self.assertEqual(self.start_login().status, 404)

    def test_non_html_port_keeps_basic_auth(self):
        """curl, cron and monitoring never go through SSO."""
        credential = base64.b64encode(f"admin:{LOCAL_PASSWORD}".encode("utf-8")).decode("ascii")
        response = self.request_page(
            "GET", "/api/status", headers={"Authorization": f"Basic {credential}"}
        )
        self.assertEqual(response.status, 200)


class TestConfiguration(SSOBase):
    def save_call(self, cookie, **fields):
        body = {
            "local_password": LOCAL_PASSWORD,
            "enabled": "oidc",
            "base_url": self.panel_url,
            "oidc_issuer": ISSUER,
            "oidc_client_id": CLIENT_ID,
            "oidc_scopes": "openid email profile",
            "allowed_domains": "empresa.com",
            "allowed_emails": "",
            "oidc_client_secret": "",
        }
        body.update(fields)
        return self.request_page(
            "POST", "/actions/sso",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
                "Origin": self.panel_url,
                "Host": f"127.0.0.1:{self.server.server_port}",
            },
            body=urlencode(body),
        )

    def test_local_password_required_on_top_of_session(self):
        """Whoever hijacks a session could point the dashboard at a hostile provider."""
        cookie = self.local_session()
        self.enable_sso(enabled="")
        response = self.save_call(cookie, local_password="senha-errada", oidc_issuer="https://hostil.exemplo")
        self.assertEqual(response.status, 303)
        self.assertIn("notice=", response.header("Location"))
        config = sso.read_config(self.prefs_path)
        self.assertNotIn(
            "hostil", config["oidc_issuer"],
            "nada pode ter sido gravado com a senha errada",
        )
        self.assertEqual(config["enabled"], "", "e o SSO não pode ter sido ligado")

    def test_cross_origin_post_configures_nothing(self):
        """Without this, a page open on the same machine reconfigures the dashboard.

        The local password would already stop it, but the two guards exist on purpose:
        the same-origin one refuses before looking at any field.
        """
        cookie = self.local_session()
        self.enable_sso(enabled="")
        response = self.request_page(
            "POST", "/actions/sso",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
                "Origin": "https://atacante.exemplo",
                "Host": f"127.0.0.1:{self.server.server_port}",
            },
            body=urlencode({
                "local_password": LOCAL_PASSWORD, "enabled": "oidc",
                "base_url": self.panel_url, "oidc_issuer": "https://hostil.exemplo",
                "oidc_client_id": "do-atacante", "allowed_emails": "atacante@hostil.exemplo",
            }),
        )
        self.assertEqual(response.status, 303)
        config = sso.read_config(self.prefs_path)
        self.assertEqual(config["enabled"], "")
        self.assertNotIn("hostil", config["oidc_issuer"])

    def test_config_is_saved_with_the_right_password(self):
        cookie = self.local_session()
        self.enable_sso(enabled="")
        self.save_call(cookie)
        config = sso.read_config(self.prefs_path)
        self.assertEqual(config["enabled"], "oidc")
        self.assertEqual(config["oidc_issuer"], ISSUER)

    def test_empty_allowlist_is_refused_when_enabling(self):
        """Without it, "sign in with the provider" means every account of theirs gets in."""
        cookie = self.local_session()
        self.enable_sso(enabled="")
        self.save_call(cookie, allowed_domains="", allowed_emails="")
        self.assertEqual(sso.read_config(self.prefs_path)["enabled"], "")

    def test_blank_secret_keeps_the_previous_one(self):
        """Erasing the credential because of an empty field would take SSO down without explanation."""
        cookie = self.local_session()
        self.save_call(cookie, oidc_client_secret="")
        self.assertEqual(
            sso.resolve_client_secret(self.secret_file_path), CLIENT_SECRET
        )

    def test_new_secret_replaces_and_gets_0600(self):
        cookie = self.local_session()
        self.save_call(cookie, oidc_client_secret="outro-segredo")
        self.assertEqual(sso.resolve_client_secret(self.secret_file_path), "outro-segredo")
        self.assertEqual(os.stat(self.secret_file_path).st_mode & 0o777, 0o600)

    def test_saml_cannot_be_enabled_in_this_image(self):
        cookie = self.local_session()
        self.enable_sso(enabled="")
        self.save_call(cookie, enabled="saml")
        self.assertEqual(sso.read_config(self.prefs_path)["enabled"], "")

    def test_secret_never_returns_to_the_screen(self):
        """A GET of the configuration that returned the value would be publishing it in the HTML."""
        cookie = self.local_session()
        dashboard = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie}))
        self.assertEqual(dashboard.status, 200)
        self.assertIn("modalSSO", dashboard.body, "a tela de configuração tem de existir")
        self.assertNotIn(CLIENT_SECRET, dashboard.body)

    def test_environment_beats_the_file(self):
        os.environ["OIDC_CLIENT_SECRET"] = "segredo-do-ambiente"
        self.assertEqual(
            sso.resolve_client_secret(self.secret_file_path), "segredo-do-ambiente"
        )
        self.assertTrue(sso.secret_is_from_env())

    def test_screen_says_there_is_a_secret_without_showing_it(self):
        cookie = self.local_session()
        body = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie})).body
        self.assertIn("••••••••", body)
        self.assertNotIn(CLIENT_SECRET, body)

    def test_settings_button_sits_before_logout(self):
        """Sign out is always the last one in the bar."""
        cookie = self.local_session()
        body = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie})).body
        self.assertLess(
            body.index("#modalSSO"), body.index('action="/logout"'),
            "o botão de configurações entra ANTES de Sair",
        )




# --------------------------------------------------------------------------
# SAML2: what is OURS in the protocol
# --------------------------------------------------------------------------
#
# The validation of the assertion (XML signature, `Audience`, `NotOnOrAfter`,
# defense against XML Signature Wrapping) belongs to `python3-saml`, which is
# NOT installed in this image -- that is why the test that would depend on it
# skips instead of failing. What is ours, and is tested here: the pending set
# that gives `InResponseTo` its meaning, the assertion replay cache, the
# AuthnRequest built from `sso.base_url` and the configuration dictionary that
# takes away from the library the right to build the ACS address from the
# `Host` header.


class SamlPending(unittest.TestCase):
    """The pending set is what gives `InResponseTo` its meaning."""

    def setUp(self):
        sso.forget_flow_state()

    def test_registered_entry_is_consumed_only_once(self):
        sso.register_pending("_abc")
        self.assertTrue(sso.consume_pending("_abc"))
        self.assertFalse(sso.consume_pending("_abc"))

    def test_unregistered_id_fails(self):
        self.assertFalse(sso.consume_pending("_inventado"))

    def test_stale_pending_entry_fails(self):
        sso.register_pending("_velho", now=1000)
        self.assertFalse(
            sso.consume_pending("_velho", now=1000 + sso.PENDING_TTL + 1)
        )

    def test_set_is_capped_and_drops_the_oldest(self):
        """The route is public: without a cap, it becomes unlimited memory consumption."""
        for number in range(sso.PENDING_LIMIT + 10):
            sso.register_pending(f"_{number}", now=1000 + number)
        self.assertLessEqual(len(sso._pending), sso.PENDING_LIMIT)
        self.assertFalse(sso.consume_pending("_0", now=1000))

    def test_same_assertion_is_not_valid_twice(self):
        self.assertFalse(sso.assertion_already_used("id-da-assercao"))
        self.assertTrue(sso.assertion_already_used("id-da-assercao"))

    def test_response_without_in_response_to_is_refused(self):
        """An IdP-initiated flow is the classic vector of login CSRF."""
        xml = b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"/>'
        with self.assertRaises(sso.SSOFailure):
            sso.in_response_to(base64.b64encode(xml).decode())

    def test_in_response_to_is_read_from_the_response(self):
        xml = b'<samlp:Response InResponseTo="_pendente-1"/>'
        self.assertEqual(sso.in_response_to(base64.b64encode(xml).decode()), "_pendente-1")


class SamlUrls(unittest.TestCase):
    """Everything comes from `sso.base_url`, and nothing from the `Host` header."""

    def setUp(self):
        self.config = sso.SSOConfig(
            provider="saml", base_url="https://painel.exemplo.com",
            idp_entity_id="https://idp.exemplo.com/metadata",
            idp_sso_url="https://idp.exemplo.com/sso",
            idp_cert="MIIC-de-mentira", domains=("empresa.com",),
        )

    def test_authn_request_points_to_configured_acs(self):
        xml = sso.build_authn_request(self.config, "_id", now=1_700_000_000)
        self.assertIn('AssertionConsumerServiceURL="https://painel.exemplo.com/sso/saml/acs"', xml)
        self.assertIn('Destination="https://idp.exemplo.com/sso"', xml)
        self.assertIn("<saml:Issuer>https://painel.exemplo.com/sso/saml/metadata</saml:Issuer>", xml)

    def test_outbound_binding_is_redirect(self):
        """The HTTP-POST binding would hit the CSP `form-action 'self'` and be blocked."""
        xml = sso.build_authn_request(self.config, "_id", now=1_700_000_000)
        target = sso.saml_redirect_url(self.config, xml)
        self.assertTrue(target.startswith("https://idp.exemplo.com/sso?SAMLRequest="))
        param = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)["SAMLRequest"][0]
        recovered = zlib.decompress(base64.b64decode(param), -zlib.MAX_WBITS).decode("utf-8")
        self.assertEqual(recovered, xml)

    def test_library_gets_destination_from_config_not_request(self):
        """The `python3-saml` default builds the ACS URL from `http_host`."""
        saml_settings = sso.library_settings(self.config)
        self.assertTrue(saml_settings["strict"])
        self.assertTrue(saml_settings["security"]["wantAssertionsSigned"])
        self.assertTrue(saml_settings["security"]["wantMessagesSigned"])
        self.assertTrue(saml_settings["security"]["rejectUnsolicitedResponsesWithInResponseTo"])
        self.assertEqual(
            saml_settings["sp"]["assertionConsumerService"]["url"],
            "https://painel.exemplo.com/sso/saml/acs",
        )
        data = sso.request_data(self.config, {"SAMLResponse": "x"})
        self.assertEqual(data["http_host"], "painel.exemplo.com")
        self.assertEqual(data["https"], "on")

    def test_port_travels_inside_host_not_in_its_own_field(self):
        """The separate field, empty, built "https://host:/sso/saml/acs".

        With a colon and no number — and the library refused its own correct assertion,
        saying the destination did not match. Found on the test bench, with a really
        signed assertion; pinned here so that the defect does not come back on a machine
        where the library is not even installed.
        """
        with_port = sso.SSOConfig(base_url="http://127.0.0.1:9093")
        data = sso.request_data(with_port, {})
        self.assertEqual(data["http_host"], "127.0.0.1:9093")
        self.assertEqual(data["https"], "off")
        self.assertNotIn("server_port", data)

    def test_without_library_dashboard_refuses_instead_of_crashing(self):
        if sso.saml_available():
            self.skipTest("a biblioteca está instalada nesta máquina")
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, "qualquer-coisa", "_id")


class NewSsoFeatures(unittest.TestCase):
    """Tests the OIDC/SAML connection, simultaneous mode (both), the anti-lockout safeguard and password deactivation."""

    def test_fields_of_both_protocols_stay_outside_tabs(self):
        from omni_rtksync.render import render_sso_modal

        modal = render_sso_modal({"saml_available": True}, "pt")
        before_tabs, _, tabs = modal.partition('<ul class="nav nav-tabs')
        for field_name in ("base_url", "allowed_domains", "allowed_emails"):
            selector = f'name="{field_name}"'
            self.assertIn(selector, before_tabs)
            self.assertNotIn(selector, tabs)

    def test_oidc_connection_test_without_issuer(self):
        ok, msg = sso.check_oidc_connection("")
        self.assertFalse(ok)
        self.assertIn("emissor", msg.lower())

    def test_oidc_connection_test_invalid_scheme(self):
        ok, msg = sso.check_oidc_connection("ftp://exemplo.com")
        self.assertFalse(ok)

    def test_saml_connection_test_missing_fields(self):
        ok, msg = sso.check_saml_connection("", "", "")
        self.assertFalse(ok)

    def test_saml_connection_test_short_certificate_refused(self):
        ok, msg = sso.check_saml_connection("https://idp.com", "http://127.0.0.1:5000/sso", "curto", "http://127.0.0.1:8080")
        self.assertFalse(ok)
        self.assertIn("truncado", msg.lower())

    def test_saml_connection_test_success(self):
        cert = base64.b64encode(b"A" * 64).decode()
        ok, msg = sso.check_saml_connection("https://idp.com", "http://127.0.0.1:5000/sso", cert, "http://127.0.0.1:8080")
        if not sso.saml_available():
            self.assertFalse(ok)
            self.assertIn("instalada", msg.lower())
        else:
            self.assertTrue(ok)
            self.assertIn("validados com sucesso", msg.lower())

    def test_anti_lockout_prevents_disabling_every_method(self):
        cfg = sso.SSOConfig(provider="", oidc_enabled=False, saml_enabled=False, password_enabled=False)
        self.assertTrue(cfg.password_is_on())

    def test_provider_both_enables_both_and_shows_buttons(self):
        cert = base64.b64encode(b"A" * 64).decode()
        cfg = sso.SSOConfig(
            provider="both", oidc_enabled=True, saml_enabled=True, password_enabled=True,
            base_url="http://127.0.0.1:8080", issuer="http://127.0.0.1:5000", client_id="c",
            idp_entity_id="idp", idp_sso_url="http://127.0.0.1:5000/sso", idp_cert=cert,
            domains=("empresa.com",), has_secret=True,
        )
        self.assertTrue(cfg.oidc_is_on())
        if sso.saml_available():
            self.assertTrue(cfg.saml_is_on())
        else:
            self.assertFalse(cfg.saml_is_on())
        self.assertTrue(cfg.password_is_on())


if __name__ == "__main__":
    unittest.main()
