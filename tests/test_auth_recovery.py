"""Tests for the dashboard authentication rule, including the recovery credential."""

import json
import os
import stat
import tempfile
import pathlib
import unittest.mock

from omni_rtksync import cli as omni_rtksync_cli

from omni_rtksync.auth import (
    constant_time_equals,
    derive_recovery_hash,
    ensure_recovery_hash,
    read_stored_credentials,
    resolve_recovery_hash,
    verify_credentials,
)
from omni_rtksync.config import Settings

FACTORY = {"factory_user": "admin", "factory_password": "pathbit"}


class TestVerifyCredentials(unittest.TestCase):
    """The validation order: stored -> factory default (if nothing is stored) -> recovery."""

    def test_factory_credentials_work_while_nothing_is_stored(self):
        self.assertTrue(verify_credentials("admin", "pathbit", stored=None, **FACTORY))

    def test_wrong_factory_password_is_rejected(self):
        self.assertFalse(verify_credentials("admin", "wrong", stored=None, **FACTORY))

    def test_stored_credentials_replace_the_factory_ones(self):
        stored = ("operator", "new-password")
        self.assertTrue(verify_credentials("operator", "new-password", stored=stored, **FACTORY))
        # After the change, the factory password no longer works.
        self.assertFalse(verify_credentials("admin", "pathbit", stored=stored, **FACTORY))

    def test_recovery_hash_always_works_for_admin(self):
        stored = ("operator", "forgotten-password")
        recovery = derive_recovery_hash("secret")
        self.assertTrue(
            verify_credentials("admin", recovery, stored=stored, recovery_hash=recovery, **FACTORY)
        )

    def test_recovery_hash_works_even_before_any_password_change(self):
        recovery = derive_recovery_hash("secret")
        self.assertTrue(
            verify_credentials("admin", recovery, stored=None, recovery_hash=recovery, **FACTORY)
        )

    def test_recovery_hash_only_works_for_the_admin_user(self):
        recovery = derive_recovery_hash("secret")
        self.assertFalse(
            verify_credentials(
                "operator", recovery, stored=None, recovery_hash=recovery, **FACTORY
            )
        )

    def test_everything_else_is_invalid(self):
        stored = ("operator", "new-password")
        recovery = derive_recovery_hash("secret")
        for user, password in [
            ("admin", "pathbit"),
            ("admin", "chute"),
            ("operator", "chute"),
            ("other", "new-password"),
            ("", ""),
            ("admin", ""),
            ("", "new-password"),
        ]:
            with self.subTest(user=user, password=password):
                self.assertFalse(
                    verify_credentials(
                        user, password, stored=stored, recovery_hash=recovery, **FACTORY
                    )
                )

    def test_empty_recovery_hash_never_grants_access(self):
        # With no hash configured, an empty password must not become a master key.
        self.assertFalse(
            verify_credentials("admin", "", stored=None, recovery_hash="", **FACTORY)
        )

    def test_constant_time_equals_handles_none(self):
        self.assertTrue(constant_time_equals("a", "a"))
        self.assertFalse(constant_time_equals("a", None))
        self.assertTrue(constant_time_equals(None, None))


class TestRecoveryHashStorage(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.recovery_file = os.path.join(self.tmp_dir.name, ".dashboard_recovery")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_env_hash_wins(self):
        with unittest.mock.patch.dict(os.environ, {"DASHBOARD_RECOVERY_HASH": "from-env"}, clear=True):
            self.assertEqual(resolve_recovery_hash(self.recovery_file), "from-env")

    def test_generated_hash_is_persisted_and_reused(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            first, generated = ensure_recovery_hash(self.recovery_file)
            self.assertTrue(generated)
            self.assertTrue(first)

            second, generated_again = ensure_recovery_hash(self.recovery_file)
            self.assertFalse(generated_again)
            self.assertEqual(second, first)

    def test_generated_hash_file_is_owner_only(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            ensure_recovery_hash(self.recovery_file)
        mode = stat.S_IMODE(os.stat(self.recovery_file).st_mode)
        self.assertEqual(mode, 0o600)

    def test_unwritable_path_still_returns_a_hash(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            value, generated = ensure_recovery_hash("/proc/not-allowed/recovery")
        self.assertTrue(value)
        self.assertTrue(generated)

    def test_read_stored_credentials_handles_missing_and_corrupt_files(self):
        self.assertIsNone(read_stored_credentials(""))
        self.assertIsNone(read_stored_credentials(os.path.join(self.tmp_dir.name, "does-not-exist")))

        corrupt = os.path.join(self.tmp_dir.name, "corrupt.json")
        with open(corrupt, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNone(read_stored_credentials(corrupt))

        incomplete = os.path.join(self.tmp_dir.name, "incomplete.json")
        with open(incomplete, "w", encoding="utf-8") as f:
            json.dump({"user": "user-only"}, f)
        self.assertIsNone(read_stored_credentials(incomplete))


class TestSettingsAuthIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "data.sqlite")
        open(self.db_path, "w").close()

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _settings(self, **env):
        # The whole environment is replaced (clear=True): without HOME and HOST_HOME here,
        # Settings looked for the host in the home folder of whoever runs the suite.
        base = {"DB_PATH": self.db_path, "DATA_DIR": self.tmp_dir.name,
                "HOME": self.tmp_dir.name, "HOST_HOME": self.tmp_dir.name}
        base.update(env)
        with unittest.mock.patch.dict(os.environ, base, clear=True):
            return Settings.from_env(env_file=""), dict(base)

    def test_full_lifecycle_from_first_boot_to_change_to_recovery(self):
        settings, base = self._settings()
        with unittest.mock.patch.dict(os.environ, base, clear=True):
            # 1. First access. There is no factory password: a static value would be,
            # by definition, a public credential. What opens the door is the
            # credential drawn at random on first boot.
            recovery, generated_now = settings.ensure_recovery_hash()
            self.assertTrue(generated_now)
            self.assertFalse(settings.verify_credentials("admin", "pathbit"))
            self.assertFalse(settings.verify_credentials("admin", ""))
            self.assertTrue(settings.verify_credentials("admin", recovery))

            # 2. The operator changes the password on the screen.
            self.assertTrue(settings.update_auth_credentials("operator", "My-Password1"))
            self.assertTrue(settings.verify_credentials("operator", "My-Password1"))
            self.assertFalse(settings.verify_credentials("admin", "pathbit"))

            # 3. Forgot the password: signs in with admin + recovery hash.
            recovery, _ = settings.ensure_recovery_hash()
            self.assertTrue(settings.verify_credentials("admin", recovery))

            # 4. Any other combination is still invalid.
            self.assertFalse(settings.verify_credentials("admin", "chute"))
            self.assertFalse(settings.verify_credentials("operator", recovery))

    def test_recovery_hash_can_be_pinned_by_environment(self):
        settings, base = self._settings(DASHBOARD_RECOVERY_HASH="fixed-container-hash")
        with unittest.mock.patch.dict(os.environ, base, clear=True):
            settings.update_auth_credentials("operator", "My-Password1")
            self.assertTrue(settings.verify_credentials("admin", "fixed-container-hash"))

    def test_env_authoritative_mode_ignores_the_saved_file(self):
        settings, base = self._settings(DASHBOARD_PASSWORD="from-env")
        with unittest.mock.patch.dict(os.environ, base, clear=True):
            # The screen cannot override the environment.
            self.assertFalse(settings.update_auth_credentials("from-screen", "from-screen"))
            self.assertTrue(settings.verify_credentials("admin", "from-env"))
            self.assertFalse(settings.verify_credentials("from-screen", "from-screen"))


if __name__ == "__main__":
    unittest.main()


class TestRecoveryHashIsNeverLogged(unittest.TestCase):
    """The container stdout is collected and forwarded: a working credential must not go there."""

    def test_the_startup_log_does_not_print_the_hash(self):
        source = pathlib.Path(omni_rtksync_cli.__file__).read_text(encoding="utf-8")
        block = source[source.index("ensure_recovery_hash()"):]
        block = block[: block.index("if args.interval")]
        # The log call may mention the file path, never the value.
        self.assertNotIn("recovery_hash,", block.split("logger.warning")[1])
        self.assertIn("get_recovery_file_path()", block)
