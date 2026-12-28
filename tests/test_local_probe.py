"""The local probe waits for a slow host before calling it unreachable."""

import unittest
import urllib.error
from unittest.mock import patch

from omni_rtksync.gateway import LocalProvider


class LocalServer(unittest.TestCase):
    def test_the_probe_waits_for_a_slow_host(self):
        waited = []

        def opened(request, *args, timeout=None, **kwargs):
            waited.append(timeout)
            raise urllib.error.URLError("slow host")

        with patch("urllib.request.urlopen", opened):
            LocalProvider().discover_models("http://127.0.0.1:1/v1", "")

        self.assertGreaterEqual(min(waited), 10)


if __name__ == "__main__":
    unittest.main()
