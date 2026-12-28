"""Regressions from the third round of automated review of the PR.

What each group protects, in one sentence:

- the rate-limit lock is a **deadline**, and an expired lock left the connection
  yellow forever because nothing erased the mark;
- a newly created local instance said "active" without ever having been probed;
- an OAuth connection that the gateway itself stamped as refused showed up
  healthy only because the token had not expired yet;
- the dashboard announced "instance unreachable" for an empty catalog that the
  cycle had just written as active;
- the probe result was thrown away entirely in databases with a JSON column schema;
- `lastRefreshAt` was read by the dashboard and never written by anyone.
"""

import json
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

from omni_rtksync.gateway import update_connection, update_connection_health
from omni_rtksync.models import ConnectionRecord
from omni_rtksync.render import render_refresh_reason
from omni_rtksync.i18n import translate


def now_plus(seconds: int) -> str:
    """ISO timestamp offset from now."""
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace(
        "+00:00", "Z"
    )


def connection(**data) -> ConnectionRecord:
    base = {"id": "c1", "provider": "groq", "name": "Test"}
    base.update(data)
    return ConnectionRecord(id="c1", provider=base["provider"], name=base["name"], data=base)


class TestExpiredRateLimitLock(unittest.TestCase):
    def test_a_hold_still_in_the_future_keeps_the_connection_limited(self):
        c = connection(apiKey="gsk_x", hasApiKey=True, rateLimitedUntil=now_plus(600))
        self.assertTrue(c.rate_limit_active)
        self.assertEqual(c.health_status, "rate_limited")

    def test_an_expired_hold_releases_the_connection(self):
        c = connection(
            apiKey="gsk_x",
            hasApiKey=True,
            rateLimitedUntil=now_plus(-600),
            credentialState="valid",
        )
        self.assertFalse(c.rate_limit_active, "the provider window has already reopened")
        self.assertEqual(
            c.health_status,
            "active",
            "an expired lock kept the connection yellow forever",
        )

    def test_an_epoch_in_milliseconds_is_understood_too(self):
        future = int((time.time() + 600) * 1000)
        self.assertTrue(connection(apiKey="k", hasApiKey=True, rateLimitedUntil=future).rate_limit_active)
        past = int((time.time() - 600) * 1000)
        self.assertFalse(connection(apiKey="k", hasApiKey=True, rateLimitedUntil=past).rate_limit_active)

    def test_no_hold_at_all_is_not_a_hold(self):
        self.assertFalse(connection(apiKey="k", hasApiKey=True).rate_limit_active)


class TestUnprobedLocalClaimsNoHealth(unittest.TestCase):
    def test_a_brand_new_local_connection_is_not_checked_yet(self):
        c = connection(provider="ollama", baseUrl="http://127.0.0.1:11434/v1")
        self.assertEqual(
            c.health_status,
            "not_checked",
            "with no probe at all, saying 'active' claims a health nobody checked",
        )

    def test_a_probed_local_connection_is_active(self):
        c = connection(provider="ollama", baseUrl="http://127.0.0.1:11434/v1", testStatus="active")
        self.assertEqual(c.health_status, "active")

    def test_a_local_instance_that_did_not_answer_is_unknown(self):
        c = connection(provider="ollama", baseUrl="http://127.0.0.1:11434/v1", testStatus="unreachable")
        self.assertEqual(c.health_status, "unknown")


class TestGatewayStampCounts(unittest.TestCase):
    def test_an_oauth_connection_the_gateway_rejected_is_invalid(self):
        c = connection(
            provider="github",
            accessToken="tok",
            isOAuth=True,
            expiresAt=now_plus(7200),
            testStatus="invalid",
        )
        self.assertEqual(
            c.health_status,
            "invalid",
            "the gateway already knows the credential is broken; ignoring that shows false health",
        )

    def test_a_live_probe_outranks_a_stale_gateway_stamp(self):
        # `test_status` keeps the gateway's last error and does not expire on its own.
        # Once the live probe approves the credential, insisting on the old stamp
        # repeated, in reverse, the contradiction between screen and database.
        c = connection(
            provider="github",
            accessToken="tok",
            isOAuth=True,
            expiresAt=now_plus(7200),
            testStatus="invalid",
            credentialState="valid",
        )
        self.assertEqual(
            c.health_status,
            "active",
            "the live validation beats the gateway's old stamp",
        )

    def test_a_healthy_oauth_connection_is_still_active(self):
        c = connection(
            provider="github",
            accessToken="tok",
            isOAuth=True,
            expiresAt=now_plus(7200),
            testStatus="active",
        )
        self.assertEqual(c.health_status, "active")


class TestDashboardMatchesTheDatabase(unittest.TestCase):
    def test_an_empty_catalog_is_not_reported_as_unreachable(self):
        c = connection(
            provider="ollama",
            baseUrl="http://127.0.0.1:11434/v1",
            testStatus="active",
            discoveredModels=[],
        )
        sentence = render_refresh_reason(c, refresh_margin=900, lang="pt")
        self.assertNotIn(translate("reason.local_unreachable", "pt"), sentence)
        self.assertIn(translate("reason.local_empty", "pt"), sentence)

    def test_an_instance_that_really_did_not_answer_still_says_so(self):
        c = connection(
            provider="ollama",
            baseUrl="http://127.0.0.1:11434/v1",
            testStatus="unreachable",
            discoveredModels=[],
        )
        self.assertIn(translate("reason.local_unreachable", "pt"),
                      render_refresh_reason(c, refresh_margin=900, lang="pt"))


class TestPersistenceInJsonSchema(unittest.TestCase):
    """Databases with a single `data` column lost the whole probe result."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(
            "CREATE TABLE providerConnections (id TEXT PRIMARY KEY, provider TEXT, name TEXT,"
            " data TEXT, createdAt TEXT, updatedAt TEXT)"
        )
        conn.execute(
            "INSERT INTO providerConnections VALUES (?,?,?,?,?,?)",
            (
                "c1",
                "groq",
                "Test",
                json.dumps({"apiKey": "gsk_x", "rateLimitedUntil": now_plus(-60)}),
                "2026-01-01",
                "2026-01-01",
            ),
        )
        conn.commit()
        conn.close()

    def read(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT data FROM providerConnections WHERE id='c1'").fetchone()
        conn.close()
        return json.loads(row["data"])

    def test_the_probe_result_reaches_a_json_schema_database(self):
        ok = update_connection_health(
            self.db,
            "c1",
            test_status="invalid",
            credential_state="invalid",
            last_error="401 from the provider",
            clear_rate_limit=True,
        )
        self.assertTrue(ok, "the probe result has to be written in this schema too")
        d = self.read()
        self.assertEqual(d["testStatus"], "invalid")
        self.assertEqual(d["credentialState"], "invalid")
        self.assertEqual(d["lastError"], "401 from the provider")
        self.assertNotIn("rateLimitedUntil", d, "the expired lock had to go")
        self.assertIn("lastTested", d)

    def test_the_existing_content_is_preserved(self):
        update_connection_health(self.db, "c1", test_status="active")
        self.assertEqual(self.read()["apiKey"], "gsk_x", "writing health cannot erase the credential")

    def test_the_renewal_stamps_its_own_timestamp(self):
        update_connection(self.db, "c1", "new-token", "new-refresh", int(time.time() * 1000))
        d = self.read()
        self.assertIn("lastRefreshAt", d, "refreshing and checking are different events")
        self.assertEqual(d["accessToken"], "new-token")


class TestRefreshStampInRelationalSchema(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(
            "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, name TEXT,"
            " access_token TEXT, refresh_token TEXT, api_key TEXT, expires_at TEXT,"
            " test_status TEXT, provider_specific_data TEXT, updated_at TEXT)"
        )
        conn.execute(
            "INSERT INTO provider_connections VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "c1",
                "google",
                "Account",
                "old",
                "refresh",
                None,
                "2026-01-01T00:00:00Z",
                "active",
                json.dumps({"baseUrl": "https://x.example"}),
                "2026-01-01T00:00:00Z",
            ),
        )
        conn.commit()
        conn.close()

    def test_the_renewal_timestamp_is_written_without_losing_the_rest(self):
        update_connection(self.db, "c1", "token-new", "refresh-new", int(time.time() * 1000))
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM provider_connections WHERE id='c1'").fetchone()
        conn.close()
        provider_data = json.loads(row["provider_specific_data"])
        self.assertIn("lastRefreshAt", provider_data)
        self.assertEqual(
            provider_data["baseUrl"], "https://x.example", "the declared address cannot be lost"
        )
        self.assertEqual(row["access_token"], "token-new")


class TestExpiredLockIsClearedByRealCycle(unittest.TestCase):
    """The cleanup applies to any connection, not only to API key ones.

    The first cut handled the lock inside the API key branch. An OAuth connection —
    which is the common case in OmniRoute — went nowhere near it and the expired
    mark stayed written, leaving the connection yellow forever. This test runs the
    whole cycle against a database with the real relational schema.
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.db = os.path.join(self.dir, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(
            "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, name TEXT,"
            " access_token TEXT, refresh_token TEXT, api_key TEXT, expires_at TEXT,"
            " test_status TEXT, rate_limited_until TEXT, last_tested TEXT, last_error TEXT,"
            " provider_specific_data TEXT, created_at TEXT, updated_at TEXT)"
        )
        conn.execute(
            "INSERT INTO provider_connections VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "c1",
                "github",
                "OAuth account",
                "tok",
                "ref",
                None,
                now_plus(7200),
                "active",
                now_plus(-7200),  # lock expired two hours ago
                None,
                None,
                None,
                "2026-01-01",
                "2026-01-01",
            ),
        )
        conn.commit()
        conn.close()

    def stored_lock(self):
        conn = sqlite3.connect(self.db)
        v = conn.execute("SELECT rate_limited_until FROM provider_connections WHERE id='c1'").fetchone()[0]
        conn.close()
        return v

    def test_an_expired_hold_is_cleared_for_an_oauth_connection(self):
        from omni_rtksync.cli import OmniSyncEngine
        from omni_rtksync.config import Settings

        self.assertIsNotNone(self.stored_lock())
        engine = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        engine.sync_all()
        self.assertIsNone(
            self.stored_lock(),
            "the provider window reopened two hours ago; the mark had to go",
        )


if __name__ == "__main__":
    unittest.main()


class TestProbeSentence(unittest.TestCase):
    """A 400 proves authentication passed; the sentence has to say so."""

    def messages(self, state, detail):
        import unittest.mock
        from omni_rtksync.credential_check import CheckResult
        from omni_rtksync.gateway import ApiKeyProvider

        provider = ApiKeyProvider(validate_credentials=True)
        with unittest.mock.patch(
            "omni_rtksync.gateway.check_connection",
            return_value=CheckResult(state=state, detail=detail, checked_at="2026-01-01T00:00:00Z"),
        ):
            _, _, msgs = provider.check_and_refresh(
                {"id": "c1", "provider": "groq", "name": "T", "apiKey": "gsk_a"}
            )
        return msgs

    def test_a_plain_200_reads_as_a_clean_acceptance(self):
        from omni_rtksync.credential_check import STATE_VALID

        m = " ".join(self.messages(STATE_VALID, "HTTP 200"))
        self.assertIn("Authentication accepted", m)
        self.assertNotIn("refused", m)

    def test_a_400_says_what_the_number_means(self):
        from omni_rtksync.credential_check import STATE_VALID

        m = " ".join(self.messages(STATE_VALID, "HTTP 400"))
        self.assertIn("Authentication accepted", m)
        self.assertIn("probe itself was refused", m)
