"""The OAuth refresh does not follow redirects and does not trust the shape of the response."""

import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from omni_rtksync.gateway import GenericOAuthProvider, GoogleProvider
from omni_rtksync.normalizer import parse_expiry_to_ms

from tests.test_does_not_undo_gateway_writes import Database


class Endpoint:
    """Token endpoint on loopback: `/token` answers what the test says, `/other` a token."""

    def __init__(self, test_case, status=200, body=None):
        requests_seen = self.requests_seen = []
        own = json.dumps(body).encode("utf-8")
        foreign_db = json.dumps({"access_token": "token-de-outro-endereco", "expires_in": 3600}).encode("utf-8")

        class FakeProxyHandler(BaseHTTPRequestHandler):
            def respond(self):
                requests_seen.append(self.path)
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                code, data = (200, foreign_db) if self.path == "/outro" else (status, own)
                self.send_response(code)
                if 300 <= code < 400:
                    self.send_header("Location", "/outro")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = respond

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeProxyHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        test_case.addCleanup(server.server_close)
        test_case.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}/token"


def refresh_generic(endpoint):
    connection = {"provider": "claude", "isOAuth": True, "accessToken": "acesso-antigo",
               "refreshToken": "ref-antigo", "expiresAt": "2020-01-01T00:00:00.000Z"}
    with patch.dict(GenericOAuthProvider.KNOWN_TOKEN_URLS, {"claude": endpoint.url}), \
            patch.dict(os.environ, {"CLAUDE_CLIENT_ID": "id-fake"}):
        return GenericOAuthProvider().check_and_refresh(connection)[:2]


class NoFollow(unittest.TestCase):
    def test_a_redirect_is_not_followed(self):
        for status in (301, 302, 303, 307):
            with self.subTest(status=status):
                endpoint = Endpoint(self, status=status, body={})
                with patch.object(GoogleProvider, "OAUTH_TOKEN_URL", endpoint.url):
                    ok, _, _ = GoogleProvider().refresh("ref-antigo", "id-fake", "segredo-fake")
                self.assertFalse(ok)
                self.assertEqual(refresh_generic(endpoint), (False, None))
                self.assertNotIn("/outro", endpoint.requests_seen)


class MalformedResponse(unittest.TestCase):
    def test_an_unusable_expires_in_does_not_lose_the_new_tokens(self):
        for value in ("abc", None, "", -5, 0, True, 1e30, [3600]):
            with self.subTest(expires_in=value):
                endpoint = Endpoint(self, body={"access_token": "acesso-novo", "refresh_token": "ref-novo",
                                                 "expires_in": value})
                before_check = int(time.time() * 1000)
                renewed, data = refresh_generic(endpoint)
                self.assertTrue(renewed)
                self.assertEqual((data["accessToken"], data["refreshToken"]), ("acesso-novo", "ref-novo"))
                self.assertAlmostEqual(data["expiresAt"], before_check + 3600000, delta=5000)

    def test_an_access_token_that_is_not_text_writes_nothing(self):
        for body in ({"access_token": 7}, {"access_token": "   "}, ["access_token"]):
            with self.subTest(body=body):
                self.assertEqual(refresh_generic(Endpoint(self, body=body)), (False, None))


class InTheGoogleCycle(Database):
    def test_an_unusable_expires_in_does_not_stop_the_cycle_nor_lose_the_tokens(self):
        for value in ("abc", None, 1e30):
            with self.subTest(expires_in=value):
                self.sql("DELETE FROM provider_connections")
                self.insert_row(provider="antigravity", expires_at="2020-01-01T00:00:00.000Z")
                engine = self.engine()
                response = {"access_token": "acesso-novo", "refresh_token": "ref-novo", "expires_in": value}
                before_check = int(time.time() * 1000)
                with patch.object(engine.google_provider, "refresh", return_value=(True, response, "OK")), \
                        patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "id-fake", "GOOGLE_CLIENT_SECRET": "s-fake"}), \
                        patch("omni_rtksync.cli.log_msg"):
                    digest = engine.sync_all()
                stored_row = self.stored_row()
                self.assertEqual(digest["refreshed"], 1)
                self.assertEqual((stored_row["access_token"], stored_row["refresh_token"]), ("acesso-novo", "ref-novo"))
                self.assertAlmostEqual(parse_expiry_to_ms(stored_row["expires_at"]), before_check + 3599000, delta=5000)


if __name__ == "__main__":
    unittest.main()
