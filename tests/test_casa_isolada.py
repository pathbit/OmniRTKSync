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

PREFIXO = "omnirtksync-testes-"


def isola_a_casa():
    atual = os.environ.get("HOME", "")
    if PREFIXO in atual and os.environ.get("HOST_HOME") == atual:
        return atual  # já isolada (este módulo pode ser importado com dois nomes)
    casa = tempfile.mkdtemp(prefix=PREFIXO)
    atexit.register(shutil.rmtree, casa, ignore_errors=True)
    os.environ["HOME"] = casa
    os.environ["HOST_HOME"] = casa
    # Caminho de credencial que quem roda a suíte pode ter no próprio shell.
    os.environ.pop("ANTIGRAVITY_TOKEN_PATH", None)
    return casa


CASA_DOS_TESTES = isola_a_casa()

from omni_rtksync import config, gateway  # noqa: E402
from omni_rtksync.cli import OmniSyncEngine  # noqa: E402
from omni_rtksync.config import Settings  # noqa: E402
from omni_rtksync.gateway import GoogleProvider, HostDiscoveryEngine  # noqa: E402

# A candidata fixa da descoberta (/root/.gemini no container) não obedece a HOME
# nem a HOST_HOME, e para quem roda a suíte como root ela É a pasta pessoal.
GEMINI_DO_CONTAINER = os.path.join(CASA_DOS_TESTES, "gemini-do-container")
config.PASTA_GEMINI_DO_CONTAINER = GEMINI_DO_CONTAINER
gateway.PASTA_GEMINI_DO_CONTAINER = GEMINI_DO_CONTAINER

TOKEN_DO_CODEX = {"tokens": {"access_token": "fake-access-da-casa", "refresh_token": "fake-refresh-da-casa"}}


def grava_json(caminho, conteudo):
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as arquivo:
        json.dump(conteudo, arquivo)


class ASuiteNaoLeACasaDeVerdade(unittest.TestCase):
    def test_home_and_host_home_are_the_temporary_folder(self):
        self.assertIn(PREFIXO, CASA_DOS_TESTES)
        self.assertTrue(os.path.isdir(CASA_DOS_TESTES))
        self.assertEqual(os.environ["HOME"], CASA_DOS_TESTES)
        self.assertEqual(os.environ["HOST_HOME"], CASA_DOS_TESTES)
        self.assertEqual(os.path.expanduser("~"), CASA_DOS_TESTES)

    def test_discovery_built_without_a_host_looks_only_there(self):
        self.assertEqual(HostDiscoveryEngine().host_home, CASA_DOS_TESTES)
        self.assertEqual(Settings.from_env(env_file="").host_home, CASA_DOS_TESTES)
        motor = OmniSyncEngine(Settings(db_path=os.path.join(CASA_DOS_TESTES, "nao-existe.sqlite"), enable_web=False))
        self.assertEqual(motor.discovery.host_home, CASA_DOS_TESTES)

    def test_the_fixed_container_folder_is_redirected_too(self):
        fixa = os.path.join(GEMINI_DO_CONTAINER, "oauth_creds.json")
        grava_json(fixa, {"access_token": "fake-da-pasta-fixa", "refresh_token": "fake-da-pasta-fixa-r"})
        self.addCleanup(shutil.rmtree, GEMINI_DO_CONTAINER, True)
        with tempfile.TemporaryDirectory() as host:
            achado = HostDiscoveryEngine(host_home=host).discover_google()
            caminhos = Settings.from_env(env_file="").credential_paths
        self.assertEqual(achado["source_path"], fixa, "a descoberta leu a pasta fixa de verdade")
        fora = [c for c in caminhos if not c.startswith(CASA_DOS_TESTES + os.sep)]
        self.assertEqual(fora, [], "caminho de credencial fora da pasta dos testes")

    def test_the_package_runs_the_same_isolation(self):
        """`python -m unittest tests.test_x` não passa pelo discover: passa pelo pacote."""
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "__init__.py"), encoding="utf-8") as arquivo:
            self.assertIn("from . import test_casa_isolada", arquivo.read())


class HostHomeInformadoQueNaoExiste(unittest.TestCase):
    """Volume não montado ou caminho digitado errado: nada é descoberto."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # A pasta pessoal do processo, com credencial: é ela que não pode ser lida.
        self.casa_do_processo = os.path.join(self.tmp.name, "casa-do-processo")
        grava_json(os.path.join(self.casa_do_processo, ".codex", "auth.json"), TOKEN_DO_CODEX)
        self.ausente = os.path.join(self.tmp.name, "host-que-nao-foi-montado")
        # Como numa instalação de verdade: a variável aponta para o volume que
        # não foi montado, e a pasta pessoal do processo existe.
        ambiente = patch.dict(
            os.environ, {"HOME": self.casa_do_processo, "HOST_HOME": self.ausente, "STORAGE_ENCRYPTION_KEY": ""}
        )
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def test_the_process_home_is_not_used_instead(self):
        for descricao, motor in (
            ("argumento", lambda: HostDiscoveryEngine(host_home=self.ausente)),
            ("ambiente", lambda: HostDiscoveryEngine()),
        ):
            with self.subTest(origem=descricao):
                descoberta = motor()
                self.assertEqual(descoberta.host_home, self.ausente, "o caminho informado não é trocado")
                self.assertTrue(descoberta.sem_host)
                self.assertEqual(set(descoberta.discover_all().values()), {None})
                self.assertIsNone(descoberta.get_credential_for_provider("codex"))

    def test_the_control_an_existing_host_home_is_read(self):
        descoberta = HostDiscoveryEngine(host_home=self.casa_do_processo)
        self.assertFalse(descoberta.sem_host)
        self.assertEqual(descoberta.discover_codex_openai()["accessToken"], "fake-access-da-casa")

    def test_no_file_is_read_through_the_engine_not_even_the_fixed_container_paths(self):
        solto = os.path.join(self.tmp.name, "solto", "jetski-standalone-oauth-token")
        grava_json(solto, {"access_token": "fake-solto", "refresh_token": "fake-solto-r"})
        descoberta = HostDiscoveryEngine(host_home=self.ausente, extra_paths=[solto])
        self.assertIsNone(descoberta._read_json(solto))
        self.assertIsNone(descoberta.discover_google())
        # Com o host presente o mesmo arquivo é lido: a guarda é só para a ausência.
        self.assertIsNotNone(HostDiscoveryEngine(host_home=self.casa_do_processo, extra_paths=[solto]).discover_google())

    def test_settings_leave_the_fixed_container_path_out(self):
        fixo = os.path.join(config.PASTA_GEMINI_DO_CONTAINER, "jetski-standalone-oauth-token")
        with patch.dict(os.environ, {"HOST_HOME": self.ausente, "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            ajustes = Settings.from_env(env_file="")
            self.assertEqual(ajustes.host_home, self.ausente)
            self.assertNotIn(fixo, ajustes.credential_paths)
        with patch.dict(os.environ, {"HOST_HOME": self.casa_do_processo, "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            self.assertIn(fixo, Settings.from_env(env_file="").credential_paths)

    def test_a_credential_file_named_explicitly_is_still_read(self):
        """ANTIGRAVITY_TOKEN_PATH é um arquivo indicado pelo operador, não descoberta."""
        indicado = os.path.join(self.tmp.name, "indicado.json")
        grava_json(indicado, {"access_token": "fake-indicado", "refresh_token": "fake-indicado-r"})
        with patch.dict(os.environ, {"HOST_HOME": self.ausente, "ANTIGRAVITY_TOKEN_PATH": indicado,
                                     "DB_PATH": os.path.join(self.tmp.name, "s.sqlite")}):
            ajustes = Settings.from_env(env_file="")
        provedor = GoogleProvider(
            credential_paths=ajustes.credential_paths,
            discovery=HostDiscoveryEngine(host_home=ajustes.host_home, extra_paths=ajustes.credential_paths),
        )
        self.assertEqual(provedor.read_local_credential()["access_token"], "fake-indicado")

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
        with patch("omni_rtksync.cli.log_msg") as registro:
            motor = OmniSyncEngine(Settings(db_path=db, host_home=self.ausente, enable_web=False,
                                            validate_credentials=False))
            resumo = motor.sync_all()
        self.assertEqual(resumo["refreshed"], 0, "a credencial da pasta pessoal do processo foi gravada no gateway")
        conn = sqlite3.connect(db)
        self.assertEqual(
            conn.execute("SELECT access_token, updated_at FROM provider_connections").fetchone(),
            ("fake-access-do-gateway", "2026-01-01T00:00:00.000Z"),
        )
        conn.close()
        avisos = [c.args[1] for c in registro.call_args_list if c.args[0] == "AVISO"]
        self.assertEqual(len(avisos), 1, avisos)
        self.assertIn(self.ausente, avisos[0])
        self.assertIn("nenhuma credencial do host será descoberta", avisos[0])


if __name__ == "__main__":
    unittest.main()
