"""With the live check off, the verdict it left on a key goes away instead of staying on screen."""

import json
import os
import sqlite3
import tempfile
import unittest.mock
import urllib.error
from contextlib import closing

from omni_rtksync.cli import OmniSyncEngine
from omni_rtksync.config import Settings
from omni_rtksync.gateway import ApiKeyProvider, get_all_connections, update_connection_health
from omni_rtksync.models import ConnectionRecord


class CheckSwitchedOff(unittest.TestCase):
    def test_the_old_verdict_is_removed(self):
        conn = {"provider": "groq", "apiKey": "k", "credentialState": "invalid"}

        _, data, _ = ApiKeyProvider(validate_credentials=False).check_and_refresh(conn)

        self.assertIsNotNone(data, "nothing was written")
        self.assertEqual(data.get("credentialState"), "")


class StoredVerdict(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "storage.sqlite")
        env = unittest.mock.patch.dict(os.environ, {
            "DB_PATH": self.db, "HOST_HOME": tmp.name, "STORAGE_ENCRYPTION_KEY": "",
        })
        env.start()
        self.addCleanup(env.stop)

    def sql(self, statement, *values):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(statement, values).fetchone()

    def cycle(self, enabled, status=401):
        def refuse(request, timeout=None):
            if status is None:
                raise TimeoutError("probe timed out")
            raise urllib.error.HTTPError(request.full_url, status, "Probe refused", {}, None)

        with unittest.mock.patch.dict(os.environ, {"CREDENTIAL_CHECK_ENABLED": str(int(enabled))}), \
                unittest.mock.patch("omni_rtksync.cli.log_msg"):
            engine = OmniSyncEngine(Settings.from_env(self.db + ".env"))
            engine.api_provider.opener = unittest.mock.Mock(side_effect=refuse)
            self.assertTrue(engine.sync_all()["success"])
            self.assertEqual(engine.api_provider.opener.call_count, int(enabled))

    def rejected_row(self):
        self.sql(
            "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, name TEXT, "
            "api_key TEXT, access_token TEXT, refresh_token TEXT, expires_at TEXT, test_status TEXT, "
            "last_error TEXT, last_error_at TEXT, last_error_type TEXT, last_error_source TEXT, "
            "error_code TEXT, last_health_check_at TEXT, last_tested TEXT, updated_at TEXT, "
            "provider_specific_data TEXT)"
        )
        self.sql(
            "INSERT INTO provider_connections (id, provider, api_key, provider_specific_data) "
            "VALUES ('k', 'groq', 'fake', ?)", json.dumps({"other": 1})
        )
        self.cycle(True)
        self.assertEqual(self.health(), "invalid")
        return dict(self.sql("SELECT * FROM provider_connections"))

    def health(self):
        return ConnectionRecord.from_row(get_all_connections(self.db)[0]).health_status

    def test_disabled_cycle_removes_only_the_probes_refusal(self):
        before = self.rejected_row()
        self.assertEqual(before["last_error_type"], "upstream_auth_error")
        self.cycle(False)
        self.assertEqual(self.health(), "not_checked")
        after = dict(self.sql("SELECT * FROM provider_connections"))
        for name in ("test_status", "last_error", "last_error_at", "last_error_type", "last_tested"):
            self.assertIsNone(after[name], name)
        self.assertEqual(json.loads(after["provider_specific_data"]), {"other": 1})
        self.assertEqual(after["api_key"], "fake")
        self.cycle(False)
        self.assertEqual(dict(self.sql("SELECT * FROM provider_connections")), after)

    def test_inconclusive_checks_keep_the_rejection_until_checks_are_disabled(self):
        before = self.rejected_row()
        for status in (None, 429):
            with self.subTest(status=status):
                self.cycle(True, status)
                self.assertEqual(self.health(), "invalid")
                self.assertEqual(dict(self.sql("SELECT * FROM provider_connections")), before)
        self.cycle(False)
        self.assertEqual(self.health(), "not_checked")
        after = dict(self.sql("SELECT * FROM provider_connections"))
        self.assertEqual(json.loads(after["provider_specific_data"]), {"other": 1})
        self.assertIsNone(after["last_error"])

    def test_gateway_changes_after_the_snapshot_are_not_rolled_back(self):
        before = self.rejected_row()
        later = "2099-01-01T00:00:00Z"
        for field, value in (
            ("last_error", "Gateway rejected the key"), ("last_error_type", "network_error"),
            ("last_error_source", "gateway"), ("error_code", "401"), ("last_error_at", later),
            ("last_tested", later), ("last_health_check_at", later), ("test_status", "active"),
            ("test_status", "banned"), ("test_status", "credits_exhausted"),
        ):
            with self.subTest(field=field, value=value):
                self.sql(f"UPDATE provider_connections SET {field}=?, provider_specific_data=?",
                         value, before["provider_specific_data"])
                expected = dict(self.sql("SELECT * FROM provider_connections"))
                update_connection_health(self.db, "k", credential_state="", test_status="error",
                                         last_error=before["last_error"], last_error_type=before["last_error_type"])
                actual = dict(self.sql("SELECT * FROM provider_connections"))
                self.assertEqual(json.loads(actual.pop("provider_specific_data")), {"other": 1})
                expected.pop("provider_specific_data")
                actual.pop("updated_at")
                expected.pop("updated_at")
                self.assertEqual(actual, expected)
                self.sql(f"UPDATE provider_connections SET {field}=?", before[field])

    def test_a_gateway_failure_already_present_before_the_probe_survives_both_cycles(self):
        self.rejected_row()
        self.sql("UPDATE provider_connections SET last_error='Upstream denial', "
                 "last_error_source='gateway', provider_specific_data='{}'")
        before = dict(self.sql("SELECT * FROM provider_connections"))
        self.cycle(True)
        self.cycle(True, 429)
        self.cycle(False)
        after = dict(self.sql("SELECT * FROM provider_connections"))
        for field in ("test_status", "last_error", "last_error_source", "last_error_at", "last_tested"):
            self.assertEqual(after[field], before[field])
        self.assertEqual(self.health(), "invalid")

    def test_a_changed_rejection_in_an_older_schema_can_still_be_removed(self):
        self.rejected_row()
        self.sql("ALTER TABLE provider_connections RENAME TO original")
        self.sql("CREATE TABLE provider_connections AS SELECT id, provider, name, api_key, "
                 "access_token, refresh_token, expires_at, test_status, last_error, provider_specific_data, "
                 "last_tested, updated_at FROM original")
        self.sql("UPDATE provider_connections SET last_tested=?, provider_specific_data=?", "2020-01-01T00:00:00Z",
                 json.dumps({"credentialState": "invalid", "credentialCheckedAt": "2020-01-01T00:00:00Z"}))
        update_connection_health(self.db, "k", test_status="error", credential_state="invalid",
                                 last_error="API key rejected by the provider (HTTP 403)")
        self.assertIn("403", self.sql("SELECT last_error FROM provider_connections")[0])
        self.cycle(False)
        self.assertEqual(self.health(), "not_checked")

    def test_a_newer_probe_wins_over_the_old_snapshot(self):
        before = self.rejected_row()
        stamp = json.loads(before["provider_specific_data"])["credentialCheckedAt"]
        self.sql("UPDATE provider_connections SET provider_specific_data=?",
                 json.dumps({"credentialState": "valid", "credentialCheckedAt": "2099-01-01T00:00:00Z"}))
        current = dict(self.sql("SELECT * FROM provider_connections"))
        self.assertFalse(update_connection_health(self.db, "k", credential_state="", read_checked_at=stamp))
        self.assertEqual(dict(self.sql("SELECT * FROM provider_connections")), current)

    def test_json_storage_forgets_only_the_original_probe(self):
        self.sql("CREATE TABLE providerConnections (id TEXT PRIMARY KEY, provider TEXT, data TEXT)")
        existing = {"apiKey": "fake", "other": {"untouched": True}}
        self.sql("INSERT INTO providerConnections VALUES ('k', 'groq', ?)", json.dumps(existing))
        update_connection_health(self.db, "k", test_status="error", credential_state="invalid",
                                 last_error="API key rejected by the provider (HTTP 403)")
        rejected = json.loads(self.sql("SELECT data FROM providerConnections")[0])
        self.assertEqual(self.health(), "invalid")
        self.assertFalse(update_connection_health(self.db, "k", credential_state="rate_limited",
                                                  read_checked_at=rejected["credentialCheckedAt"]))
        self.assertEqual(self.health(), "invalid")
        self.assertEqual(json.loads(self.sql("SELECT data FROM providerConnections")[0]), rejected)
        self.assertTrue(update_connection_health(self.db, "k", credential_state=""))
        self.assertEqual(self.health(), "not_checked")
        self.assertEqual(json.loads(self.sql("SELECT data FROM providerConnections")[0]), existing)
        self.assertFalse(update_connection_health(self.db, "k", credential_state=""))
        for change in ({"lastErrorAt": "2099-01-01T00:00:00Z"}, {"testStatus": "expired"},
                       {"lastError": "Gateway rejected the key"}):
            with self.subTest(change=change):
                current = {**rejected, **change}
                self.sql("UPDATE providerConnections SET data=?", json.dumps(current))
                update_connection_health(self.db, "k", credential_state="", test_status="error")
                current.pop("credentialState")
                current.pop("credentialCheckedAt")
                self.assertEqual(json.loads(self.sql("SELECT data FROM providerConnections")[0]), current)


if __name__ == "__main__":
    unittest.main()
