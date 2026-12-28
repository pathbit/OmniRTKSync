"""A login found on the host belongs to one account and is applied to that one only."""

import base64
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
import unittest.mock

from omni_rtksync.cli import OmniSyncEngine
from omni_rtksync.config import Settings
from omni_rtksync.gateway import (
    GenericOAuthProvider,
    GoogleProvider,
    HostDiscoveryEngine,
    LocalProvider,
)

HOST_EMAIL = "owner@example.invalid"

SCHEMA = """
CREATE TABLE provider_connections (
    id TEXT PRIMARY KEY, provider TEXT, name TEXT, email TEXT, is_active INTEGER,
    access_token TEXT, refresh_token TEXT, api_key TEXT, expires_at TEXT,
    test_status TEXT, last_tested TEXT, last_error TEXT, last_error_at TEXT,
    last_error_type TEXT, provider_specific_data TEXT, updated_at TEXT
);
"""


def id_token(email):
    claims = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


class HostHome(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.write(".gemini/oauth_creds.json", access_token="ya29.host", refresh_token="1//host",
                   id_token=id_token(HOST_EMAIL), client_id="host-id", client_secret="host-secret")
        self.db = os.path.join(self.home, "storage.sqlite")
        con = sqlite3.connect(self.db)
        con.executescript(SCHEMA)
        con.commit()
        con.close()

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def write(self, relative, **fields):
        path = os.path.join(self.home, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(fields, handle)

    def add(self, row_id, provider, **columns):
        names = ["id", "provider", "name", *columns]
        con = sqlite3.connect(self.db)
        con.execute(f"INSERT INTO provider_connections ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                    (row_id, provider, row_id, *columns.values()))
        con.commit()
        con.close()

    def row(self, row_id):
        con = sqlite3.connect(self.db)
        con.row_factory = sqlite3.Row
        found = dict(con.execute("SELECT * FROM provider_connections WHERE id = ?", (row_id,)).fetchone())
        con.close()
        return found

    def cycle(self, **settings):
        engine = OmniSyncEngine(Settings(db_path=self.db, host_home=self.home, enable_web=False,
                                     **{"validate_credentials": False, **settings}))
        return engine.sync_all()


class AccountsOfTheSameProvider(HostHome):
    def test_an_expiring_account_without_a_refresh_token_borrows_only_its_own_login(self):
        self.add("theirs", "gemini-cli", email="b@example.invalid", access_token="ya29.b",
                 expires_at="2020-01-01T00:00:00.000Z")
        with unittest.mock.patch.object(GoogleProvider, "refresh", return_value=(False, None, "no network")) as sent:
            self.cycle()
        sent.assert_not_called()

    def test_another_account_uses_its_own_refresh_token_with_the_same_app(self):
        self.add("theirs", "gemini-cli", email="b@example.invalid", access_token="ya29.b",
                 refresh_token="1//theirs", expires_at="2020-01-01T00:00:00.000Z")
        with unittest.mock.patch.dict(os.environ, {}, clear=True), \
                unittest.mock.patch.object(GoogleProvider, "refresh",
                                           return_value=(True, {"access_token": "renewed"}, "OK")) as sent:
            self.cycle()
        sent.assert_called_once_with("1//theirs", "host-id", "host-secret")
        self.assertEqual(self.row("theirs")["refresh_token"], "1//theirs")
        self.assertEqual(self.row("theirs")["access_token"], "renewed")

    def test_the_same_account_still_renews_with_its_login(self):
        self.add("mine", "gemini-cli", email=HOST_EMAIL, access_token="ya29.a",
                 expires_at="2020-01-01T00:00:00.000Z")
        with unittest.mock.patch.object(GoogleProvider, "refresh", return_value=(False, None, "no network")) as sent:
            self.cycle()
        sent.assert_called_once_with("1//host", "host-id", "host-secret")

    def test_an_antigravity_account_does_not_borrow_the_gemini_cli_login(self):
        self.add("ag", "antigravity", email=HOST_EMAIL, access_token="ya29.a",
                 expires_at="2020-01-01T00:00:00.000Z")
        with unittest.mock.patch.object(GoogleProvider, "refresh", return_value=(False, None, "no network")) as sent:
            self.cycle()
        sent.assert_not_called()

    def test_another_github_account_keeps_its_token(self):
        self.write(".config/github-copilot/hosts.json",
                   **{"github.com": {"oauth_token": "gho_host", "user": "octo-owner"}})
        provider = GenericOAuthProvider(discovery=HostDiscoveryEngine(host_home=self.home))
        other = {"provider": "github", "accessToken": "gho_theirs", "isOAuth": True,
                 "providerSpecificData": {"githubLogin": "somebody"}}
        self.assertFalse(provider.check_and_refresh(other)[0])


class WordsTheGatewayKnows(HostHome):
    def test_a_refused_key_is_an_error_of_authentication(self):
        self.add("k", "groq", api_key="gsk_fake", test_status="active")
        from omni_rtksync.credential_check import CheckResult, STATE_INVALID
        refused = CheckResult(state=STATE_INVALID, detail="HTTP 401", checked_at="2026-01-01T00:00:00Z")
        with unittest.mock.patch("omni_rtksync.gateway.check_connection", return_value=refused):
            self.cycle(validate_credentials=True)
        stored = self.row("k")
        self.assertEqual(stored["test_status"], "error")
        self.assertEqual(stored["last_error_type"], "upstream_auth_error")
        self.assertIn("HTTP 401", stored["last_error"])
        self.assertTrue(stored["last_error_at"])

    def test_turning_the_check_off_removes_its_old_verdict(self):
        self.add("k", "groq", api_key="gsk_fake", provider_specific_data=json.dumps(
            {"credentialState": "valid", "credentialCheckedAt": "2026-01-01T00:00:00Z", "other": 1}))
        self.cycle(validate_credentials=False)
        self.assertEqual(json.loads(self.row("k")["provider_specific_data"]), {"other": 1})

    def test_an_unreachable_local_instance_and_its_recovery(self):
        self.add("o", "ollama-local", provider_specific_data=json.dumps({"baseUrl": "http://127.0.0.1:9/v1"}))
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=([], "Connection refused")):
            self.cycle()
        stored = self.row("o")
        self.assertEqual((stored["test_status"], stored["last_error_type"]), ("error", "network_error"))
        self.assertEqual(json.loads(stored["provider_specific_data"])["credentialState"], "unreachable")
        with unittest.mock.patch.object(LocalProvider, "discover_models", return_value=(["m"], "")):
            self.cycle()
        stored = self.row("o")
        self.assertEqual(stored["test_status"], "active")
        self.assertIsNone(stored["last_error"])
        self.assertEqual(json.loads(stored["provider_specific_data"])["credentialState"], "valid")

    def test_the_hosted_ollama_account_is_not_a_local_instance(self):
        self.assertFalse(LocalProvider.is_local_connection({"provider": "ollama-cloud"}))
        self.assertTrue(LocalProvider.is_local_connection({"provider": "ollama-local"}))


if __name__ == "__main__":
    unittest.main()
