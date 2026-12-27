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

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def le(nome):
    with open(os.path.join(RAIZ, nome), encoding="utf-8") as arquivo:
        return arquivo.read()


class VersaoDoPacote(unittest.TestCase):
    def test_the_version_constant_is_the_one_in_pyproject(self):
        declarada = re.search(r'(?m)^version\s*=\s*"([^"]+)"', le("pyproject.toml"))
        self.assertIsNotNone(declarada, "pyproject.toml sem version")
        self.assertEqual(omni_rtksync.__version__, declarada.group(1))

    def test_it_is_the_version_of_the_installed_package(self):
        self.addCleanup(importlib.reload, omni_rtksync)
        with patch("importlib.metadata.version", return_value="9.9.9") as perguntou:
            self.assertEqual(importlib.reload(omni_rtksync).__version__, "9.9.9")
        perguntou.assert_called_once_with("OmniRTKSync")

    def test_a_source_tree_that_was_never_installed_reads_pyproject(self):
        self.addCleanup(importlib.reload, omni_rtksync)
        with patch("importlib.metadata.version", side_effect=importlib.metadata.PackageNotFoundError("OmniRTKSync")):
            self.assertEqual(importlib.reload(omni_rtksync).__version__, re.search(r'(?m)^version\s*=\s*"([^"]+)"', le("pyproject.toml")).group(1))


class LogNoVolumeDeLog(unittest.TestCase):
    def test_the_example_log_dir_is_inside_the_volume_the_example_compose_mounts(self):
        exemplo = re.search(r"(?m)^LOG_DIR=(\S+)", le(".env.example"))
        self.assertIsNotNone(exemplo, ".env.example sem LOG_DIR")
        compose = le("docker-compose.example.yml")
        montado = re.search(r"(?m)^\s*-\s*omnirtksync_logs:(\S+)", compose)
        self.assertIsNotNone(montado, "o compose de exemplo não monta o volume de log")
        destino = montado.group(1).split(":")[0].rstrip("/")
        pasta = exemplo.group(1).rstrip("/")
        self.assertTrue(pasta == destino or pasta.startswith(destino + "/"),
                        f"LOG_DIR={pasta} fica fora do volume montado em {destino}")
        # E é o mesmo valor que o compose usa quando a variável não vem.
        self.assertIn("LOG_DIR=${LOG_DIR:-%s}" % pasta, compose)


if __name__ == "__main__":
    unittest.main()
