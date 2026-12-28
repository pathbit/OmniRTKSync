"""A malformed row takes down neither the cycle nor --status.

Measured: `--status` ended in `TypeError: unsupported format string passed to
NoneType.__format__` on finding a row without `test_status`, and any exception
while handling a connection ended the whole cycle -- the connections that came
after it were left without refresh and without probe.

Each case here puts the bad row BEFORE a good one and checks that the good one
was handled. Only fake secrets.
"""

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from omni_rtksync import cli, normalizer
from omni_rtksync.cli import OmniSyncEngine, main, print_status
from omni_rtksync.config import Settings
from omni_rtksync.gateway import (
    get_all_combos,
    get_all_connections,
    update_connection,
    update_connection_health,
)

# No NOT NULL on purpose: it is the row the schema should not allow to exist.
COLUMNS = (
    "id TEXT PRIMARY KEY, provider TEXT, name TEXT, is_active INTEGER DEFAULT 1, access_token TEXT, "
    "refresh_token TEXT, expires_at TEXT, test_status TEXT, last_error TEXT, rate_limited_until TEXT, "
    "last_tested TEXT, api_key TEXT, provider_specific_data TEXT, updated_at TEXT"
)
BEFORE = "2026-01-01T00:00:00.000Z"


class Response200:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Database(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = os.path.join(self.tmp.name, "host")
        os.makedirs(self.host)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({COLUMNS})")
        conn.commit()
        conn.close()
        env = patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": "", "HOST_HOME": self.host})
        env.start()
        self.addCleanup(env.stop)

    def insert_row(self, cid, **columns):
        fields = {"id": cid, "provider": "groq", "name": f"fake-{cid}", "updated_at": BEFORE}
        fields.update(columns)
        conn = sqlite3.connect(self.db)
        conn.execute(
            f"INSERT INTO provider_connections ({', '.join(fields)}) VALUES ({', '.join('?' * len(fields))})",
            list(fields.values()),
        )
        conn.commit()
        conn.close()

    def insert_good_row(self):
        """The last one in the table: it is only probed if the cycle survives the earlier ones."""
        self.insert_row("boa", api_key="sk-fake-boa", test_status="invalid", last_error="HTTP 401")

    def stored_row(self, cid):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM provider_connections WHERE id = ?", (cid,)).fetchone())
        finally:
            conn.close()

    def engine(self):
        engine = OmniSyncEngine(Settings(db_path=self.db, host_home=self.host, enable_web=False,
                                        validate_credentials=True))
        engine.api_provider.opener = lambda req, timeout=None: Response200()
        return engine

    def run_one_cycle(self, engine=None):
        with patch("omni_rtksync.cli.log_msg") as record:
            digest = (engine or self.engine()).sync_all()
        return digest, [c.args for c in record.call_args_list]

    def assert_good_row_was_handled(self):
        self.assertEqual(self.stored_row("boa")["test_status"], "active", "the cycle stopped before the good connection")


class CycleKeepsGoing(Database):
    def test_a_row_without_a_provider_is_reported_once_and_skipped(self):
        self.insert_row("torta", provider=None, name=None, api_key="sk-fake-torta")
        self.insert_good_row()
        digest, lines = self.run_one_cycle()
        self.assert_good_row_was_handled()
        failures = [text for prefix, text in lines if prefix == "FAILURE"]
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("Row outside the expected format (provider empty or not text)", failures[0])
        self.assertIn("nothing was written", failures[0])
        self.assertEqual(self.stored_row("torta")["updated_at"], BEFORE)
        self.assertFalse(digest["success"])
        self.assertEqual(digest["total"], 2)

    def test_a_credential_that_is_not_text_is_neither_used_nor_overwritten(self):
        self.insert_row("blob", provider="codex", access_token=b"\x00\xff-fake", refresh_token="fake-refresh",
                    expires_at="2020-01-01T00:00:00.000Z")
        self.insert_good_row()
        engine = self.engine()
        with patch.object(engine.oauth_provider, "check_and_refresh") as renewal:
            digest, lines = self.run_one_cycle(engine)
        renewal.assert_not_called()
        self.assert_good_row_was_handled()
        failures = [text for prefix, text in lines if prefix == "FAILURE"]
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("access_token is bytes, not text", failures[0])
        after = self.stored_row("blob")
        self.assertEqual(after["access_token"], b"\x00\xff-fake")
        self.assertEqual(after["updated_at"], BEFORE)
        self.assertFalse(digest["success"])

    def test_the_reader_never_hands_out_a_credential_that_is_not_text(self):
        self.insert_row("blob", provider="codex", access_token=b"\x00\xff-fake", refresh_token="fake-refresh")
        self.insert_good_row()
        cached_texts = {c["id"]: c for c in get_all_connections(self.db)}
        self.assertIsNone(cached_texts["blob"]["accessToken"])
        self.assertEqual(cached_texts["blob"]["refreshToken"], "fake-refresh")
        self.assertIn("access_token is bytes", cached_texts["blob"]["defect"])
        self.assertIsNone(cached_texts["boa"]["defect"])

    def test_an_expiry_that_breaks_the_parser_costs_only_its_own_connection(self):
        # Without the per-connection guard the cycle ended at the first conversion that
        # raised. The value "inf" did that; today the converter returns it as "not an
        # instant", and here it is made to raise on purpose.
        self.insert_row("inf", provider="codex", access_token="fake-a", refresh_token="fake-r", expires_at="inf")
        self.insert_good_row()
        converts = normalizer.parse_expiry_to_ms

        def raises_on_inf(value):
            if value == "inf":
                raise OverflowError("cannot convert float infinity to integer")
            return converts(value)

        # The cycle holds the imported name; the providers import at call time.
        with patch.object(cli, "parse_expiry_to_ms", side_effect=raises_on_inf), patch.object(
            normalizer, "parse_expiry_to_ms", side_effect=raises_on_inf
        ):
            digest, lines = self.run_one_cycle()
        self.assert_good_row_was_handled()
        failures = [text for prefix, text in lines if prefix == "FAILURE"]
        self.assertEqual(len(failures), 1, failures)
        self.assertIn(
            "[codex · fake-inf] Connection skipped in this cycle: unexpected error while handling it (OverflowError)",
            failures[0],
        )
        self.assertFalse(digest["success"])
        self.assertEqual(len(digest["errors"]), 1)

    def test_the_log_line_names_the_error_type_and_never_its_text(self):
        self.insert_row("k1", api_key="sk-fake-k1")
        self.insert_good_row()
        engine = self.engine()
        probe_result = engine.api_provider.check_and_refresh

        def breaks_on_first(connection):
            if connection["id"] == "k1":
                raise TypeError("unexpected value: sk-fake-k1")
            return probe_result(connection)

        with patch.object(engine.api_provider, "check_and_refresh", side_effect=breaks_on_first):
            digest, lines = self.run_one_cycle(engine)
        self.assert_good_row_was_handled()
        failures = [text for prefix, text in lines if prefix == "FAILURE"]
        self.assertEqual(len(failures), 1, failures)
        self.assertIn("(TypeError)", failures[0])
        self.assertFalse([text for _, text in lines if "sk-fake-k1" in text])
        self.assertNotIn("sk-fake-k1", str(digest))

    def test_a_database_error_is_not_swallowed_as_a_bad_row(self):
        """A locked database applies to every row: whoever called the cycle is the one that reports it."""
        self.insert_good_row()
        with patch.object(cli, "update_connection_health", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                self.engine().sync_all()

    def test_once_exits_1_with_the_usual_message(self):
        self.insert_row("torta", provider=None, api_key="sk-fake-torta")
        error = io.StringIO()
        with patch("sys.argv", ["omnirtksync", "--db-path", self.db, "--once"]), patch.dict(
            os.environ, {"CREDENTIAL_CHECK_ENABLED": "0", "DB_PATH": self.db, "LOG_TO_STDOUT": "0"}
        ), contextlib.redirect_stderr(error), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as output:
                main()
        self.assertEqual(output.exception.code, 1)
        self.assertIn("One or more connections could not be synchronized", error.getvalue())
        self.assertNotIn("Traceback", error.getvalue())


class UnreadableJsonIsNotReplaced(Database):
    UNREADABLE = "{this is not JSON"

    def test_a_probe_result_is_written_and_the_unreadable_column_is_left_alone(self):
        self.insert_row("k1", api_key="sk-fake-k1", test_status="invalid", provider_specific_data=self.UNREADABLE)
        self.insert_good_row()
        self.run_one_cycle()
        self.assert_good_row_was_handled()
        after = self.stored_row("k1")
        self.assertEqual(after["test_status"], "active")
        self.assertEqual(after["provider_specific_data"], self.UNREADABLE)

    def test_neither_writer_replaces_what_it_could_not_read(self):
        for content in (self.UNREADABLE, "[1, 2]", "enc:v2:format-this-version-does-not-know"):
            with self.subTest(provider_specific_data=content):
                cid = f"c{len(content)}"
                self.insert_row(cid, provider="codex", access_token="fake-a", refresh_token="fake-r",
                            test_status="error", provider_specific_data=content)
                self.assertTrue(update_connection(self.db, cid, "fake-new", "fake-new-r", 1893456000000))
                self.assertTrue(update_connection_health(self.db, cid, test_status="invalid",
                                                         credential_state="invalid"))
                after = self.stored_row(cid)
                self.assertEqual(after["access_token"], "fake-new")
                self.assertEqual(after["test_status"], "invalid")
                self.assertEqual(after["provider_specific_data"], content)

    def test_the_control_an_empty_or_valid_column_is_still_written(self):
        for cid, content in (("empty", None), ("object", '{"baseUrl": "http://fake.invalid"}')):
            with self.subTest(provider_specific_data=content):
                self.insert_row(cid, provider="codex", access_token="fake-a", refresh_token="fake-r",
                            provider_specific_data=content)
                self.assertTrue(update_connection(self.db, cid, "fake-new", "fake-new-r", 1893456000000))
                self.assertIn("lastRefreshAt", self.stored_row(cid)["provider_specific_data"])


class StatusDoesNotDrop(Database):
    def status(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            print_status(Settings(db_path=self.db, host_home=self.host))
        return output.getvalue()

    def test_a_row_without_test_status_is_printed(self):
        # The measured row: test_status NULL, which is how the gateway writes an account
        # that nobody has tested yet.
        self.insert_row("new", provider="openai", api_key="sk-fake-new", test_status=None)
        output = self.status()
        self.assertRegex(output, r"openai\s+fake-new\s+API Key\s+\[-\] not_checked")

    def test_null_and_non_text_fields_are_printed_and_the_defect_is_named(self):
        self.insert_row("torta", provider=None, name=None, api_key="sk-fake-torta", test_status=None)
        self.insert_row("blob", provider="codex", name=12345, access_token=b"\x00\xff-fake")
        self.insert_good_row()
        output = self.status()
        self.assertIn("Registered connections (3)", output)
        self.assertIn("12345", output)
        self.assertIn("fake-boa", output)
        self.assertIn("[!] row outside the expected format: provider empty or not text", output)
        self.assertIn("[!] row outside the expected format: access_token is bytes, not text", output)
        self.assertNotIn("fake-boa\n      [!]", output)

    def test_a_combo_whose_models_column_is_not_a_list_counts_zero(self):
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE combos (id TEXT PRIMARY KEY, name TEXT, kind TEXT, models TEXT)")
        conn.execute("INSERT INTO combos VALUES ('1', 'null', 'fallback', NULL)")
        conn.execute("INSERT INTO combos VALUES ('2', 'object', 'fallback', '{\"a\": 1}')")
        conn.execute("INSERT INTO combos VALUES ('3', 'bom', 'fallback', '[\"a\", \"b\"]')")
        conn.commit()
        conn.close()
        self.assertEqual([c["models"] for c in get_all_combos(self.db)], [[], [], ["a", "b"]])
        output = self.status()
        self.assertIn("null (0 models)", output)
        self.assertIn("bom (2 models)", output)


if __name__ == "__main__":
    unittest.main()
