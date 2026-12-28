"""Two numbers that the repository writes in two places have to match.

- `__version__` said 1.0.3 with `pyproject.toml` at 1.0.4: the image and the
  package announced different versions of the same code.
- `.env.example` sent the log to `/app/data/logs`, inside the gateway data
  volume, while the example compose mounts a volume of its own at `/app/logs`:
  whoever copied the example left the log volume empty.
"""

import importlib
import importlib.metadata
import os
import re
import unittest
from unittest.mock import patch

import omni_rtksync

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as file_path:
        return file_path.read()


class PackageVersion(unittest.TestCase):
    def test_the_version_constant_is_the_one_in_pyproject(self):
        declared_version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', read("pyproject.toml"))
        self.assertIsNotNone(declared_version, "pyproject.toml without version")
        self.assertEqual(omni_rtksync.__version__, declared_version.group(1))

    def test_it_is_the_version_of_the_installed_package(self):
        self.addCleanup(importlib.reload, omni_rtksync)
        with patch("importlib.metadata.version", return_value="9.9.9") as asked:
            self.assertEqual(importlib.reload(omni_rtksync).__version__, "9.9.9")
        asked.assert_called_once_with("OmniRTKSync")

    def test_a_source_tree_that_was_never_installed_reads_pyproject(self):
        self.addCleanup(importlib.reload, omni_rtksync)
        with patch("importlib.metadata.version", side_effect=importlib.metadata.PackageNotFoundError("OmniRTKSync")):
            self.assertEqual(importlib.reload(omni_rtksync).__version__, re.search(r'(?m)^version\s*=\s*"([^"]+)"', read("pyproject.toml")).group(1))


class LogInTheLogVolume(unittest.TestCase):
    def test_the_example_log_dir_is_inside_the_volume_the_example_compose_mounts(self):
        example = re.search(r"(?m)^LOG_DIR=(\S+)", read(".env.example"))
        self.assertIsNotNone(example, ".env.example without LOG_DIR")
        compose = read("docker-compose.example.yml")
        mounted = re.search(r"(?m)^\s*-\s*omnirtksync_logs:(\S+)", compose)
        self.assertIsNotNone(mounted, "the example compose does not mount the log volume")
        target = mounted.group(1).split(":")[0].rstrip("/")
        folder = example.group(1).rstrip("/")
        self.assertTrue(folder == target or folder.startswith(target + "/"),
                        f"LOG_DIR={folder} is outside the volume mounted at {target}")
        # And it is the same value compose uses when the variable is not given.
        self.assertIn("LOG_DIR=${LOG_DIR:-%s}" % folder, compose)


if __name__ == "__main__":
    unittest.main()
