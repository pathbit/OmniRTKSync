"""--status does not put "ok" in front of an account the gateway refused."""

import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from omni_rtksync.cli import print_status
from omni_rtksync.config import Settings


class StatusMarkers(unittest.TestCase):
    def test_an_expired_account_is_marked_as_an_error(self):
        handle, db = tempfile.mkstemp(suffix=".sqlite")
        os.close(handle)
        self.addCleanup(os.unlink, db)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, name TEXT, "
                         "access_token TEXT, refresh_token TEXT, api_key TEXT, expires_at TEXT, "
                         "test_status TEXT, created_at TEXT, updated_at TEXT)")
            conn.execute("INSERT INTO provider_connections (id, provider, name, api_key, test_status) "
                         "VALUES ('c1', 'groq', 'refused-key', 'k', 'expired')")
        out = io.StringIO()

        with patch("sys.stdout", out):
            print_status(Settings(db_path=db, enable_web=False, validate_credentials=False))

        line = next(line for line in out.getvalue().splitlines() if "refused-key" in line)
        self.assertIn("[ERROR]", line)
        self.assertNotIn("[ok]", line)


if __name__ == "__main__":
    unittest.main()
