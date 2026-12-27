"""A renovação OAuth não segue redirecionamento e não confia no formato da resposta."""

import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from omni_rtksync.gateway import GenericOAuthProvider, GoogleProvider
from omni_rtksync.normalizer import parse_expiry_to_ms

from tests.test_nao_desfaz_o_gateway import Banco


class Endpoint:
    """Endpoint de token em loopback: `/token` responde o que o teste mandar, `/outro` um token."""

    def __init__(self, caso, status=200, corpo=None):
        pedidos = self.pedidos = []
        proprio = json.dumps(corpo).encode("utf-8")
        alheio = json.dumps({"access_token": "token-de-outro-endereco", "expires_in": 3600}).encode("utf-8")

        class Tratador(BaseHTTPRequestHandler):
            def responde(self):
                pedidos.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                codigo, dados = (200, alheio) if self.path == "/outro" else (status, proprio)
                self.send_response(codigo)
                if 300 <= codigo < 400:
                    self.send_header("Location", "/outro")
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

            do_GET = do_POST = responde

            def log_message(self, *_):
                pass

        servidor = ThreadingHTTPServer(("127.0.0.1", 0), Tratador)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        caso.addCleanup(servidor.server_close)
        caso.addCleanup(servidor.shutdown)
        self.url = f"http://127.0.0.1:{servidor.server_address[1]}/token"


def renova_generico(endpoint):
    conexao = {"provider": "claude", "isOAuth": True, "accessToken": "acesso-antigo",
               "refreshToken": "ref-antigo", "expiresAt": "2020-01-01T00:00:00.000Z"}
    with patch.dict(GenericOAuthProvider.KNOWN_TOKEN_URLS, {"claude": endpoint.url}), \
            patch.dict(os.environ, {"CLAUDE_CLIENT_ID": "id-fake"}):
        return GenericOAuthProvider().check_and_refresh(conexao)[:2]


class SemRedirecionamento(unittest.TestCase):
    def test_a_redirect_is_not_followed(self):
        for status in (301, 302, 303, 307):
            with self.subTest(status=status):
                endpoint = Endpoint(self, status=status, corpo={})
                with patch.object(GoogleProvider, "OAUTH_TOKEN_URL", endpoint.url):
                    ok, _, _ = GoogleProvider().refresh("ref-antigo", "id-fake", "segredo-fake")
                self.assertFalse(ok)
                self.assertEqual(renova_generico(endpoint), (False, None))
                self.assertNotIn("/outro", endpoint.pedidos)


class RespostaForaDoFormato(unittest.TestCase):
    def test_an_unusable_expires_in_does_not_lose_the_new_tokens(self):
        for valor in ("abc", None, "", -5, 0, True, 1e30, [3600]):
            with self.subTest(expires_in=valor):
                endpoint = Endpoint(self, corpo={"access_token": "acesso-novo", "refresh_token": "ref-novo",
                                                 "expires_in": valor})
                antes = int(time.time() * 1000)
                renovou, dados = renova_generico(endpoint)
                self.assertTrue(renovou)
                self.assertEqual((dados["accessToken"], dados["refreshToken"]), ("acesso-novo", "ref-novo"))
                self.assertAlmostEqual(dados["expiresAt"], antes + 3600000, delta=5000)

    def test_an_access_token_that_is_not_text_writes_nothing(self):
        for corpo in ({"access_token": 7}, {"access_token": "   "}, ["access_token"]):
            with self.subTest(corpo=corpo):
                self.assertEqual(renova_generico(Endpoint(self, corpo=corpo)), (False, None))


class NoCicloDoGoogle(Banco):
    def test_an_unusable_expires_in_does_not_stop_the_cycle_nor_lose_the_tokens(self):
        for valor in ("abc", None, 1e30):
            with self.subTest(expires_in=valor):
                self.sql("DELETE FROM provider_connections")
                self.insere(provider="antigravity", expires_at="2020-01-01T00:00:00.000Z")
                motor = self.motor()
                resposta = {"access_token": "acesso-novo", "refresh_token": "ref-novo", "expires_in": valor}
                antes = int(time.time() * 1000)
                with patch.object(motor.google_provider, "refresh", return_value=(True, resposta, "OK")), \
                        patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "id-fake", "GOOGLE_CLIENT_SECRET": "s-fake"}), \
                        patch("omni_rtksync.cli.log_msg"):
                    resumo = motor.sync_all()
                linha = self.linha()
                self.assertEqual(resumo["refreshed"], 1)
                self.assertEqual((linha["access_token"], linha["refresh_token"]), ("acesso-novo", "ref-novo"))
                self.assertAlmostEqual(parse_expiry_to_ms(linha["expires_at"]), antes + 3599000, delta=5000)


if __name__ == "__main__":
    unittest.main()
