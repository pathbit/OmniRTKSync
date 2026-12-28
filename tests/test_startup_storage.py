"""The dashboard storage needs to be born at startup, inside the data volume.

Before this, when the DB_PATH directory did not exist yet -- which is the state
of the first boot, because the one that creates this directory is the gateway --
the path resolution silently fell back to $HOME. The preferences database, where
the dashboard password lives, was written outside the volume: the password
vanished when the container was recreated and the dashboard went back to asking
for the recovery credential.
"""

import os
import tempfile
import unittest.mock

from omni_rtksync.auth import read_db_credentials, write_db_credentials
from omni_rtksync.config import Settings


class TestStorageAtStartup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Path that does NOT exist yet, on purpose.
        self.data_dir = os.path.join(self.tmp.name, "app", "data", "db")
        self.db_path = os.path.join(self.data_dir, "data.sqlite")
        self.assertFalse(os.path.exists(self.data_dir))

    def settings(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DATA_DIR", None)
            return Settings(db_path=self.db_path, validate_credentials=False)

    def test_the_data_directory_is_created_not_bypassed(self):
        path = self.settings().get_auth_file_path()
        self.assertTrue(os.path.isdir(self.data_dir), "o diretorio de dados tem de ser criado")
        self.assertEqual(os.path.dirname(path), self.data_dir)

    def test_the_preferences_database_lives_beside_the_gateway_database(self):
        prefs = self.settings().get_prefs_path()
        self.assertEqual(os.path.dirname(prefs), self.data_dir)
        self.assertNotEqual(
            os.path.dirname(prefs),
            os.path.expanduser("~"),
            "a senha do painel nao pode ser gravada fora do volume de dados",
        )

    def test_the_password_survives_a_second_resolution(self):
        """Simulates recreating the container: resolving again has to find the same password."""
        prefs = self.settings().get_prefs_path()
        self.assertTrue(write_db_credentials(prefs, "admin", "Sample1!"))

        # Second resolution, with the directory now existing.
        prefs_again = self.settings().get_prefs_path()
        self.assertEqual(prefs, prefs_again)
        self.assertIsNotNone(read_db_credentials(prefs_again))

    def test_a_read_only_path_still_falls_back_instead_of_crashing(self):
        settings = Settings(db_path="/proc/nao-pode-criar/data.sqlite", validate_credentials=False)
        path = settings.get_auth_file_path()
        # It does not raise; it falls back to home, which is the only writable place left.
        self.assertTrue(path.endswith(".dashboard_auth.json"))


if __name__ == "__main__":
    unittest.main()
