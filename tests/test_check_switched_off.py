"""With the live check off, the verdict it left on a key goes away instead of staying on screen."""

import unittest

from omni_rtksync.gateway import ApiKeyProvider


class CheckSwitchedOff(unittest.TestCase):
    def test_the_old_verdict_is_removed(self):
        conn = {"provider": "groq", "apiKey": "k", "credentialState": "invalid"}

        _, data, _ = ApiKeyProvider(validate_credentials=False).check_and_refresh(conn)

        self.assertIsNotNone(data, "nothing was written")
        self.assertEqual(data.get("credentialState"), "")


if __name__ == "__main__":
    unittest.main()
