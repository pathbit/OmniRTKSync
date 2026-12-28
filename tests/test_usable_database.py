"""The synchronizer only touches a database it recognizes as OmniRoute's.

`storage.sqlite` and `provider_connections` are not names exclusive to this
gateway. gomniroute (a rewrite in Go) uses both with other columns and other
types: `id INTEGER`, `label`, `expires_at INTEGER` in seconds. Measured live, a
`--once` against it exited with code 0 and rewrote `expires_at` and `updated_at`
-- numeric columns -- with ISO text, and `--status` ended in a traceback. The
rewrite in Rust, on the other hand, has no SQLite at all: it keeps its state in
JSON files, and the synchronizer stayed "waiting for the database" forever.

`db_is_usable` answers before any read or write, and never creates or modifies
anything.
"""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from omni_rtksync import gateway
from omni_rtksync.cli import OmniSyncEngine, main
from omni_rtksync.config import Settings
from omni_rtksync.gateway import (
    REQUIRED_COLUMNS,
    db_not_created_yet,
    db_is_usable,
    get_all_connections,
    get_db_connection,
    normalize_expiry_format,
    update_connection,
    update_connection_health,
)

# Table of gomniroute v1.1.1, copied from the database the gateway itself created
# in the live test (measured columns and types; the original comments were left out).
GOMNIROUTE_SCHEMA = """
CREATE TABLE provider_connections (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  provider              TEXT    NOT NULL,
  label                 TEXT    NOT NULL DEFAULT '',
  auth_type             TEXT    NOT NULL DEFAULT 'apikey',
  api_key               TEXT,
  access_token          TEXT,
  refresh_token         TEXT,
  id_token              TEXT,
  expires_at            INTEGER,
  scope                 TEXT,
  account_id            TEXT,
  base_url              TEXT,
  provider_specific     TEXT,
  is_active             INTEGER NOT NULL DEFAULT 1,
  priority              INTEGER NOT NULL DEFAULT 0,
  global_priority       INTEGER NOT NULL DEFAULT 0,
  weight                INTEGER NOT NULL DEFAULT 1,
  max_concurrent        INTEGER NOT NULL DEFAULT 0,
  rate_limited_until    INTEGER NOT NULL DEFAULT 0,
  backoff_level         INTEGER NOT NULL DEFAULT 0,
  consecutive_failures  INTEGER NOT NULL DEFAULT 0,
  consecutive_use_count INTEGER NOT NULL DEFAULT 0,
  test_status           TEXT    NOT NULL DEFAULT '',
  last_error            TEXT,
  last_error_type       TEXT,
  error_code            TEXT,
  last_used_at          INTEGER NOT NULL DEFAULT 0,
  last_success_at       INTEGER NOT NULL DEFAULT 0,
  created_at            INTEGER NOT NULL DEFAULT 0,
  updated_at            INTEGER NOT NULL DEFAULT 0
)
"""

ENVIRONMENT = {"CREDENTIAL_CHECK_ENABLED": "0", "DATA_DIR": "", "DASHBOARD_RECOVERY_HASH": ""}


def dump(path):
    """Logical content of the database, with the type of each value: INTEGER 1 is not TEXT '1'."""
    conn = sqlite3.connect(path)
    try:
        lines = list(conn.iterdump())
        types = conn.execute(
            "SELECT id, typeof(id), typeof(expires_at), typeof(updated_at) FROM provider_connections"
        ).fetchall()
    finally:
        conn.close()
    return lines, types


def fingerprint(path):
    with open(path, "rb") as file_path:
        return hashlib.sha256(file_path.read()).hexdigest()


def run_cli(*args_list, env=None):
    """Runs the CLI and returns (exit code, stdout, stderr)."""
    output, error = io.StringIO(), io.StringIO()
    code = 0
    with patch.dict(os.environ, {**ENVIRONMENT, **(env or {})}), patch(
        "sys.argv", ["omnirtksync", *args_list]
    ), redirect_stdout(output), redirect_stderr(error):
        try:
            main()
        except SystemExit as end:
            code = end.code if isinstance(end.code, int) else 1
    return code, output.getvalue(), error.getvalue()


class ForeignProjectDatabaseIsRefused(unittest.TestCase):
    """The gomniroute schema: same file, same table, other types."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(GOMNIROUTE_SCHEMA)
        conn.executemany(
            "INSERT INTO provider_connections "
            "(provider, label, auth_type, api_key, access_token, refresh_token, expires_at, rate_limited_until) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [
                ("claude", "fake-oauth-expiring", "oauth", None, "fake-access-AAAA", "fake-refresh-AAAA", 1798219629, 0),
                ("openai", "fake-apikey", "apikey", "sk-FAKE-0000000000000000", None, None, None, 1798219929),
                ("gemini", "fake-oauth-expired", "oauth", None, "fake-access-BBBB", "fake-refresh-BBBB", 1798215429, 0),
            ],
        )
        conn.commit()
        conn.close()
        self.before_check = dump(self.db)
        self.original_fingerprint = fingerprint(self.db)

    def assert_database_intact(self):
        self.assertEqual(dump(self.db), self.before_check, "the database of another project was altered")
        self.assertEqual(fingerprint(self.db), self.original_fingerprint, "the file changed byte for byte")
        self.assertEqual(
            sorted(name for name in os.listdir(self.tmp.name) if name.startswith("storage.sqlite")),
            ["storage.sqlite"],
            "the check left a SQLite auxiliary file next to the database",
        )

    def test_the_reason_names_the_schema_the_column_and_the_other_project(self):
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("does not have the OmniRoute schema", reason)
        self.assertIn("provider_connections.id", reason)
        self.assertIn("INTEGER", reason)
        self.assertIn("gomniroute", reason)
        self.assertIn("are not supported", reason)
        self.assert_database_intact()

    def test_once_exits_non_zero_and_writes_nothing(self):
        code, output, error = run_cli("--db-path", self.db, "--once", "--no-web")
        self.assertEqual(code, 1)
        self.assertIn("does not have the OmniRoute schema", error)
        self.assertNotIn("Traceback", output + error)
        self.assertNotIn("refreshed", output, "no success summary for a refused database")
        self.assert_database_intact()

    def test_status_exits_non_zero_without_a_traceback(self):
        # Before: TypeError: unsupported format string passed to NoneType.__format__
        code, output, error = run_cli("--db-path", self.db, "--status")
        self.assertEqual(code, 1)
        self.assertIn("does not have the OmniRoute schema", error)
        self.assertNotIn("Traceback", output + error)
        self.assertNotIn("Registered connections", output)
        self.assert_database_intact()

    def test_the_daemon_cycle_is_skipped_and_the_reason_is_logged_once(self):
        engine = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        with patch("omni_rtksync.cli.log_msg") as record:
            first = engine.sync_all()
            second = engine.sync_all()
        for digest in (first, second):
            self.assertFalse(digest["success"])
            self.assertIn("does not have the OmniRoute schema", digest["error"])
            self.assertEqual(digest["refreshed"], 0)
            self.assertEqual(digest["total_connections"], 0)
        failures = [call for call in record.call_args_list if call.args[0] == "FAILURE"]
        self.assertEqual(len(failures), 1, "the reason comes out once per run, not on every cycle")
        self.assertIn("nothing was written", failures[0].args[1])
        self.assert_database_intact()

    def test_a_database_in_wal_mode_gets_no_side_files_from_the_check(self):
        conn = sqlite3.connect(self.db)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.close()
        before_check = sorted(os.listdir(self.tmp.name))
        self.assertFalse(db_is_usable(self.db)[0])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), before_check)


class MissingDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")

    def test_json_state_beside_the_missing_file_means_an_unsupported_gateway(self):
        # omniroute-rust layout: the state is JSON files in the data folder.
        for name in ("provider-connections.json", "dashboard-auth.json"):
            with open(os.path.join(self.tmp.name, name), "w", encoding="utf-8") as file_path:
                file_path.write("[]")
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("JSON files", reason)
        self.assertIn("provider-connections.json", reason)
        self.assertIn("has no storage.sqlite", reason)
        self.assertIn("OmniRTKSync does not work with it", reason)
        self.assertFalse(db_not_created_yet(self.db), "this is not waiting: the database is never going to exist")

        engine = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        digest = engine.sync_all()
        self.assertFalse(digest["success"])
        self.assertFalse(digest.get("waiting_for_gateway"))
        self.assertIn("JSON files", digest["error"])

        code, _, error = run_cli("--db-path", self.db, "--once", "--no-web")
        self.assertEqual(code, 1)
        self.assertIn("JSON files", error)
        self.assertFalse(os.path.exists(self.db))

    def test_the_panel_own_files_are_not_mistaken_for_gateway_state(self):
        with open(os.path.join(self.tmp.name, ".dashboard_auth.json"), "w", encoding="utf-8") as file_path:
            file_path.write("{}")
        self.assertTrue(db_not_created_yet(self.db))
        self.assertIn("not found", db_is_usable(self.db)[1])

    def test_a_missing_file_is_the_waiting_state_for_the_daemon_and_nothing_is_created(self):
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("not found", reason)
        self.assertIn(self.db, reason)

        engine = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        with patch("omni_rtksync.cli.log_msg") as record:
            digest = engine.sync_all()
        self.assertTrue(digest["success"])
        self.assertTrue(digest["waiting_for_gateway"])
        record.assert_called_once_with("INFO", f"Waiting for the gateway to create the database at: {self.db}")
        self.assertFalse(os.path.exists(self.db), "no path may create the gateway database")

    def test_status_and_once_do_not_wait_and_do_not_create_the_file(self):
        for mode in ("--status", "--once"):
            with self.subTest(mode=mode):
                code, output, error = run_cli("--db-path", self.db, mode, "--no-web")
                self.assertEqual(code, 1)
                self.assertIn("not found", error)
                self.assertNotIn("Traceback", output + error)
                self.assertFalse(os.path.exists(self.db))

    def test_opening_never_creates_the_file_even_if_it_vanishes_after_the_check(self):
        # The existence check and the opening are not atomic. Without the `rw` mode in
        # the URI, sqlite3.connect created an empty storage.sqlite here.
        with patch.object(gateway.os.path, "exists", return_value=True):
            with self.assertRaises(sqlite3.OperationalError):
                get_db_connection(self.db)
        self.assertFalse(os.path.isfile(self.db))


class OmniRouteDatabase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")

    def create(self, columns, id_type="TEXT PRIMARY KEY"):
        if os.path.exists(self.db):
            os.remove(self.db)
        definition = ", ".join(
            f"{name} {id_type}" if name == "id" else f"{name} TEXT" for name in columns
        )
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({definition})")
        conn.execute(
            "INSERT INTO provider_connections (id) VALUES ('c1')"
            if "id" in columns and "INTEGER" not in id_type
            else "SELECT 1"
        )
        conn.commit()
        conn.close()

    def test_the_minimal_schema_is_accepted(self):
        self.create(REQUIRED_COLUMNS)
        self.assertEqual(db_is_usable(self.db), (True, ""))

    def test_the_required_columns_are_enough_for_every_statement_of_the_module(self):
        """The list comes from the SQL of the module: with it, no statement fails for a missing column."""
        self.create(REQUIRED_COLUMNS)
        self.assertEqual(len(get_all_connections(self.db)), 1)
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1789226422362))
        self.assertTrue(update_connection(self.db, "c1", "fake-access", "fake-refresh", 1789226422362))
        self.assertTrue(update_connection_health(self.db, "c1", test_status="invalid"))

    def test_each_missing_column_is_named(self):
        for missing_path in REQUIRED_COLUMNS:
            with self.subTest(column=missing_path):
                self.create([c for c in REQUIRED_COLUMNS if c != missing_path])
                usable, reason = db_is_usable(self.db)
                self.assertFalse(usable)
                self.assertIn(f"the provider_connections.{missing_path} column is missing", reason)
                self.assertIn("does not have the OmniRoute schema", reason)

    def test_an_integer_id_is_named_as_mistyped(self):
        self.create(REQUIRED_COLUMNS, id_type="INTEGER PRIMARY KEY")
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("provider_connections.id column is INTEGER", reason)

    def test_a_database_without_the_table_is_refused(self):
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE other (id TEXT)")
        conn.commit()
        conn.close()
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("the provider_connections table is missing", reason)

    def test_a_file_that_is_not_sqlite_is_refused_and_left_alone(self):
        with open(self.db, "w", encoding="utf-8") as file_path:
            file_path.write('[{"id": "conn_1", "provider": "codex"}]' * 8)
        original = fingerprint(self.db)
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("is not a SQLite database", reason)
        self.assertEqual(fingerprint(self.db), original)
        self.assertEqual(os.listdir(self.tmp.name), ["storage.sqlite"])

    def test_an_unreadable_file_says_who_runs_and_who_owns(self):
        self.create(REQUIRED_COLUMNS)
        # `os.access` simulated: the suite may run as root, which reads any mode.
        with patch.object(gateway.os, "access", return_value=False):
            usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("No permission to read", reason)
        self.assertIn(f"uid {os.getuid()}", reason)
        self.assertIn(f"belongs to uid {os.stat(self.db).st_uid}", reason)

    @unittest.skipIf(os.getuid() == 0, "root goes through any folder")
    def test_an_unreachable_folder_is_a_permission_problem_not_a_wait(self):
        self.create(REQUIRED_COLUMNS)
        os.chmod(self.tmp.name, 0o000)
        self.addCleanup(os.chmod, self.tmp.name, 0o700)
        usable, reason = db_is_usable(self.db)
        self.assertFalse(usable)
        self.assertIn("No permission to access", reason)
        self.assertIn(f"uid {os.getuid()}", reason)
        self.assertFalse(db_not_created_yet(self.db))


if __name__ == "__main__":
    unittest.main()
