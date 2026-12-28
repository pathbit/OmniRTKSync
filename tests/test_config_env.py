"""Tests for .env loading and for configuration done entirely with environment variables."""

import os
import tempfile
import unittest
import unittest.mock

from omni_rtksync.config import load_dotenv, Settings


class TestConfigEnv(unittest.TestCase):
    def setUp(self):
        self._orig_env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._orig_env)

    def test_load_dotenv_parses_key_values_and_quotes(self):
        with tempfile.NamedTemporaryFile(mode="w+", delete=False, encoding="utf-8") as f:
            f.write("# Comment\n")
            f.write("TEST_ENV_VAR1=value_one\n")
            f.write('TEST_ENV_VAR2="value with quotes"\n')
            f.write("TEST_ENV_VAR3='value with single quotes'\n")
            f.write("TEST_EXISTING=new_value\n")
            temp_path = f.name

        try:
            os.environ["TEST_EXISTING"] = "original_value"
            load_dotenv(temp_path)

            self.assertEqual(os.environ.get("TEST_ENV_VAR1"), "value_one")
            self.assertEqual(os.environ.get("TEST_ENV_VAR2"), "value with quotes")
            self.assertEqual(os.environ.get("TEST_ENV_VAR3"), "value with single quotes")
            # Must not overwrite variables that already exist
            self.assertEqual(os.environ.get("TEST_EXISTING"), "original_value")
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_settings_from_env_loads_custom_env_file(self):
        with tempfile.NamedTemporaryFile(mode="w+", delete=False, encoding="utf-8") as f:
            f.write("DASHBOARD_USER=custom_admin\n")
            f.write("DASHBOARD_PASSWORD=custom_pass\n")
            f.write("SYNC_INTERVAL=120\n")
            temp_path = f.name

        try:
            os.environ.pop("DASHBOARD_USER", None)
            os.environ.pop("DASHBOARD_PASSWORD", None)
            os.environ.pop("SYNC_INTERVAL", None)

            settings = Settings.from_env(env_file=temp_path)
            self.assertEqual(settings.dashboard_user, "custom_admin")
            self.assertEqual(settings.dashboard_password, "custom_pass")
            self.assertEqual(settings.sync_interval, 120)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)


class TestSettingsFromEnv(unittest.TestCase):
    """Covers the contract: every setting is reachable without opening the dashboard."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "storage.sqlite")
        open(self.db_path, "w").close()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _env(self, **overrides):
        """Clean environment with only the given variables."""
        base = {"DB_PATH": self.db_path, "HOST_HOME": self.tmp_dir.name}
        base.update(overrides)
        return unittest.mock.patch.dict(os.environ, base, clear=True)

    @staticmethod
    def _settings():
        # Nonexistent env_file: isolates the test from any .env in the directory.
        return Settings.from_env(env_file="")

    def test_defaults_without_any_variable(self):
        with self._env():
            s = self._settings()
        self.assertEqual(s.sync_interval, 300)
        self.assertEqual(s.cron_interval, 300)
        self.assertTrue(s.cron_enabled)
        self.assertEqual(s.web_port, 9090)
        self.assertTrue(s.enable_web)
        self.assertFalse(s.dashboard_auth_from_env)

    def test_every_knob_is_reachable_from_the_environment(self):
        with self._env(
            OMNIROUTE_URL="http://gateway:20128",
            SYNC_INTERVAL="60",
            REFRESH_MARGIN="120",
            ENABLE_WEB_DASHBOARD="0",
            WEB_HOST="127.0.0.1",
            WEB_PORT="9999",
            CRON_INTERVAL="45",
            CRON_ENABLED="0",
            DASHBOARD_USER="operator",
            DASHBOARD_PASSWORD="strong-secret",
        ):
            s = self._settings()

        self.assertEqual(s.omniroute_url, "http://gateway:20128")
        self.assertEqual(s.sync_interval, 60)
        self.assertEqual(s.refresh_margin, 120)
        self.assertFalse(s.enable_web)
        self.assertEqual(s.web_host, "127.0.0.1")
        self.assertEqual(s.web_port, 9999)
        self.assertEqual(s.cron_interval, 45)
        self.assertFalse(s.cron_enabled)
        self.assertEqual(s.get_auth_credentials(), ("operator", "strong-secret"))

    def test_cron_interval_defaults_to_sync_interval(self):
        with self._env(SYNC_INTERVAL="90"):
            s = self._settings()
        self.assertEqual(s.cron_interval, 90)

    def test_env_credentials_override_the_saved_file(self):
        """Without this, a single password change on the screen would make the environment inert."""
        with self._env(DASHBOARD_USER="operator", DASHBOARD_PASSWORD="from-env"):
            s = self._settings()
            # Simulates a file previously written by the screen.
            with open(s.get_auth_file_path(), "w", encoding="utf-8") as f:
                f.write('{"user": "from-screen", "password": "from-screen"}')

            self.assertTrue(s.dashboard_auth_from_env)
            self.assertEqual(s.get_auth_credentials(), ("operator", "from-env"))

    def test_screen_cannot_overwrite_env_credentials(self):
        with self._env(DASHBOARD_PASSWORD="from-env"):
            s = self._settings()
            self.assertFalse(s.update_auth_credentials("new", "new-password"))
            self.assertEqual(s.get_auth_credentials(), ("admin", "from-env"))

    def test_saved_credentials_still_win_when_env_is_absent(self):
        """With no variables set, the screen is still the source of truth."""
        with self._env():
            s = self._settings()
            self.assertTrue(s.update_auth_credentials("from-screen", "Screen-Pass1"))
            # The password now lives as a hash in SQLite, so what gets checked is
            # authentication, not text equality.
            self.assertTrue(s.verify_credentials("from-screen", "Screen-Pass1"))
            self.assertFalse(s.verify_credentials("from-screen", "other"))

    def test_default_password_detection(self):
        with self._env():
            s = self._settings()
            self.assertTrue(s.is_default_password())
        with self._env(DASHBOARD_PASSWORD="something-else"):
            s = self._settings()
            self.assertFalse(s.is_default_password())


if __name__ == "__main__":
    unittest.main()
