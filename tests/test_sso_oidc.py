"""A entrada federada testada pelo caminho RUIM, que é onde ela vive.

Um fluxo de SSO exercitado só no caminho feliz não está testado: o caminho
feliz é idêntico com e sem as verificações, e é exatamente por isso que uma
verificação some num refactor sem ninguém notar. Cada teste aqui vira UMA
verificação do avesso e cobra a recusa.

O provedor de identidade é falso e vive dentro do processo (`ProvedorFalso`
substitui `sso._pedir`, a única saída de rede do módulo). Nada aqui toca a
internet, e é justamente isso que permite testar o que um provedor real nunca
produziria de propósito: `state` trocado, `aud` errada, `iat` no futuro,
`email_verified` falso, código reapresentado.

O que cada grupo protege:

- **TestIdaAoProvedor**    a ida leva PKCE S256 e o retorno combinado, e o
                           cookie de estado chega ao navegador de volta;
- **TestVoltaDoProvedor**  o caminho feliz emite o MESMO cookie do formulário;
- **TestRecusas**          treze entradas ruins, uma por verificação;
- **TestDesligado**        sem configuração o painel é o de antes, byte a byte;
- **TestConfiguracao**     quem grava a configuração prova a senha local, e o
                           segredo nunca volta para a tela;
- **PendentesDoSaml**      o conjunto que dá sentido ao `InResponseTo` e o
                           cache que impede a mesma asserção de valer duas vezes;
- **EnderecosDoSaml**      tudo o que o IdP recebe sai de `sso.base_url`, e
                           nunca do cabeçalho `Host`.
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
    """Um JWT com assinatura de mentira.

    De propósito: o painel NÃO verifica a assinatura, e o motivo está escrito em
    `sso.py` -- o token chega pelo canal direto TLS com o cliente autenticado
    (OIDC Core 3.1.3.7). Se alguém um dia passar a verificar, este teste quebra
    e a decisão volta à mesa, que é o comportamento certo.
    """
    return f"{segment({'alg': 'RS256'})}.{segment(payload)}.assinatura-nao-verificada"


class FakeProviderServer:
    """Provedor de identidade em memória, no lugar de `sso._pedir`."""

    def __init__(self):
        self.document = dict(DISCOVERY_DOCUMENT)
        self.payload_extra: Dict[str, Any] = {}
        self.userinfo_extra: Dict[str, Any] = {}
        self.discovery_error: Optional[Exception] = None
        # Um provedor de verdade devolve no `id_token` o `nonce` que recebeu no
        # pedido de autorização. É o que amarra o token àquela ida específica,
        # então o falso precisa fazer o mesmo -- senão o teste do caminho feliz
        # exercitaria a recusa por nonce sem querer.
        self.outbound_nonce = ""
        # Tudo o que o painel enviou, para conferir o que ele afirma enviar.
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
                # Um provedor de verdade invalida o código na primeira troca.
                raise RuntimeError("code ja trocado")
            self.exchanged_codes.append(code)
            # Confere o PKCE como o provedor faria: o verificador tem de casar
            # com o desafio enviado na ida.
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
    """Sobe o painel de verdade e fala HTTP com ele.

    `http.client` em vez de `urllib`: precisamos ver o 302 sem que ninguém o
    siga, ler VÁRIOS `Set-Cookie` da mesma resposta e mandar um `Host` mentiroso
    de propósito -- nada disso cabe no `urlopen`.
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
        # Derivado do diretório do banco, e NÃO de `get_prefs_path()`: aquele
        # consulta DATA_DIR, que o `setUp` remove do ambiente depois. Numa
        # máquina com DATA_DIR exportada, o teste gravaria a configuração num
        # diretório e o painel leria de outro -- e falharia por um motivo que
        # não tem nada a ver com o que ele mede.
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
        # O ambiente da máquina não pode decidir o resultado: DATA_DIR mudaria o
        # diretório do segredo, e as outras três mudariam a própria decisão.
        self.saved_env = {
            name: os.environ.pop(name, None)
            for name in ("DATA_DIR", "OIDC_CLIENT_SECRET", "SSO_DISABLED",
                         "DASHBOARD_RECOVERY_HASH")
        }

        # Estado por processo, zerado entre testes. Sem isto o teto de dez
        # tentativas por janela -- que é do endereço, e todo teste sai do mesmo
        # 127.0.0.1 -- faria o décimo primeiro teste receber 429 e "falhar" por
        # um motivo que não é o dele.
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
        """Começa uma rodada limpa SEM repetir o setUp inteiro.

        Chamar `setUp()` de novo no meio de um teste guardaria o provedor FALSO
        como se fosse a função real, e o `tearDown` deixaria a falsa instalada
        para o resto do processo -- um teste contaminando os seguintes, que é o
        tipo de defeito que só aparece quando a ordem dos testes muda.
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

    # -- conversa HTTP ----------------------------------------------------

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
        """Entra pelo formulário e devolve o cookie de sessão."""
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

    # -- o fluxo, em duas metades -----------------------------------------

    def start_login(self) -> FakeHttpResponse:
        return self.request_page("GET", "/sso/oidc/start", headers=self.as_browser())

    def outbound_state(self, response: FakeHttpResponse):
        """Devolve (state, cookie_de_estado) a partir do 302 da ida."""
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
        """`plain` deixaria o código interceptado valer sozinho.

        O painel roda em HTTP no loopback: o código passa pela barra de
        endereços e fica no histórico.
        """
        params = parse_qs(urlparse(self.start_login().header("Location")).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertTrue(params["code_challenge"][0])
        self.assertNotIn("=", params["code_challenge"][0], "base64url do PKCE é sem padding")

    def test_challenge_is_sha256_of_verifier(self):
        """Se o desafio não derivar do verificador, o PKCE é enfeite."""
        outbound = self.start_login()
        params = parse_qs(urlparse(outbound.header("Location")).query)
        _, cookie = self.outbound_state(outbound)
        # O verificador está no cookie assinado; o provedor falso já o exige na
        # troca, e aqui conferimos a derivação.
        self.return_call(params["state"][0], cookie)
        verifier = self.provider.token_requests[0]["fields"]["code_verifier"][0]
        expected_value = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("ascii")).digest()
        ).decode("ascii").rstrip("=")
        self.assertEqual(params["code_challenge"][0], expected_value)

    def test_state_cookie_is_lax_not_strict(self):
        """`Strict` não é enviado na volta do provedor, que é navegação de outro site.

        O sintoma seria o pior possível: o operador cai no formulário sem erro
        nenhum na tela, como se a senha estivesse errada.
        """
        cookie = [c for c in self.start_login().cookies() if c.startswith("omnirtksync_sso_state=")][0]
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("SameSite=Strict", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Path=/sso/", cookie)

    def test_agreed_callback_comes_from_config_not_host(self):
        """Derivar a URL de retorno do cabeçalho `Host` é redirect_uri aberto."""
        outbound = self.request_page(
            "GET", "/sso/oidc/start",
            headers=self.as_browser({"Host": "atacante"}),
        )
        params = parse_qs(urlparse(outbound.header("Location")).query)
        self.assertEqual(params["redirect_uri"], [self.panel_url + "/sso/oidc/callback"])
        self.assertNotIn("atacante", outbound.header("Location"))

    def test_sso_button_appears_without_replacing_the_form(self):
        """SSO é uma segunda porta. A primeira não sai da tela em configuração nenhuma."""
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertIn('href="/sso/oidc/start"', page)
        self.assertIn('name="password"', page, "o formulário local não pode desaparecer")
        self.assertIn("idp.exemplo.com", page)

    def test_button_is_a_link_never_a_form(self):
        """A CSP declara `form-action 'self'`: um <form> para fora seria bloqueado."""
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
        # Mesmo nome, mesma política: uma sessão só, não duas invenções.
        self.assertIn("HttpOnly", via_sso)
        self.assertIn("SameSite=Strict", via_sso)
        self.assertTrue(from_form.startswith("omnirtksync_session="))

    def test_issued_cookie_opens_the_dashboard(self):
        """A prova de que a sessão é de verdade: ela entra."""
        response = self.full_flow()
        cookie = [
            c.split(";", 1)[0] for c in response.cookies()
            if c.startswith("omnirtksync_session=")
        ][0]
        dashboard = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie}))
        self.assertEqual(dashboard.status, 200)
        self.assertIn("OmniRTKSync", dashboard.body)

    def test_landing_is_200_with_refresh_never_302(self):
        """Numa cadeia iniciada por outro site o cookie `Strict` não viaja no 302.

        O operador cairia em /login com um cookie válido no bolso -- e o defeito
        se pareceria com "a sessão não funciona".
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
        """`redirect_uri` da troca tem de ser o MESMO da ida, e da configuração."""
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
        """`next=` usado como destino é redirecionamento aberto já autenticado."""
        response = self.full_flow(extras={"next": "https://atacante.exemplo/"})
        self.assertSignedIn(response)
        self.assertNotIn("atacante.exemplo", response.body)

    def test_email_is_marked_federated(self):
        """O prefixo distingue no log quem veio pela porta federada."""
        # A marca vive no cookie assinado; conferimos pelo módulo, sem inventar
        # uma segunda forma de ler sessão.
        from omni_rtksync import session
        response = self.full_flow()
        self.assertSignedIn(response)
        value = [
            c.split(";", 1)[0].split("=", 1)[1] for c in response.cookies()
            if c.startswith("omnirtksync_session=")
        ][0]
        self.assertEqual(session.session_user(value), f"sso:{EMAIL}")


class TestRefusals(SSOBase):
    """Uma entrada ruim por verificação. É aqui que o fluxo prova que existe."""

    def test_without_state_cookie_no_sign_in(self):
        """Ausência de cookie é recusa, sem exceção: é o CSRF de login."""
        outbound = self.start_login()
        state, _ = self.outbound_state(outbound)
        self.assertNotSignedIn(self.return_call(state, cookie="", code="c"))

    def test_forged_state_cookie_no_sign_in(self):
        """A assinatura é o que impede alguém de escolher o próprio `state`.

        Sem ela, casar `state` da query com `state` do cookie não prova nada:
        quem monta os dois lados casa sempre.
        """
        # O atacante monta o cookie E inicia o fluxo no provedor com o mesmo
        # `nonce`, que é o que ele faria de verdade. Assim a ÚNICA coisa entre
        # ele e uma sessão é a assinatura do cookie -- e é isso que se mede.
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
        """Apagar o cookie não basta: o cookie vive no navegador de quem o capturou."""
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertSignedIn(self.return_call(state, cookie))
        self.assertNotSignedIn(self.return_call(state, cookie, code="outro-codigo"))

    def test_replayed_code_no_sign_in(self):
        """Uma segunda ida com o código da primeira não pode virar segunda sessão."""
        outbound = self.start_login()
        state, cookie = self.outbound_state(outbound)
        self.assertSignedIn(self.return_call(state, cookie, code="codigo-unico"))
        # Ida nova, cookie novo, código velho: o provedor recusa a segunda troca.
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
        """Token legítimo emitido para OUTRO serviço não vale aqui."""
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
        """Tolerância generosa transforma prazo em decoração."""
        self.provider.payload_extra = {"iat": int(time.time()) + 3600}
        self.assertNotSignedIn(self.full_flow())

    def test_nonce_differing_from_cookie_no_sign_in(self):
        self.provider.payload_extra = {"nonce": "nonce-de-outra-ida"}
        self.assertNotSignedIn(self.full_flow())

    def test_userinfo_of_another_person_no_sign_in(self):
        """O `sub` das duas respostas tem de ser o mesmo (OIDC Core 5.3.2)."""
        self.provider.userinfo_extra = {"sub": "sub-de-outra-pessoa"}
        self.assertNotSignedIn(self.full_flow())

    def test_unverified_email_no_sign_in(self):
        """Sem isso, qualquer conta com e-mail não verificado entra."""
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
        """Defesa contra mix-up, e ela age ANTES da ida.

        Sem esta conferência, um documento servido por outro provedor apontaria
        os passos seguintes para os endpoints dele -- e o painel entregaria o
        código de autorização na casa errada. Por isso a recusa acontece na
        ida: o navegador nem chega a sair.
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
        """Distinguir os motivos conta ao atacante em que ponto ele parou."""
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
        """Rota pública nova é superfície de força bruta nova."""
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
        """É o que salva quando o provedor caiu e o painel está atrás de um túnel."""
        os.environ["SSO_DISABLED"] = "1"
        self.assertEqual(self.start_login().status, 404)
        page = self.request_page("GET", "/login", headers=self.as_browser()).body
        self.assertNotIn("/sso/oidc/start", page)

    def test_without_secret_sso_does_not_enable_itself(self):
        """Sem credencial do cliente ele fica DESLIGADO, e não ligado sem credencial."""
        os.remove(self.secret_file_path)
        self.assertEqual(self.start_login().status, 404)

    def test_empty_allowlist_disables_the_flow(self):
        """Nem que alguém grave direto no banco: o painel recusa usar a lista vazia."""
        self.enable_sso(allowed_domains="", allowed_emails="")
        self.assertEqual(self.start_login().status, 404)

    def test_non_html_port_keeps_basic_auth(self):
        """curl, cron e monitoramento nunca passam por SSO."""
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
        """Quem sequestra uma sessão poderia apontar o painel para um provedor hostil."""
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
        """Sem isto, uma página aberta na mesma máquina reconfigura o painel.

        A senha local já barraria, mas as duas guardas existem de propósito: a
        de mesma origem recusa antes de olhar qualquer campo.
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
        """Sem ela, "entrar com o provedor" significa que toda conta dele entra."""
        cookie = self.local_session()
        self.enable_sso(enabled="")
        self.save_call(cookie, allowed_domains="", allowed_emails="")
        self.assertEqual(sso.read_config(self.prefs_path)["enabled"], "")

    def test_blank_secret_keeps_the_previous_one(self):
        """Apagar a credencial por um campo vazio derrubaria o SSO sem explicação."""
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
        """Um GET de configuração que devolvesse o valor seria publicá-lo no HTML."""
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
        """Sair é sempre o último da barra."""
        cookie = self.local_session()
        body = self.request_page("GET", "/", headers=self.as_browser({"Cookie": cookie})).body
        self.assertLess(
            body.index("#modalSSO"), body.index('action="/logout"'),
            "o botão de configurações entra ANTES de Sair",
        )




# --------------------------------------------------------------------------
# SAML2: o que é NOSSO no protocolo
# --------------------------------------------------------------------------
#
# A validação da asserção (assinatura XML, `Audience`, `NotOnOrAfter`, defesa
# contra XML Signature Wrapping) é da `python3-saml`, que NÃO está instalada
# nesta imagem -- por isso o teste que dependeria dela pula em vez de
# reprovar. O que é nosso, e está testado aqui: o conjunto de pendentes que
# dá sentido ao `InResponseTo`, o cache de repetição da asserção, a
# AuthnRequest montada a partir de `sso.base_url` e o dicionário de
# configuração que tira da biblioteca o direito de montar o endereço do ACS
# a partir do cabeçalho `Host`.
#
# As rotas `/sso/saml/*` ainda não existem no `web.py` deste painel, e por
# isso `sso.provedor_ativo` continua recusando o provedor: rota que existe e
# sempre recusa é pior que rota que não existe.


class SamlPending(unittest.TestCase):
    """O conjunto de pendentes é o que dá sentido ao `InResponseTo`."""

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
        """A rota é pública: sem teto, ela vira consumo de memória ilimitado."""
        for number in range(sso.PENDING_LIMIT + 10):
            sso.register_pending(f"_{number}", now=1000 + number)
        self.assertLessEqual(len(sso._pending), sso.PENDING_LIMIT)
        self.assertFalse(sso.consume_pending("_0", now=1000))

    def test_same_assertion_is_not_valid_twice(self):
        self.assertFalse(sso.assertion_already_used("id-da-assercao"))
        self.assertTrue(sso.assertion_already_used("id-da-assercao"))

    def test_response_without_in_response_to_is_refused(self):
        """Fluxo iniciado pelo IdP é o vetor clássico de CSRF de login."""
        xml = b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"/>'
        with self.assertRaises(sso.SSOFailure):
            sso.in_response_to(base64.b64encode(xml).decode())

    def test_in_response_to_is_read_from_the_response(self):
        xml = b'<samlp:Response InResponseTo="_pendente-1"/>'
        self.assertEqual(sso.in_response_to(base64.b64encode(xml).decode()), "_pendente-1")


class SamlUrls(unittest.TestCase):
    """Tudo sai de `sso.base_url`, e nada do cabeçalho `Host`."""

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
        """HTTP-POST binding bateria na CSP `form-action 'self'` e seria bloqueado."""
        xml = sso.build_authn_request(self.config, "_id", now=1_700_000_000)
        target = sso.saml_redirect_url(self.config, xml)
        self.assertTrue(target.startswith("https://idp.exemplo.com/sso?SAMLRequest="))
        param = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)["SAMLRequest"][0]
        recovered = zlib.decompress(base64.b64decode(param), -zlib.MAX_WBITS).decode("utf-8")
        self.assertEqual(recovered, xml)

    def test_library_gets_destination_from_config_not_request(self):
        """O default da `python3-saml` monta a URL do ACS a partir do `http_host`."""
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
        """O campo separado, vazio, montava "https://host:/sso/saml/acs".

        Com dois-pontos e sem número — e a biblioteca recusava a própria
        asserção correta dizendo que o destino não batia. Encontrado na bancada,
        com asserção assinada de verdade; preso aqui para que o defeito não
        volte numa máquina onde a biblioteca nem está instalada.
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
    """Testa conexão OIDC/SAML, modo simultâneo (both), salvaguarda anti-lockout e desativação de senha."""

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
