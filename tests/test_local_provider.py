"""Tests for local instance discovery (Ollama, vLLM, LM Studio)."""

import http.client
import unittest
import unittest.mock

from omni_rtksync.gateway import LocalProvider


class TestLocalProviderDetection(unittest.TestCase):
    def setUp(self):
        self.provider = LocalProvider()

    def test_recognises_local_provider_names(self):
        for name in ("ollama", "openai-compatible-chat-ollama-local", "vllm-host",
                     "lmstudio", "localai", "llamacpp-server"):
            with self.subTest(provider=name):
                # A facade API key must not turn a local instance into a cloud provider.
                self.assertTrue(self.provider.can_handle({"provider": name, "hasApiKey": True}))

    def test_recognises_a_local_base_url(self):
        for url in ("http://localhost:11434/v1", "http://127.0.0.1:8000/v1",
                    "http://host.docker.internal:11434"):
            with self.subTest(url=url):
                self.assertTrue(
                    self.provider.can_handle({"provider": "custom", "hasApiKey": True, "baseUrl": url})
                )

    def test_does_not_claim_cloud_providers(self):
        self.assertFalse(
            self.provider.can_handle(
                {"provider": "groq", "hasApiKey": True, "baseUrl": "https://api.groq.com/openai/v1"}
            )
        )


class TestModelDiscovery(unittest.TestCase):
    def setUp(self):
        self.provider = LocalProvider()

    def test_parses_the_ollama_catalog_shape(self):
        payload = {"models": [{"name": "llama3.2:3b"}, {"name": "qwen2.5-coder:7b"}]}
        self.assertEqual(
            LocalProvider._extract_model_names(payload), ["llama3.2:3b", "qwen2.5-coder:7b"]
        )

    def test_parses_the_openai_catalog_shape(self):
        payload = {"data": [{"id": "gpt-oss:20b"}, {"id": "phi4"}]}
        self.assertEqual(LocalProvider._extract_model_names(payload), ["gpt-oss:20b", "phi4"])

    def test_ignores_unusable_payloads(self):
        for payload in ([], None, {"models": []}, {"other": [1, 2]}, "text"):
            with self.subTest(payload=payload):
                self.assertEqual(LocalProvider._extract_model_names(payload), [])

    def test_missing_base_url_is_reported(self):
        models, error = self.provider.discover_models("")
        self.assertEqual(models, [])
        self.assertIn("baseUrl", error)

    def test_connection_without_address_gets_no_verdict(self):
        """Nothing was asked of anyone, so nothing is written to the gateway."""
        for provider in ("auggie", "heterion-local"):
            with self.subTest(provider=provider):
                with unittest.mock.patch("omni_rtksync.gateway.urllib.request.urlopen") as urlopen:
                    renewed, updates, notes = self.provider.check_and_refresh(
                        {"id": "1", "provider": provider, "name": "keyless"})
                self.assertFalse(renewed)
                self.assertIsNone(updates)
                self.assertIn("not checked", notes[0])
                urlopen.assert_not_called()

    def test_unreachable_instance_stops_after_the_first_attempt(self):
        """Trying all three endpoints against a dead host just triples the timeout."""
        with unittest.mock.patch("omni_rtksync.gateway.urllib.request.urlopen",
                        side_effect=OSError("Connection refused")) as urlopen:
            models, error = self.provider.discover_models("http://127.0.0.1:11434/v1")
        self.assertEqual(models, [])
        self.assertIn("Connection refused", error)
        self.assertEqual(urlopen.call_count, 1)


class TestAKeyWithALineBreak(unittest.TestCase):
    def test_it_is_not_sent_and_the_error_does_not_quote_it(self):
        """The HTTP client refuses the header and quotes the whole value: that went to the log and the page."""
        for chave in ("sk-SEGREDO-DA-INSTANCIA\n", "sk-SEGREDO\r\n-DA-INSTANCIA"):
            with self.subTest(chave=chave):
                with unittest.mock.patch(
                    "omni_rtksync.gateway.urllib.request.urlopen",
                    side_effect=AssertionError("nothing may leave with this key"),
                ) as urlopen:
                    models, error = LocalProvider().discover_models("http://127.0.0.1:11434/v1", chave)
                self.assertEqual(models, [])
                self.assertIn("line break", error)
                self.assertNotIn("SEGREDO", error)
                urlopen.assert_not_called()


class TestAnAnswerThatIsNotHttp(unittest.TestCase):
    """Another service on the port, or an answer cut short: the instance did not answer, and the cycle gets no error."""

    ERRORS = (http.client.BadStatusLine("SSH-2.0-OpenSSH\x1b[31m"), http.client.IncompleteRead(b"{", 10))

    def test_it_is_reported_by_kind_without_the_text_the_other_side_sent(self):
        for error in self.ERRORS:
            with self.subTest(error=type(error).__name__):
                with unittest.mock.patch(
                    "omni_rtksync.gateway.urllib.request.urlopen", side_effect=error
                ) as urlopen:
                    models, message = LocalProvider().discover_models("http://127.0.0.1:11434/v1", "sk-FAKE")
                self.assertEqual(models, [])
                self.assertEqual(message, f"the answer is not HTTP ({type(error).__name__})")
                # An answer cut short on one path says nothing about the others.
                self.assertEqual(urlopen.call_count, 3)

    def test_the_connection_is_marked_unreachable(self):
        conn = {"provider": "openai-compatible-local", "baseUrl": "http://127.0.0.1:11434/v1", "apiKey": "sk-FAKE"}
        with unittest.mock.patch("omni_rtksync.gateway.urllib.request.urlopen", side_effect=self.ERRORS[0]):
            _, data, messages = LocalProvider().check_and_refresh(conn)
        self.assertEqual(data["credentialState"], "unreachable")
        self.assertNotIn("SSH-2.0", repr(data) + repr(messages))


class TestARequestThatCannotBeBuilt(unittest.TestCase):
    """The error raised before the network quotes the address or a character of the key: only its kind is kept."""

    def test_a_key_that_does_not_fit_a_header(self):
        # Nothing is patched: the HTTP client refuses the header before it opens the connection.
        for key in ("sk-SECRET-\u2026-end", "sk-SECRET-\u043a\u043b\u044e\u0447"):
            with self.subTest(key=ascii(key)):
                models, message = LocalProvider().discover_models("http://127.0.0.1:9/v1", key)
                self.assertEqual(models, [])
                self.assertEqual(message, "the request could not be built (UnicodeEncodeError)")

    def test_an_address_the_client_refuses(self):
        for address, kind in (("localhost/v1", "ValueError"), ("http://127.0.0.1:9/v 1", "InvalidURL")):
            with self.subTest(address=address):
                models, message = LocalProvider().discover_models(address, "sk-FAKE")
                self.assertEqual(models, [])
                self.assertEqual(message, f"the request could not be built ({kind})")


class TestCheckAndRefresh(unittest.TestCase):
    def setUp(self):
        self.provider = LocalProvider()
        self.conn = {"provider": "ollama-local", "baseUrl": "http://127.0.0.1:11434/v1"}

    def test_reachable_instance_records_its_models(self):
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=(["llama3.2:3b"], "")):
            renewed, data, messages = self.provider.check_and_refresh(self.conn)
        # Sondagem local nao conta como renovacao de credencial; o que prova que
        # funcionou e o dicionario devolvido para gravacao.
        self.assertFalse(renewed)
        self.assertIsNotNone(data)
        self.assertEqual(data["discoveredModels"], ["llama3.2:3b"])
        # 'active' is the only value OmniRoute treats as healthy.
        self.assertEqual(data["testStatus"], "active")
        self.assertIn("1 model(s)", messages[0])

    def test_unreachable_instance_is_not_assumed_healthy(self):
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=([], "Connection refused")):
            renewed, data, messages = self.provider.check_and_refresh(self.conn)
        self.assertFalse(renewed)
        self.assertIsNotNone(data)
        self.assertEqual(data["testStatus"], "error")
        self.assertEqual(data["credentialState"], "unreachable")
        self.assertEqual(data["lastErrorType"], "network_error")
        self.assertEqual(data["lastError"], "Connection refused")
        self.assertIn("did not answer", messages[0])


if __name__ == "__main__":
    unittest.main()
