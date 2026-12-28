"""Dois números que o repositório escreve em dois lugares têm de coincidir.

- `__version__` dizia 1.0.3 com o `pyproject.toml` em 1.0.4: a imagem e o pacote
  anunciavam versões diferentes do mesmo código.
- O `.env.example` mandava o log para `/app/data/logs`, dentro do volume de
  dados do gateway, enquanto o compose de exemplo monta um volume próprio em
  `/app/logs`: quem copiava o exemplo deixava o volume de log vazio.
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
        self.assertIsNotNone(declared_version, "pyproject.toml sem version")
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
        self.assertIsNotNone(example, ".env.example sem LOG_DIR")
        compose = read("docker-compose.example.yml")
        mounted = re.search(r"(?m)^\s*-\s*omnirtksync_logs:(\S+)", compose)
        self.assertIsNotNone(mounted, "o compose de exemplo não monta o volume de log")
        target = mounted.group(1).split(":")[0].rstrip("/")
        folder = example.group(1).rstrip("/")
        self.assertTrue(folder == target or folder.startswith(target + "/"),
                        f"LOG_DIR={folder} fica fora do volume montado em {target}")
        # E é o mesmo valor que o compose usa quando a variável não vem.
        self.assertIn("LOG_DIR=${LOG_DIR:-%s}" % folder, compose)


if __name__ == "__main__":
    unittest.main()
