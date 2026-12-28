"""enc:v1 — encryption interop with OmniRoute storage.

The INTEROP vector was generated with Node.js scryptSync + AES-256-GCM (the same
parameters as the OmniRoute bundle) against the test key — proof that Python
reads exactly what the gateway writes.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
import unittest.mock
from contextlib import closing

from omni_rtksync import gateway
from omni_rtksync.gateway import _aes, decrypt, decrypt_if_needed, encrypt, is_encrypted

KEY = "teste-chave-de-campo-32bytes"
INTEROP_NODE = "enc:v1:b321265c13c4321569e5def33f2e5e46:0101a8fc1b2ae325092ffed20fdfcd0920abb6e9:573d1423166eee97e8eab80aa4851b5a"
SECRET = "sk-teste-segredo-123"

# pycryptodome is a declared dependency of the package; it is only missing in an
# environment that runs the source without installing anything. Then the module
# degrades (returns the encrypted value untouched) and these tests declare
# themselves skipped instead of failing.
WITH_AES = _aes() is not None


@unittest.skipUnless(WITH_AES, "pycryptodome not installed")
class EncV1InteropTest(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["STORAGE_ENCRYPTION_KEY"] = KEY

    def tearDown(self) -> None:
        os.environ.pop("STORAGE_ENCRYPTION_KEY", None)

    def test_decrypts_a_value_produced_by_node(self) -> None:
        self.assertEqual(decrypt(INTEROP_NODE), SECRET)

    def test_round_trip_encrypt_and_decrypt(self) -> None:
        ciphertext = encrypt(SECRET)
        self.assertTrue(is_encrypted(ciphertext))
        self.assertEqual(decrypt(ciphertext), SECRET)

    def test_ciphertexts_are_unique_thanks_to_random_iv(self) -> None:
        self.assertNotEqual(encrypt("same"), encrypt("same"))

    def test_without_key_passthrough_and_none(self) -> None:
        os.environ.pop("STORAGE_ENCRYPTION_KEY", None)
        self.assertIsNone(decrypt(INTEROP_NODE))
        self.assertEqual(encrypt("plain"), "plain")

    def test_plaintext_passes_through_untouched(self) -> None:
        self.assertEqual(decrypt("plaintext"), "plaintext")
        self.assertEqual(decrypt_if_needed("plaintext"), "plaintext")

    def test_malformed_input_does_not_raise(self) -> None:
        self.assertIsNone(decrypt("enc:v1:aa:bb"))
        self.assertEqual(decrypt_if_needed("enc:v1:aa:bb"), "enc:v1:aa:bb")

    def test_tampered_tag_is_refused(self) -> None:
        tampered = INTEROP_NODE[:-1] + ("0" if INTEROP_NODE[-1] != "0" else "1")
        self.assertIsNone(decrypt(tampered))


class WithoutCryptoLibraryTest(unittest.TestCase):
    """Without pycryptodome the module falls back to the previous behavior."""

    def setUp(self) -> None:
        os.environ["STORAGE_ENCRYPTION_KEY"] = KEY

    def tearDown(self) -> None:
        os.environ.pop("STORAGE_ENCRYPTION_KEY", None)

    def test_decrypt_returns_none_and_helper_returns_original(self) -> None:
        with unittest.mock.patch("omni_rtksync.gateway._aes", return_value=None):
            self.assertIsNone(decrypt(INTEROP_NODE))
            self.assertEqual(decrypt_if_needed(INTEROP_NODE), INTEROP_NODE)

    def test_encrypt_passes_through(self) -> None:
        with unittest.mock.patch("omni_rtksync.gateway._aes", return_value=None):
            self.assertEqual(encrypt("plain"), "plain")


@unittest.skipUnless(WITH_AES, "pycryptodome not installed")
class GatewayDatabaseIntegrationTest(unittest.TestCase):
    """Reading decrypts and writing re-encrypts, against a real SQLite."""

    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "storage.sqlite")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute(
                "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT, name TEXT, "
                "access_token TEXT, refresh_token TEXT, api_key TEXT, expires_at TEXT, "
                "test_status TEXT, created_at TEXT, updated_at TEXT)"
            )
            conn.execute(
                "INSERT INTO provider_connections VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("c1", "antigravity", "Account", INTEROP_NODE, None, None,
                 "2030-01-01T00:00:00Z", "active", "2026-01-01", "2026-01-01"),
            )
        os.environ["STORAGE_ENCRYPTION_KEY"] = KEY

    def tearDown(self) -> None:
        os.environ.pop("STORAGE_ENCRYPTION_KEY", None)
        self.dir.cleanup()

    def test_reading_returns_the_decrypted_value(self) -> None:
        (connection,) = gateway.get_all_connections(self.db)
        self.assertEqual(connection["accessToken"], SECRET)

    def test_without_key_reading_returns_ciphertext_untouched(self) -> None:
        os.environ.pop("STORAGE_ENCRYPTION_KEY", None)
        (connection,) = gateway.get_all_connections(self.db)
        self.assertEqual(connection["accessToken"], INTEROP_NODE)

    def test_write_re_encrypts_and_read_completes_the_round_trip(self) -> None:
        gateway.update_connection(self.db, "c1", "new-access", "new-refresh", 1893456000000)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            raw_access, raw_refresh = conn.execute(
                "SELECT access_token, refresh_token FROM provider_connections WHERE id='c1'"
            ).fetchone()
        self.assertTrue(is_encrypted(raw_access) and is_encrypted(raw_refresh))
        self.assertNotIn("new-access", raw_access)
        (connection,) = gateway.get_all_connections(self.db)
        self.assertEqual(connection["accessToken"], "new-access")
        self.assertEqual(connection["refreshToken"], "new-refresh")

    def test_write_keeps_ciphertext_when_key_does_not_match(self) -> None:
        for key in ("", "other-key"):
            with self.subTest(configured_key=bool(key)):
                os.environ["STORAGE_ENCRYPTION_KEY"] = key
                self.assertFalse(
                    gateway.update_connection(self.db, "c1", "new", "refresh", 1893456000000)
                )
                with closing(sqlite3.connect(self.db)) as conn, conn:
                    saved = conn.execute(
                        "SELECT access_token, refresh_token FROM provider_connections WHERE id='c1'"
                    ).fetchone()
                self.assertEqual(saved, (INTEROP_NODE, None))


if __name__ == "__main__":
    unittest.main()
