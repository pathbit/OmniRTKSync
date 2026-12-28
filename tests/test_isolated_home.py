"""Nenhum teste lê a pasta pessoal de quem roda a suíte.

A descoberta de credenciais procura em HOST_HOME e, sem ela, na pasta pessoal
do processo. Um teste que montava o motor sem dizer onde fica o host lia,
portanto, os arquivos de credencial de verdade de quem rodava a suíte
(`~/.codex/auth.json`, `~/.claude.json` ...) e os comparava com o banco de teste.

Este módulo aponta HOME e HOST_HOME para uma pasta temporária vazia ao ser
importado. Isso acontece antes de qualquer teste rodar: `unittest discover`
importa todos os módulos de teste antes de executar o primeiro, e
`tests/__init__.py` importa este quando a suíte roda como pacote. Teste que
precisa de um host com arquivos monta o seu e passa `host_home`.

Os testes daqui cobrem também a outra metade do mesmo defeito: um HOST_HOME
informado que não existe caía, em silêncio, na pasta pessoal do processo.
"""

import atexit
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

PREFIX = "omnirtksync-testes-"


def isolate_home():
    current = os.environ.get("HOME", "")
    if PREFIX in current and os.environ.get("HOST_HOME") == current:
        return current  # já isolada (este módulo pode ser importado com dois nomes)
    temp_home = tempfile.mkdtemp(prefix=PREFIX)
    atexit.register(shutil.rmtree, temp_home, ignore_errors=True)
    os.environ["HOME"] = temp_home
    os.environ["HOST_HOME"] = temp_home
    # Caminho de credencial que quem roda a suíte pode ter no próprio shell.
    os.environ.pop("ANTIGRAVITY_TOKEN_PATH", None)
    return temp_home


TEST_HOME = isolate_home()

from omni_rtksync import config, gateway  # noqa: E402
from omni_rtksync.cli import OmniSyncEngine  # noqa: E402
from omni_rtksync.config import Settings  # noqa: E402
from omni_rtksync.gateway import GoogleProvider, HostDiscoveryEngine  # noqa: E402

# A candidata fixa da descoberta (/root/.gemini no container) não obedece a HOME
# nem a HOST_HOME, e para quem roda a suíte como root ela É a pasta pessoal.
CONTAINER_GEMINI = os.path.join(TEST_HOME, "gemini-do-container")
config.CONTAINER_GEMINI_DIR = CONTAINER_GEMINI
gateway.CONTAINER_GEMINI_DIR = CONTAINER_GEMINI

CODEX_TOKEN = {"tokens": {"access_token": "fake-access-da-casa", "refresh_token": "fake-refresh-da-casa"}}


def write_json(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file_path:
        json.dump(content, file_path)


class SuiteNeverReadsTheRealHome(unittest.TestCase):
    def test_home_and_host_home_are_the_temporary_folder(self):
        self.assertIn(PREFIX, TEST_HOME)
        self.assertTrue(os.path.isdir(TEST_HOME))
        self.assertEqual(os.environ["HOME"], TEST_HOME)
        self.assertEqual(os.environ["HOST_HOME"], TEST_HOME)
        self.assertEqual(os.path.expanduser("~"), TEST_HOME)

    def test_discovery_built_without_a_host_looks_only_there(self):
        self.assertEqual(HostDiscoveryEngine().host_home, TEST_HOME)
        self.assertEqual(Settings.from_env(env_file="").host_home, TEST_HOME)
        engine = OmniSyncEngine(Settings(db_path=os.path.join(TEST_HOME, "nao-existe.sqlite"), enable_web=False))
        self.assertEqual(engine.discovery.host_home, TEST_HOME)

    def test_the_fixed_container_folder_is_redirected_too(self):
        fixed_path = os.path.join(CONTAINER_GEMINI, "oauth_creds.json")
        write_json(fixed_path, {"access_token": "fake-da-pasta-fixa", "refresh_token": "fake-da-pasta-fixa-r"})
        self.addCleanup(shutil.rmtree, CONTAINER_GEMINI, True)
        with tempfile.TemporaryDirectory() as host:
            found = HostDiscoveryEngine(host_home=host).discover_google()
            paths = Settings.from_env(env_file="").credential_paths
        self.assertEqual(found["source_path"], fixed_path, "a descoberta leu a pasta fixa de verdade")
        outside = [c for c in paths if not c.startswith(TEST_HOME + os.sep)]
        self.assertEqual(outside, [], "caminho de credencial fora da pasta dos testes")

    def test_the_package_runs_the_same_isolation(self):
        """`python -m unittest tests.test_x` não passa pelo discover: passa pelo pacote."""
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "__init__.py"), encoding="utf-8") as file_path:
            self.assertIn("from . import test_isolated_home", file_path.read())


class MissingHostHome(unittest.TestCase):
    """Volume não montado ou caminho digitado errado: nada é descoberto."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # A pasta pessoal do processo, com credencial: é ela que não pode ser lida.
        self.process_home = os.path.join(self.tmp.name, "casa-do-processo")
        write_json(os.path.join(self.process_home, ".codex", "auth.json"), CODEX_TOKEN)
        self.missing_path = os.path.join(self.tmp.name, "host-que-nao-foi-montado")
        # Como numa instalação de verdade: a variável aponta para o volume que
        # não foi montado, e a pasta pessoal do processo existe.
        env = patch.dict(
            os.environ, {"HOME": self.process_home, "HOST_HOME": self.missing_path, "STORAGE_ENCRYPTION_KEY": ""}
        )
        env.start()
        self.addCleanup(env.stop)

    def test_the_process_home_is_not_used_instead(self):
        for description, engine in (
            ("argumento", lambda: HostDiscoveryEngine(host_home=self.missing_path)),
            ("ambiente", lambda: HostDiscoveryEngine()),
        ):
            with self.subTest(origin=description):
                discovery = engine()
                self.assertEqual(discovery.host_home, self.missing_path, "o caminho informado não é trocado")
                self.assertTrue(discovery.no_host)
                self.assertEqual(set(discovery.discover_all().values()), {None})
                self.assertIsNone(discovery.get_credential_for_provider("codex"))

    def test_the_control_an_existing_host_home_is_read(self):
        discovery = HostDiscoveryEngine(host_home=self.process_home)
        self.assertFalse(discovery.no_host)
        self.assertEqual(discovery.discover_codex_openai()["accessToken"], "fake-access-da-casa")

    def test_no_file_is_read_through_the_engine_not_even_the_fixed_container_paths(self):
        loose_path = os.path.join(self.tmp.name, "solto", "jetski-standalone-oauth-token")
        write_json(loose_path, {"access_token": "fake-solto", "refresh_token": "fake-solto-r"})
        discovery = HostDiscoveryEngine(host_home=self.missing_path, extra_paths=[loose_path])
        self.assertIsNone(discovery._read_json(loose_path))
        self.assertIsNone(discovery.discover_google())
        # Com o host presente o mesmo arquivo é lido: a guarda é só para a ausência.
        self.assertIsNotNone(HostDiscoveryEngine(host_home=self.process_home, extra_paths=[loose_path]).discover_google())

    def test_settings_leave_the_fixed_container_path_out(self):
        fixed_token_path = os.path.join(config.CONTAINER_GEMINI_DIR, "jetski-standalone-oauth-token")
        with patch.dict(os.environ, {"HOST_HOME": self.missing_path, "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            saml_settings = Settings.from_env(env_file="")
            self.assertEqual(saml_settings.host_home, self.missing_path)
            self.assertNotIn(fixed_token_path, saml_settings.credential_paths)
        with patch.dict(os.environ, {"HOST_HOME": self.process_home, "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            self.assertIn(fixed_token_path, Settings.from_env(env_file="").credential_paths)

    def test_a_credential_file_named_explicitly_is_still_read(self):
        """ANTIGRAVITY_TOKEN_PATH é um arquivo indicado pelo operador, não descoberta."""
        pointed_path = os.path.join(self.tmp.name, "indicado.json")
        write_json(pointed_path, {"access_token": "fake-indicado", "refresh_token": "fake-indicado-r"})
        with patch.dict(os.environ, {"HOST_HOME": self.missing_path, "ANTIGRAVITY_TOKEN_PATH": pointed_path,
                                     "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            saml_settings = Settings.from_env(env_file="")
        provider = GoogleProvider(
            credential_paths=saml_settings.credential_paths,
            discovery=HostDiscoveryEngine(host_home=saml_settings.host_home, extra_paths=saml_settings.credential_paths),
        )
        self.assertEqual(provider.read_local_credential()["access_token"], "fake-indicado")

    def test_the_cycle_writes_nothing_from_the_process_home_and_says_why(self):
        db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT, "
            "access_token TEXT, refresh_token TEXT, expires_at TEXT, test_status TEXT, updated_at TEXT)"
        )
        conn.execute(
            "INSERT INTO provider_connections VALUES ('c1', 'codex', 'fake-codex', 'fake-access-do-gateway', "
            "'fake-refresh-do-gateway', '2099-01-01T00:00:00.000Z', 'active', '2026-01-01T00:00:00.000Z')"
        )
        conn.commit()
        conn.close()
        with patch("omni_rtksync.cli.log_msg") as record:
            engine = OmniSyncEngine(Settings(db_path=db, host_home=self.missing_path, enable_web=False,
                                            validate_credentials=False))
            digest = engine.sync_all()
        self.assertEqual(digest["refreshed"], 0, "a credencial da pasta pessoal do processo foi gravada no gateway")
        conn = sqlite3.connect(db)
        self.assertEqual(
            conn.execute("SELECT access_token, updated_at FROM provider_connections").fetchone(),
            ("fake-access-do-gateway", "2026-01-01T00:00:00.000Z"),
        )
        conn.close()
        warnings_seen = [c.args[1] for c in record.call_args_list if c.args[0] == "WARNING"]
        self.assertEqual(len(warnings_seen), 1, warnings_seen)
        self.assertIn(self.missing_path, warnings_seen[0])
        self.assertIn("nenhuma credencial do host será descoberta", warnings_seen[0])


if __name__ == "__main__":
    unittest.main()
