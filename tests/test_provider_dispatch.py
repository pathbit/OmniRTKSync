"""Regressions of the provider dispatch, of persistence and of the refresh count.

Each test here was born from a comment of the automated PR review:

- a local connection carries a placeholder key, so the generic key handler
  swallowed it before the local handler and the catalog was never discovered;
- the probe result was returned by the provider and **discarded** by the engine:
  the dashboard reloaded the old row and a refused key stayed green on the
  screen;
- stamping the time of a check turned into "credential refreshed";
- an empty catalog was reported as an instance that is down;
- a 5xx from the provider turned into "valid credential";
- a custom `baseUrl` (Azure, proxy) lost to the substring match.
"""

import os
import sqlite3
import tempfile
import unittest.mock
from contextlib import closing

from omni_rtksync.credential_check import (
    STATE_UNREACHABLE,
    STATE_VALID,
    CheckResult,
    _classify,
    check_api_key,
)
from omni_rtksync.gateway import get_all_connections, update_connection_health
from omni_rtksync.gateway import ApiKeyProvider, LocalProvider


LOCAL = {
    "id": "c-local",
    "provider": "openai-compatible-ollama",
    "name": "Ollama Local",
    "hasApiKey": True,
    "apiKey": "placeholder-key",
    "isOAuth": False,
    "baseUrl": "http://127.0.0.1:11434/v1",
    "providerSpecificData": {"baseUrl": "http://127.0.0.1:11434/v1"},
}
CLOUD = {
    "id": "c-groq",
    "provider": "groq",
    "name": "Groq",
    "hasApiKey": True,
    "apiKey": "gsk_something",
    "isOAuth": False,
}


class TestLocalIsNotTakenByKeyHandler(unittest.TestCase):
    def test_the_api_key_handler_declines_a_local_connection(self):
        self.assertFalse(ApiKeyProvider().can_handle(LOCAL))

    def test_the_local_handler_takes_it(self):
        self.assertTrue(LocalProvider().can_handle(LOCAL))

    def test_a_cloud_key_still_goes_to_the_api_key_handler(self):
        self.assertTrue(ApiKeyProvider().can_handle(CLOUD))
        self.assertFalse(LocalProvider().can_handle(CLOUD))


class TestCheckIsNotRenewal(unittest.TestCase):
    def test_a_plain_validation_does_not_count_as_a_renewal(self):
        provider = ApiKeyProvider(validate_credentials=True)
        with unittest.mock.patch(
            "omni_rtksync.gateway.check_connection",
            return_value=CheckResult(state=STATE_VALID, detail="ok", checked_at="2026-01-01T00:00:00Z"),
        ):
            renewed, data, _ = provider.check_and_refresh(dict(CLOUD))
        self.assertFalse(renewed, "checking a key is not refreshing a key")
        self.assertIsNotNone(data, "but the result has to be written")
        self.assertEqual(data["testStatus"], "active")


class TestEmptyCatalogIsNotAnOutage(unittest.TestCase):
    def test_an_instance_answering_with_no_model_is_still_up(self):
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=([], "")):
            _, data, msgs = LocalProvider().check_and_refresh(dict(LOCAL))
        self.assertEqual(data["testStatus"], "active")
        self.assertTrue(any("empty model catalog" in m for m in msgs))

    def test_an_instance_that_does_not_answer_is_unreachable(self):
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=([], "Connection refused")):
            _, data, _ = LocalProvider().check_and_refresh(dict(LOCAL))
        self.assertEqual(data["testStatus"], "error")
        self.assertEqual(data["credentialState"], "unreachable")


class TestProviderErrorDoesNotValidate(unittest.TestCase):
    def test_5xx_is_unreachable_not_valid(self):
        for status in (500, 502, 503, 504):
            with self.subTest(status=status):
                self.assertEqual(_classify(status), STATE_UNREACHABLE)

    def test_2xx_is_still_valid(self):
        self.assertEqual(_classify(200), STATE_VALID)


class TestDeclaredAddressBeatsName(unittest.TestCase):
    def probed_urls(self, provider, base_url):
        seen_views = []

        def spy(request, timeout, opener=None, spec_invalid=()):
            seen_views.append(request.full_url)
            return CheckResult(state=STATE_VALID, detail="ok", checked_at="2026-01-01T00:00:00Z")

        with unittest.mock.patch("omni_rtksync.credential_check._execute", side_effect=spy):
            check_api_key(provider, "k", base_url=base_url)
        return seen_views

    def test_an_azure_openai_key_never_reaches_api_openai_com(self):
        urls = self.probed_urls("azure-openai", "https://my-org.openai.azure.com/v1")
        self.assertNotIn("api.openai.com", urls[0])
        self.assertIn("my-org.openai.azure.com", urls[0])

    def test_the_vendor_endpoint_is_still_used_when_no_address_is_declared(self):
        urls = self.probed_urls("anthropic", None)
        self.assertIn("api.anthropic.com", urls[0])


class TestProbeResultIsSaved(unittest.TestCase):
    """The engine discarded what the provider returned; this is the proof that it now writes it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        con = sqlite3.connect(self.db)
        # Slice of the real OmniRoute schema, with the columns that matter here.
        con.execute(
            "CREATE TABLE provider_connections ("
            "id TEXT PRIMARY KEY, provider TEXT, name TEXT, access_token TEXT, "
            "refresh_token TEXT, api_key TEXT, expires_at TEXT, test_status TEXT, "
            "last_tested TEXT, last_health_check_at TEXT, last_error TEXT, "
            "rate_limited_until TEXT, provider_specific_data TEXT, "
            "created_at TEXT, updated_at TEXT)"
        )
        con.execute(
            "INSERT INTO provider_connections (id, provider, name, api_key, test_status) "
            "VALUES ('c1','groq','Groq','gsk_x','active')"
        )
        con.commit()
        con.close()

    def stored_row(self):
        return get_all_connections(self.db)[0]

    def test_a_rejected_key_stops_being_green(self):
        self.assertEqual(self.stored_row()["testStatus"], "active")
        update_connection_health(
            self.db, "c1", test_status="invalid", credential_state="invalid", last_error="HTTP 401"
        )
        current = self.stored_row()
        self.assertEqual(current["testStatus"], "invalid")
        self.assertEqual(current["credentialState"], "invalid")
        self.assertEqual(current["lastError"], "HTTP 401")

    def test_the_check_timestamp_feeds_the_last_renewal_column(self):
        self.assertIsNone(self.stored_row()["lastTested"])
        # The timestamp follows a verdict that CHANGED the row. Repeating the state that
        # is already stored rewrites nothing (tests/test_does_not_undo_gateway_writes.py).
        update_connection_health(self.db, "c1", test_status="invalid")
        self.assertIsNotNone(self.stored_row()["lastTested"])

    def test_the_local_catalog_is_persisted(self):
        update_connection_health(self.db, "c1", discovered_models=["llama3.2:3b", "qwen2.5:7b"])
        self.assertEqual(self.stored_row()["discoveredModels"], ["llama3.2:3b", "qwen2.5:7b"])

    def test_writing_health_never_touches_the_credential(self):
        update_connection_health(self.db, "c1", test_status="invalid", discovered_models=[])
        con = sqlite3.connect(self.db)
        key = con.execute("SELECT api_key FROM provider_connections WHERE id='c1'").fetchone()[0]
        con.close()
        self.assertEqual(key, "gsk_x")

    def test_an_unknown_connection_reports_nothing_written(self):
        self.assertFalse(update_connection_health(self.db, "does-not-exist", test_status="invalid"))


class TestRawRowDoesNotLeak(unittest.TestCase):
    """`raw` returned the whole database row, with the three secrets together."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        con = sqlite3.connect(self.db)
        con.execute(
            "CREATE TABLE provider_connections ("
            "id TEXT PRIMARY KEY, provider TEXT, name TEXT, access_token TEXT, "
            "refresh_token TEXT, api_key TEXT, expires_at TEXT, test_status TEXT, "
            "provider_specific_data TEXT, created_at TEXT, updated_at TEXT)"
        )
        con.execute(
            "INSERT INTO provider_connections (id, provider, name, access_token, refresh_token, api_key) "
            "VALUES ('c1','groq','Groq','ya29.SECRET','1//SECRET','gsk_SECRET')"
        )
        con.commit()
        con.close()

    def test_the_projection_has_no_raw_row(self):
        self.assertNotIn("raw", get_all_connections(self.db)[0])

    def test_the_base_url_still_resolves_from_provider_specific_data(self):
        con = sqlite3.connect(self.db)
        con.execute(
            "UPDATE provider_connections SET provider_specific_data = ? WHERE id='c1'",
            ('{"baseUrl": "http://127.0.0.1:11434/v1"}',),
        )
        con.commit()
        con.close()
        self.assertEqual(get_all_connections(self.db)[0]["baseUrl"], "http://127.0.0.1:11434/v1")


if __name__ == "__main__":
    unittest.main()


class TestPerAccountEgress(unittest.TestCase):
    """Which egress address each account uses — read, never written.

    Sharing a single egress address among several accounts of the same provider is
    the state that worries the operator most, and nothing on the dashboard showed it.
    OmniRoute already models everything: the switches live in `provider_connections`
    (`proxy_enabled`, `per_key_proxy_enabled`) and the link in `proxy_assignments`
    with `scope='account'`.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        con = sqlite3.connect(self.db)
        con.execute(
            "CREATE TABLE provider_connections ("
            "id TEXT PRIMARY KEY, provider TEXT, name TEXT, api_key TEXT, "
            "test_status TEXT, proxy_enabled INTEGER, per_key_proxy_enabled INTEGER, "
            "provider_specific_data TEXT, created_at TEXT, updated_at TEXT)"
        )
        con.execute(
            "CREATE TABLE proxy_registry (id TEXT PRIMARY KEY, name TEXT, type TEXT, "
            "host TEXT, port INTEGER, status TEXT)"
        )
        con.execute(
            "CREATE TABLE proxy_assignments (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "proxy_id TEXT NOT NULL, scope TEXT NOT NULL, scope_id TEXT, "
            "position INTEGER NOT NULL DEFAULT 0)"
        )
        con.executemany(
            "INSERT INTO provider_connections (id, provider, name, api_key, test_status, "
            "proxy_enabled, per_key_proxy_enabled) VALUES (?,?,?,?,?,?,?)",
            [
                ("acc-1", "anthropic", "Account A", "k1", "active", 1, 0),
                ("acc-2", "anthropic", "Account B", "k2", "active", 0, 0),
            ],
        )
        con.execute(
            "INSERT INTO proxy_registry VALUES ('p-eu','Egress Frankfurt','http','10.8.0.21',8080,'active')"
        )
        con.execute(
            "INSERT INTO proxy_assignments (proxy_id, scope, scope_id, position) "
            "VALUES ('p-eu','account','acc-1',0)"
        )
        con.commit()
        con.close()

    def by_id(self):
        return {c["id"]: c for c in get_all_connections(self.db)}

    def test_an_account_with_its_own_egress_is_reported_as_bound(self):
        account = self.by_id()["acc-1"]
        self.assertEqual(account["egressProxy"], "Egress Frankfurt")

    def test_an_account_without_a_binding_reports_a_shared_egress(self):
        account = self.by_id()["acc-2"]
        self.assertIsNone(account["egressProxy"])

    def test_an_assignment_of_another_scope_never_binds_the_account(self):
        con = sqlite3.connect(self.db)
        con.execute(
            "INSERT INTO proxy_assignments (proxy_id, scope, scope_id, position) "
            "VALUES ('p-eu','provider','anthropic',0)"
        )
        con.commit()
        con.close()
        # Provider scope is not an account link: acc-2 is still shared.
        self.assertIsNone(self.by_id()["acc-2"]["egressProxy"])

    def test_reading_the_binding_writes_nothing(self):
        query = "SELECT count(*) FROM proxy_assignments"
        with closing(sqlite3.connect(self.db)) as con:
            before_check = con.execute(query).fetchone()[0]
        get_all_connections(self.db)
        with closing(sqlite3.connect(self.db)) as con:
            after = con.execute(query).fetchone()[0]
        self.assertEqual(before_check, after)

    def test_an_older_schema_without_the_proxy_tables_still_lists_connections(self):
        con = sqlite3.connect(self.db)
        con.execute("DROP TABLE proxy_assignments")
        con.execute("DROP TABLE proxy_registry")
        con.commit()
        con.close()
        connections = get_all_connections(self.db)
        self.assertEqual(len(connections), 2)
        self.assertIsNone(connections[0]["egressProxy"])


class TestHostedOllamaIsNotLocal(unittest.TestCase):
    """The "ollama" marker also matches the hosted account.

    Treating `https://ollama.com/v1` as local would send the synchronizer to probe a
    catalog that does not exist there, and would take the connection off the key
    validation path — which is exactly where it needs to be.
    """

    HOSTED = {
        "id": "c-cloud", "provider": "ollama", "name": "Ollama Cloud",
        "hasApiKey": True, "apiKey": "k", "isOAuth": False,
        "baseUrl": "https://ollama.com/v1",
        "providerSpecificData": {"baseUrl": "https://ollama.com/v1"},
    }
    LOCAL = {
        "id": "c-local", "provider": "ollama", "name": "Ollama Local",
        "hasApiKey": True, "apiKey": "k", "isOAuth": False,
        "baseUrl": "http://127.0.0.1:11434/v1",
        "providerSpecificData": {"baseUrl": "http://127.0.0.1:11434/v1"},
    }

    def test_the_hosted_account_goes_to_the_api_key_handler(self):
        self.assertFalse(LocalProvider.is_local_connection(self.HOSTED))
        self.assertTrue(ApiKeyProvider().can_handle(self.HOSTED))

    def test_the_local_instance_still_goes_to_the_local_handler(self):
        self.assertTrue(LocalProvider.is_local_connection(self.LOCAL))
        self.assertFalse(ApiKeyProvider().can_handle(self.LOCAL))

    def test_without_a_declared_address_the_name_still_decides(self):
        without_address = {"id": "c", "provider": "ollama", "name": "x", "hasApiKey": True}
        self.assertTrue(LocalProvider.is_local_connection(without_address))
