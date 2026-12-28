"""The synchronizer does not undo what the gateway decided.

Measured against OmniRoute 3.8.56:

- `update_connection` wrote `test_status='active'` over `banned`, which is
  terminal in the gateway, and left the `error_code`/`last_error` of an old
  failure next to the new `active`;
- `token_expires_at` was not written, and the gateway -- which prefers it to
  `expires_at` -- renewed the freshly renewed account again;
- the write started from the snapshot taken at the start of the cycle: a token
  the gateway rotated in the meantime went back to the old one;
- two calls in a row of the probe writer, with the same verdict, rewrote
  `last_tested`, `last_health_check_at`, `updated_at` and `credentialCheckedAt`.

Only fake secrets, and the schema is a slice of the real `provider_connections`.
"""

import base64
import json
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from omni_rtksync import cli, gateway
from omni_rtksync.cli import OmniSyncEngine
from omni_rtksync.config import Settings
from omni_rtksync.models import ConnectionRecord
from omni_rtksync.gateway import (
    TERMINAL_STATUSES,
    REFUSAL_CHANGED,
    get_all_connections,
    normalize_expiry_format,
    to_iso_utc,
    update_connection,
    update_connection_health,
)

COLUMNS = (
    "id TEXT PRIMARY KEY, provider TEXT NOT NULL, auth_type TEXT, name TEXT, "
    "is_active INTEGER DEFAULT 1, access_token TEXT, refresh_token TEXT, expires_at TEXT, "
    "token_expires_at TEXT, test_status TEXT, error_code TEXT, last_error TEXT, "
    "last_error_at TEXT, last_error_type TEXT, last_error_source TEXT, "
    "backoff_level INTEGER DEFAULT 0, rate_limited_until TEXT, last_health_check_at TEXT, "
    "last_tested TEXT, api_key TEXT, provider_specific_data TEXT, email TEXT, "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL"
)
OLD_ERROR = {
    "error_code": "network_error",
    "last_error": "fetch failed",
    "last_error_at": "2026-12-25T17:00:00.000Z",
    "last_error_type": "network",
    "last_error_source": "oauth",
}
NEW_EXPIRY_MS = 1893456000000  # 2030-01-01T00:00:00.000Z


def iso(seconds_from_now):
    return (
        datetime.fromtimestamp(time.time() + seconds_from_now, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class Database(unittest.TestCase):
    columns = COLUMNS

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = os.path.join(self.tmp.name, "host")
        os.makedirs(self.host)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({self.columns})")
        conn.commit()
        conn.close()
        env = patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": "", "HOST_HOME": self.host})
        env.start()
        self.addCleanup(env.stop)

    def insert_row(self, cid="c1", provider="codex", **columns):
        fields = {
            "id": cid, "provider": provider, "name": f"fake-{cid}",
            "access_token": "fake-access-old", "refresh_token": "fake-refresh-old",
            "expires_at": "2026-01-01T00:00:00.000Z", "test_status": "active",
            "created_at": "2026-01-01T00:00:00.000Z", "updated_at": "2026-01-01T00:00:00.000Z",
        }
        if "email TEXT" in self.columns:
            fields["email"] = "owner@example.invalid"
        fields.update(columns)
        conn = sqlite3.connect(self.db)
        conn.execute(
            f"INSERT INTO provider_connections ({', '.join(fields)}) "
            f"VALUES ({', '.join('?' * len(fields))})",
            list(fields.values()),
        )
        conn.commit()
        conn.close()

    def sql(self, instruction, *values):
        conn = sqlite3.connect(self.db)
        conn.execute(instruction, values)
        conn.commit()
        conn.close()

    def stored_row(self, cid="c1"):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM provider_connections WHERE id = ?", (cid,)).fetchone())
        finally:
            conn.close()

    def snapshot(self, cid="c1"):
        return next(c for c in get_all_connections(self.db) if c["id"] == cid)

    def engine(self, **saml_settings):
        saml_settings.setdefault("validate_credentials", False)
        return OmniSyncEngine(Settings(db_path=self.db, host_home=self.host, enable_web=False, **saml_settings))

    def host_codex_credential(self):
        os.makedirs(os.path.join(self.host, ".codex"))
        with open(os.path.join(self.host, ".codex", "auth.json"), "w", encoding="utf-8") as file_path:
            json.dump({"tokens": {"access_token": "fake-host-access", "refresh_token": "fake-host-refresh",
                                  "id_token": "h." + base64.urlsafe_b64encode(b'{"email":"owner@example.invalid"}').decode() + ".s"}}, file_path)


class ATestThatNeverReachedTheProvider(Database):
    def test_the_reader_carries_the_kind_of_error_the_gateway_stored(self):
        self.insert_row(provider="deepseek", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", last_error="fetch failed", last_error_type="network_error")
        self.assertEqual(ConnectionRecord.from_row(self.snapshot()).health_status, "not_checked")


class TerminalStateStays(Database):
    def test_a_renewal_keeps_each_terminal_state_and_its_error_fields(self):
        for state in TERMINAL_STATUSES:
            with self.subTest(state=state):
                self.insert_row(cid=state, test_status=state, **OLD_ERROR)
                self.assertTrue(update_connection(self.db, state, "fake-new", "fake-new-r", NEW_EXPIRY_MS))
                after = self.stored_row(state)
                self.assertEqual(after["access_token"], "fake-new", "the new token is written anyway")
                self.assertEqual(after["test_status"], state)
                for field_name, value in OLD_ERROR.items():
                    self.assertEqual(after[field_name], value)

    def test_a_terminal_state_is_recognised_whatever_its_case_or_padding(self):
        self.insert_row(test_status=" Banned ", **OLD_ERROR)
        self.assertTrue(update_connection(self.db, "c1", "fake-new", "fake-new-r", NEW_EXPIRY_MS))
        after = self.stored_row()
        self.assertEqual(after["test_status"], " Banned ")
        self.assertEqual(after["last_error"], "fetch failed")

    def test_the_terminal_set_is_the_gateway_one(self):
        self.assertEqual(set(TERMINAL_STATUSES), {"banned", "expired", "deactivated", "credits_exhausted"})

    def test_a_renewal_over_an_ordinary_error_writes_active_and_clears_the_error(self):
        # The measured row: 'error' turned into 'active' with network_error next to it.
        self.insert_row(test_status="error", backoff_level=2, **OLD_ERROR)
        self.assertTrue(update_connection(self.db, "c1", "fake-new", "fake-new-r", NEW_EXPIRY_MS))
        after = self.stored_row()
        self.assertEqual(after["test_status"], "active")
        for field_name in OLD_ERROR:
            self.assertIsNone(after[field_name], f"{field_name} was left next to 'active'")
        self.assertEqual(after["backoff_level"], 2, "the backoff is the gateway's; renewing does not prove the quota is back")

    def test_a_cooldown_still_in_force_keeps_the_health_state(self):
        until = iso(1800)
        self.insert_row(test_status="unavailable", rate_limited_until=until, **OLD_ERROR)
        self.assertTrue(update_connection(self.db, "c1", "fake-new", "fake-new-r", NEW_EXPIRY_MS))
        after = self.stored_row()
        self.assertEqual(after["access_token"], "fake-new")
        self.assertEqual(after["test_status"], "unavailable")
        self.assertEqual(after["rate_limited_until"], until)
        self.assertEqual(after["last_error"], "fetch failed")

    def test_a_probe_verdict_does_not_replace_a_terminal_state(self):
        for verdict in ("active", "invalid", "unreachable"):
            with self.subTest(verdict=verdict):
                self.insert_row(cid=verdict, provider="groq", test_status="banned", last_error="banned account")
                update_connection_health(self.db, verdict, test_status=verdict, last_error="HTTP 401")
                after = self.stored_row(verdict)
                self.assertEqual(after["test_status"], "banned")
                self.assertEqual(after["last_error"], "banned account")

    def test_a_valid_probe_over_invalid_clears_the_error_it_left(self):
        self.insert_row(provider="groq", test_status="invalid", last_error="HTTP 401", error_code="401")
        # The cycle returns in last_error the error it read from the row itself.
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", last_error="HTTP 401"))
        after = self.stored_row()
        self.assertEqual(after["test_status"], "active")
        self.assertIsNone(after["last_error"])
        self.assertIsNone(after["error_code"])


class ExpiryInBothColumns(Database):
    def test_a_renewal_writes_the_same_iso_to_both_columns(self):
        self.insert_row(token_expires_at=iso(150))
        self.assertTrue(update_connection(self.db, "c1", "fake-new", "fake-new-r", NEW_EXPIRY_MS))
        after = self.stored_row()
        self.assertEqual(after["expires_at"], "2030-01-01T00:00:00.000Z")
        self.assertEqual(after["token_expires_at"], after["expires_at"])

    def test_normalization_fills_an_empty_or_equally_broken_column(self):
        for cid, before_check in (("empty", None), ("same", "1800000000000")):
            with self.subTest(token_expires_at=before_check):
                self.insert_row(cid=cid, expires_at="1800000000000", token_expires_at=before_check)
                self.assertTrue(normalize_expiry_format(self.db, cid, 1800000000000, read_value="1800000000000"))
                after = self.stored_row(cid)
                self.assertEqual(after["expires_at"], to_iso_utc(1800000000000))
                self.assertEqual(after["token_expires_at"], after["expires_at"])

    def test_normalization_leaves_a_different_expiry_the_gateway_wrote(self):
        from_gateway = iso(8 * 3600)
        self.insert_row(expires_at="1800000000000", token_expires_at=from_gateway)
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1800000000000, read_value="1800000000000"))
        self.assertEqual(self.stored_row()["token_expires_at"], from_gateway)


class WithoutTheNewColumn(Database):
    """Older install, without token_expires_at or provider_specific_data."""

    columns = (
        "id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT, access_token TEXT, "
        "refresh_token TEXT, expires_at TEXT, test_status TEXT, created_at TEXT, updated_at TEXT"
    )

    def test_both_writers_still_work(self):
        self.insert_row(expires_at="1800000000000")
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1800000000000, read_value="1800000000000"))
        self.assertTrue(update_connection(self.db, "c1", "fake-new", "fake-new-r", NEW_EXPIRY_MS))
        self.assertEqual(self.stored_row()["expires_at"], "2030-01-01T00:00:00.000Z")


class ComparesBeforeWriting(Database):
    def gateway_rotates(self, cid="c1"):
        self.sql(
            "UPDATE provider_connections SET access_token = ?, refresh_token = ?, expires_at = ?, "
            "token_expires_at = ? WHERE id = ?",
            "fake-ROTATED-by-gateway-access", "fake-ROTATED-by-gateway-refresh", self.rotation, self.rotation, cid,
        )

    def setUp(self):
        super().setUp()
        self.rotation = iso(8 * 3600)

    def assert_rotation_intact(self):
        after = self.stored_row()
        self.assertEqual(after["access_token"], "fake-ROTATED-by-gateway-access")
        self.assertEqual(after["refresh_token"], "fake-ROTATED-by-gateway-refresh")
        self.assertEqual(after["expires_at"], self.rotation)
        self.assertEqual(after["token_expires_at"], self.rotation)

    def test_a_rotation_between_the_snapshot_and_the_write_aborts_the_write(self):
        self.insert_row()
        snapshot = self.snapshot()
        self.gateway_rotates()
        refusal = []
        did_write = update_connection(
            self.db, "c1", "fake-host-access", "fake-host-refresh", NEW_EXPIRY_MS,
            read_rows=(snapshot["accessToken"], snapshot["refreshToken"]), refusal=refusal,
        )
        self.assertFalse(did_write)
        self.assertEqual(refusal, [REFUSAL_CHANGED])
        self.assert_rotation_intact()

    def test_an_unchanged_row_is_written(self):
        self.insert_row()
        snapshot = self.snapshot()
        self.assertTrue(update_connection(
            self.db, "c1", "fake-host-access", "fake-host-refresh", NEW_EXPIRY_MS,
            read_rows=(snapshot["accessToken"], snapshot["refreshToken"]),
        ))
        self.assertEqual(self.stored_row()["access_token"], "fake-host-access")

    def test_the_cycle_logs_it_and_does_not_count_a_renewal(self):
        self.insert_row()
        self.host_codex_credential()
        real_read = cli.get_all_connections

        def read_then_gateway_rotates(db_path):
            connections = real_read(db_path)
            self.gateway_rotates()
            return connections

        with patch.object(cli, "get_all_connections", side_effect=read_then_gateway_rotates), patch(
            "omni_rtksync.cli.log_msg"
        ) as record:
            digest = self.engine().sync_all()
        self.assert_rotation_intact()
        self.assertEqual(digest["refreshed"], 0)
        self.assertTrue(digest["success"], "the gateway having been faster is not a failure")
        warnings_seen = [c.args[1] for c in record.call_args_list if c.args[0] == "WARNING"]
        self.assertEqual(len(warnings_seen), 1)
        self.assertIn("The gateway changed this connection during the cycle: nothing was written", warnings_seen[0])
        self.assertFalse([c for c in record.call_args_list if c.args[0] == "SUCCESS"])

    def test_an_expired_hold_is_removed_only_if_it_is_still_the_one_that_was_read(self):
        expired_row = iso(-7200)
        self.insert_row(rate_limited_until=expired_row)
        new_row = iso(1800)
        self.sql("UPDATE provider_connections SET rate_limited_until = ? WHERE id = 'c1'", new_row)
        self.assertFalse(update_connection_health(self.db, "c1", clear_rate_limit=True, read_lock=expired_row))
        self.assertEqual(self.stored_row()["rate_limited_until"], new_row)

        self.assertTrue(update_connection_health(self.db, "c1", clear_rate_limit=True, read_lock=new_row))
        self.assertIsNone(self.stored_row()["rate_limited_until"])

    def test_the_cycle_keeps_a_hold_the_gateway_set_after_the_snapshot(self):
        self.insert_row(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    rate_limited_until=iso(-7200))
        new_row = iso(1800)
        real_read = cli.get_all_connections

        def read_then_gateway_locks(db_path):
            connections = real_read(db_path)
            self.sql("UPDATE provider_connections SET rate_limited_until = ? WHERE id = 'c1'", new_row)
            return connections

        with patch.object(cli, "get_all_connections", side_effect=read_then_gateway_locks), patch(
            "omni_rtksync.cli.log_msg"
        ) as record:
            self.engine().sync_all()
        self.assertEqual(self.stored_row()["rate_limited_until"], new_row)
        self.assertTrue([c for c in record.call_args_list if "changed the rate-limit lock" in c.args[1]])

    def test_normalization_does_not_replace_an_expiry_the_gateway_just_wrote(self):
        self.insert_row(expires_at="1800000000000")
        from_gateway = iso(8 * 3600)
        self.sql("UPDATE provider_connections SET expires_at = ? WHERE id = 'c1'", from_gateway)
        self.assertFalse(normalize_expiry_format(self.db, "c1", 1800000000000, read_value="1800000000000"))
        self.assertEqual(self.stored_row()["expires_at"], from_gateway)


class DisabledAccountIsLeftAsIs(Database):
    def test_the_reader_says_whether_the_account_is_active(self):
        self.insert_row(cid="enabled", is_active=1)
        self.insert_row(cid="disabled", is_active=0)
        self.assertTrue(self.snapshot("enabled")["isActive"])
        self.assertFalse(self.snapshot("disabled")["isActive"])

    def test_an_inactive_connection_is_neither_renewed_nor_probed_nor_written(self):
        # Everything the cycle would do on an enabled account: numeric format, expired
        # lock, expired token and a different credential on the host.
        self.insert_row(is_active=0, expires_at="1500000000000", rate_limited_until=iso(-7200))
        self.insert_row(cid="k1", provider="groq", is_active=0, access_token=None, refresh_token=None,
                    api_key="sk-fake")
        self.host_codex_credential()
        before_check = (self.stored_row("c1"), self.stored_row("k1"))
        engine = self.engine(validate_credentials=True)
        with patch.object(engine.oauth_provider, "check_and_refresh") as oauth, patch.object(
            engine.api_provider, "check_and_refresh"
        ) as key, patch.object(engine.local_provider, "check_and_refresh") as local, patch(
            "omni_rtksync.cli.log_msg"
        ) as record:
            digest = engine.sync_all()
        for provider in (oauth, key, local):
            provider.assert_not_called()
        self.assertTrue(digest["success"])
        self.assertEqual((self.stored_row("c1"), self.stored_row("k1")), before_check)
        disabled_rows = [c for c in record.call_args_list if "disabled in the gateway" in c.args[1]]
        self.assertEqual(len(disabled_rows), 2)


class ARefusalTheGatewayRecordedAfterOurProbe(Database):
    """A key the last cycle accepted and the gateway's own test then refused."""

    def refused_after_an_accepted_probe(self):
        probe = {"credentialState": "valid", "credentialCheckedAt": iso(-80)}
        self.insert_row(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", last_error="Invalid API key", last_error_type="upstream_auth_error",
                    last_error_at=iso(-5), rate_limited_until=iso(25), last_tested=iso(-5),
                    provider_specific_data=json.dumps(probe))

    def state(self):
        return ConnectionRecord.from_row(self.snapshot()).health_status

    def test_the_refusal_wins_over_the_older_probe(self):
        self.refused_after_an_accepted_probe()
        self.assertEqual(self.state(), "invalid")

    def test_a_probe_that_accepts_the_key_again_is_recorded_as_newer(self):
        # During the gateway's cooldown the row keeps its "error": only the time
        # of our verdict can say that it came after the refusal.
        self.refused_after_an_accepted_probe()
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"))
        self.assertEqual(self.stored_row()["test_status"], "error")
        self.assertEqual(self.state(), "rate_limited")
        time.sleep(0.01)
        self.assertFalse(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"),
                         "nothing is newer than our verdict now")

    def test_a_cycle_that_accepts_the_key_records_it(self):
        self.refused_after_an_accepted_probe()

        class Accepted:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        engine = self.engine(validate_credentials=True)
        engine.api_provider.opener = lambda request, timeout=None: Accepted()
        with patch("omni_rtksync.cli.log_msg"):
            engine.sync_all()
        self.assertEqual(self.state(), "rate_limited")


class NoChangeNoWrite(Database):
    def test_the_same_verdict_twice_leaves_the_row_alone(self):
        self.insert_row(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="invalid", last_error="HTTP 401")
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"))
        first_page = self.stored_row()
        self.assertEqual(first_page["test_status"], "active")
        self.assertIsNotNone(first_page["last_tested"])
        self.assertIn("credentialCheckedAt", json.loads(first_page["provider_specific_data"]))

        time.sleep(0.01)  # the timestamp has millisecond resolution
        self.assertFalse(
            update_connection_health(self.db, "c1", test_status="active", credential_state="valid"),
            "nothing changed: nothing to write",
        )
        self.assertEqual(self.stored_row(), first_page)

    def test_the_gateway_own_sweep_stamp_is_never_written(self):
        self.insert_row(provider="groq", api_key="sk-fake", test_status="active")
        update_connection_health(self.db, "c1", test_status="invalid", credential_state="invalid", last_error="HTTP 401")
        update_connection_health(self.db, "c1", clear_rate_limit=True)
        self.assertIsNone(self.stored_row()["last_health_check_at"])

        self.sql("UPDATE provider_connections SET last_health_check_at = '2026-12-25T17:00:00.000Z' WHERE id = 'c1'")
        update_connection_health(self.db, "c1", test_status="active", credential_state="valid")
        self.assertEqual(self.stored_row()["last_health_check_at"], "2026-12-25T17:00:00.000Z")

    def test_removing_an_expired_hold_is_not_a_test(self):
        self.insert_row(rate_limited_until=iso(-60))
        self.assertTrue(update_connection_health(self.db, "c1", clear_rate_limit=True))
        after = self.stored_row()
        self.assertIsNone(after["rate_limited_until"])
        self.assertIsNone(after["last_tested"])
        self.assertFalse(update_connection_health(self.db, "c1", clear_rate_limit=True), "there is no lock anymore")

    def test_the_second_cycle_with_live_checks_writes_nothing(self):
        """The default path (CREDENTIAL_CHECK_ENABLED=1), with the provider simulated."""
        self.insert_row(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", **OLD_ERROR)
        self.insert_row(cid="o1", provider="codex", expires_at=iso(86400), token_expires_at=iso(86400))

        class FakeHttpResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        engine = self.engine(validate_credentials=True)
        engine.api_provider.opener = lambda req, timeout=None: FakeHttpResponse()
        with patch("omni_rtksync.cli.log_msg"):
            engine.sync_all()
        first_page = (self.stored_row("c1"), self.stored_row("o1"))
        self.assertEqual(first_page[0]["test_status"], "active")
        self.assertIsNone(first_page[0]["last_error"])

        time.sleep(0.01)
        with patch("omni_rtksync.cli.log_msg"):
            digest = engine.sync_all()
        self.assertTrue(digest["success"])
        self.assertEqual((self.stored_row("c1"), self.stored_row("o1")), first_page, "a cycle with nothing new writes nothing")


class ResponseWithoutTokenKeepsStoredValues(Database):
    """A 200 answer from the provider that brings no token must not cost the stored token.

    Measured before the fix: `{"access_token": null}` in Google's answer wrote NULL
    into `access_token` and logged "OAuth refreshed successfully".
    """

    def google_cycle(self, response):
        self.insert_row(provider="antigravity", expires_at="2020-01-01T00:00:00.000Z")
        engine = self.engine()
        with patch.object(engine.google_provider, "refresh", return_value=(True, response, "OK")), patch.dict(
            os.environ, {"GOOGLE_CLIENT_ID": "fake-client", "GOOGLE_CLIENT_SECRET": "fake-secret"}
        ), patch("omni_rtksync.cli.log_msg") as record:
            digest = engine.sync_all()
        return digest, [c.args for c in record.call_args_list]

    def test_a_google_answer_without_an_access_token_writes_nothing(self):
        for response in ({"access_token": None, "expires_in": 3599}, {"access_token": "", "expires_in": 3599},
                         {"access_token": "   ", "expires_in": 3599}, {"expires_in": 3599}):
            with self.subTest(response=response):
                self.sql("DELETE FROM provider_connections")
                digest, log_records = self.google_cycle(response)
                after = self.stored_row()
                self.assertEqual(after["access_token"], "fake-access-old")
                self.assertEqual(after["refresh_token"], "fake-refresh-old")
                self.assertEqual(after["updated_at"], "2026-01-01T00:00:00.000Z")
                self.assertEqual(digest["refreshed"], 0)
                self.assertFalse(digest["success"])
                self.assertFalse([t for p, t in log_records if p == "SUCCESS"])
                self.assertTrue([t for p, t in log_records if p == "FAILURE" and "without access_token" in t], log_records)

    def test_a_google_answer_with_a_null_refresh_token_keeps_the_stored_one(self):
        digest, _ = self.google_cycle({"access_token": "fake-access-new", "refresh_token": None, "expires_in": 3599})
        after = self.stored_row()
        self.assertEqual(digest["refreshed"], 1)
        self.assertEqual(after["access_token"], "fake-access-new")
        self.assertEqual(after["refresh_token"], "fake-refresh-old")

    def test_a_generic_answer_with_a_null_refresh_token_keeps_the_one_in_use(self):
        class FakeHttpResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return json.dumps({"access_token": "fake-access-new", "refresh_token": None}).encode("utf-8")

        connection = {"provider": "claude", "isOAuth": True, "accessToken": "fake-access-old",
                   "refreshToken": "fake-refresh-old", "expiresAt": "2020-01-01T00:00:00.000Z"}
        with patch.dict(os.environ, {"CLAUDE_CLIENT_ID": "fake-client"}), patch.object(
            gateway.urllib.request.OpenerDirector, "open", return_value=FakeHttpResponse()
        ):
            renewed, data, _ = gateway.GenericOAuthProvider().check_and_refresh(connection)
        self.assertTrue(renewed)
        self.assertEqual(data["accessToken"], "fake-access-new")
        self.assertEqual(data["refreshToken"], "fake-refresh-old")


if __name__ == "__main__":
    unittest.main()
