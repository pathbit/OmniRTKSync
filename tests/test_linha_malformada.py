"""Uma linha malformada não derruba o ciclo nem o --status.

Medido: `--status` terminava em `TypeError: unsupported format string passed to
NoneType.__format__` ao encontrar uma linha sem `test_status`, e qualquer
exceção ao tratar uma conexão encerrava o ciclo inteiro -- as conexões que
vinham depois dela ficavam sem renovação e sem sondagem.

Cada caso aqui põe a linha ruim ANTES de uma linha boa e confere que a boa foi
tratada. Só segredos falsos.
"""

import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from omni_rtksync import cli, normalizer
from omni_rtksync.cli import OmniSyncEngine, main, print_status
from omni_rtksync.config import Settings
from omni_rtksync.gateway import (
    get_all_combos,
    get_all_connections,
    update_connection,
    update_connection_health,
)

# Sem NOT NULL de propósito: é a linha que o schema não deveria deixar existir.
COLUNAS = (
    "id TEXT PRIMARY KEY, provider TEXT, name TEXT, is_active INTEGER DEFAULT 1, access_token TEXT, "
    "refresh_token TEXT, expires_at TEXT, test_status TEXT, last_error TEXT, rate_limited_until TEXT, "
    "last_tested TEXT, api_key TEXT, provider_specific_data TEXT, updated_at TEXT"
)
ANTES = "2026-01-01T00:00:00.000Z"


class Resposta200:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Banco(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = os.path.join(self.tmp.name, "host")
        os.makedirs(self.host)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({COLUNAS})")
        conn.commit()
        conn.close()
        ambiente = patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": "", "HOST_HOME": self.host})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def insere(self, cid, **colunas):
        campos = {"id": cid, "provider": "groq", "name": f"fake-{cid}", "updated_at": ANTES}
        campos.update(colunas)
        conn = sqlite3.connect(self.db)
        conn.execute(
            f"INSERT INTO provider_connections ({', '.join(campos)}) VALUES ({', '.join('?' * len(campos))})",
            list(campos.values()),
        )
        conn.commit()
        conn.close()

    def insere_a_boa(self):
        """A última da tabela: só é sondada se o ciclo sobreviver às anteriores."""
        self.insere("boa", api_key="sk-fake-boa", test_status="invalid", last_error="HTTP 401")

    def linha(self, cid):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM provider_connections WHERE id = ?", (cid,)).fetchone())
        finally:
            conn.close()

    def motor(self):
        motor = OmniSyncEngine(Settings(db_path=self.db, host_home=self.host, enable_web=False,
                                        validate_credentials=True))
        motor.api_provider.opener = lambda requisicao, timeout=None: Resposta200()
        return motor

    def roda(self, motor=None):
        with patch("omni_rtksync.cli.log_msg") as registro:
            resumo = (motor or self.motor()).sync_all()
        return resumo, [c.args for c in registro.call_args_list]

    def assert_a_boa_foi_tratada(self):
        self.assertEqual(self.linha("boa")["test_status"], "active", "o ciclo parou antes da conexão boa")


class OCicloSegueAdiante(Banco):
    def test_a_row_without_a_provider_is_reported_once_and_skipped(self):
        self.insere("torta", provider=None, name=None, api_key="sk-fake-torta")
        self.insere_a_boa()
        resumo, linhas = self.roda()
        self.assert_a_boa_foi_tratada()
        falhas = [texto for prefixo, texto in linhas if prefixo == "FALHA"]
        self.assertEqual(len(falhas), 1, falhas)
        self.assertIn("Linha fora do formato esperado (provider vazio ou que não é texto)", falhas[0])
        self.assertIn("nada foi gravado", falhas[0])
        self.assertEqual(self.linha("torta")["updated_at"], ANTES)
        self.assertFalse(resumo["success"])
        self.assertEqual(resumo["total"], 2)

    def test_a_credential_that_is_not_text_is_neither_used_nor_overwritten(self):
        self.insere("blob", provider="codex", access_token=b"\x00\xff-fake", refresh_token="fake-refresh",
                    expires_at="2020-01-01T00:00:00.000Z")
        self.insere_a_boa()
        motor = self.motor()
        with patch.object(motor.oauth_provider, "check_and_refresh") as renovacao:
            resumo, linhas = self.roda(motor)
        renovacao.assert_not_called()
        self.assert_a_boa_foi_tratada()
        falhas = [texto for prefixo, texto in linhas if prefixo == "FALHA"]
        self.assertEqual(len(falhas), 1, falhas)
        self.assertIn("access_token é bytes, não texto", falhas[0])
        depois = self.linha("blob")
        self.assertEqual(depois["access_token"], b"\x00\xff-fake")
        self.assertEqual(depois["updated_at"], ANTES)
        self.assertFalse(resumo["success"])

    def test_the_reader_never_hands_out_a_credential_that_is_not_text(self):
        self.insere("blob", provider="codex", access_token=b"\x00\xff-fake", refresh_token="fake-refresh")
        self.insere_a_boa()
        lidas = {c["id"]: c for c in get_all_connections(self.db)}
        self.assertIsNone(lidas["blob"]["accessToken"])
        self.assertEqual(lidas["blob"]["refreshToken"], "fake-refresh")
        self.assertIn("access_token é bytes", lidas["blob"]["defeito"])
        self.assertIsNone(lidas["boa"]["defeito"])

    def test_an_expiry_that_breaks_the_parser_costs_only_its_own_connection(self):
        # Sem a guarda por conexão o ciclo acabava na primeira conversão que
        # levantasse. O valor "inf" fazia isso; hoje o conversor o devolve como
        # "não é um instante", e aqui ele é posto para levantar de propósito.
        self.insere("inf", provider="codex", access_token="fake-a", refresh_token="fake-r", expires_at="inf")
        self.insere_a_boa()
        converte = normalizer.parse_expiry_to_ms

        def levanta_no_inf(valor):
            if valor == "inf":
                raise OverflowError("cannot convert float infinity to integer")
            return converte(valor)

        # O ciclo guarda o nome importado; os provedores importam na hora.
        with patch.object(cli, "parse_expiry_to_ms", side_effect=levanta_no_inf), patch.object(
            normalizer, "parse_expiry_to_ms", side_effect=levanta_no_inf
        ):
            resumo, linhas = self.roda()
        self.assert_a_boa_foi_tratada()
        falhas = [texto for prefixo, texto in linhas if prefixo == "FALHA"]
        self.assertEqual(len(falhas), 1, falhas)
        self.assertIn(
            "[codex · fake-inf] Conexão ignorada neste ciclo: erro inesperado ao tratá-la (OverflowError)",
            falhas[0],
        )
        self.assertFalse(resumo["success"])
        self.assertEqual(len(resumo["errors"]), 1)

    def test_the_log_line_names_the_error_type_and_never_its_text(self):
        self.insere("k1", api_key="sk-fake-k1")
        self.insere_a_boa()
        motor = self.motor()
        sondagem = motor.api_provider.check_and_refresh

        def quebra_na_primeira(conexao):
            if conexao["id"] == "k1":
                raise TypeError("valor inesperado: sk-fake-k1")
            return sondagem(conexao)

        with patch.object(motor.api_provider, "check_and_refresh", side_effect=quebra_na_primeira):
            resumo, linhas = self.roda(motor)
        self.assert_a_boa_foi_tratada()
        falhas = [texto for prefixo, texto in linhas if prefixo == "FALHA"]
        self.assertEqual(len(falhas), 1, falhas)
        self.assertIn("(TypeError)", falhas[0])
        self.assertFalse([texto for _, texto in linhas if "sk-fake-k1" in texto])
        self.assertNotIn("sk-fake-k1", str(resumo))

    def test_a_database_error_is_not_swallowed_as_a_bad_row(self):
        """Banco travado vale para todas as linhas: quem chamou o ciclo é que relata."""
        self.insere_a_boa()
        with patch.object(cli, "update_connection_health", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaises(sqlite3.OperationalError):
                self.motor().sync_all()

    def test_once_exits_1_with_the_usual_message(self):
        self.insere("torta", provider=None, api_key="sk-fake-torta")
        erro = io.StringIO()
        with patch("sys.argv", ["omnirtksync", "--db-path", self.db, "--once"]), patch.dict(
            os.environ, {"CREDENTIAL_CHECK_ENABLED": "0", "DB_PATH": self.db, "LOG_TO_STDOUT": "0"}
        ), contextlib.redirect_stderr(erro), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as saida:
                main()
        self.assertEqual(saida.exception.code, 1)
        self.assertIn("One or more connections could not be synchronized", erro.getvalue())
        self.assertNotIn("Traceback", erro.getvalue())


class JsonIlegivelNaoESubstituido(Banco):
    ILEGIVEL = "{isto não é JSON"

    def test_a_probe_result_is_written_and_the_unreadable_column_is_left_alone(self):
        self.insere("k1", api_key="sk-fake-k1", test_status="invalid", provider_specific_data=self.ILEGIVEL)
        self.insere_a_boa()
        self.roda()
        self.assert_a_boa_foi_tratada()
        depois = self.linha("k1")
        self.assertEqual(depois["test_status"], "active")
        self.assertEqual(depois["provider_specific_data"], self.ILEGIVEL)

    def test_neither_writer_replaces_what_it_could_not_read(self):
        for conteudo in (self.ILEGIVEL, "[1, 2]", "enc:v2:formato-que-esta-versao-nao-conhece"):
            with self.subTest(provider_specific_data=conteudo):
                cid = f"c{len(conteudo)}"
                self.insere(cid, provider="codex", access_token="fake-a", refresh_token="fake-r",
                            test_status="error", provider_specific_data=conteudo)
                self.assertTrue(update_connection(self.db, cid, "fake-novo", "fake-novo-r", 1893456000000))
                self.assertTrue(update_connection_health(self.db, cid, test_status="invalid",
                                                         credential_state="invalid"))
                depois = self.linha(cid)
                self.assertEqual(depois["access_token"], "fake-novo")
                self.assertEqual(depois["test_status"], "invalid")
                self.assertEqual(depois["provider_specific_data"], conteudo)

    def test_the_control_an_empty_or_valid_column_is_still_written(self):
        for cid, conteudo in (("vazia", None), ("objeto", '{"baseUrl": "http://fake.invalid"}')):
            with self.subTest(provider_specific_data=conteudo):
                self.insere(cid, provider="codex", access_token="fake-a", refresh_token="fake-r",
                            provider_specific_data=conteudo)
                self.assertTrue(update_connection(self.db, cid, "fake-novo", "fake-novo-r", 1893456000000))
                self.assertIn("lastRefreshAt", self.linha(cid)["provider_specific_data"])


class OStatusNaoCai(Banco):
    def status(self):
        saida = io.StringIO()
        with contextlib.redirect_stdout(saida):
            print_status(Settings(db_path=self.db, host_home=self.host))
        return saida.getvalue()

    def test_a_row_without_test_status_is_printed(self):
        # A linha medida: test_status NULL, que é como o gateway grava a conta
        # que ninguém testou ainda.
        self.insere("nova", provider="openai", api_key="sk-fake-nova", test_status=None)
        saida = self.status()
        self.assertRegex(saida, r"openai\s+fake-nova\s+API Key\s+\[-\] not_checked")

    def test_null_and_non_text_fields_are_printed_and_the_defect_is_named(self):
        self.insere("torta", provider=None, name=None, api_key="sk-fake-torta", test_status=None)
        self.insere("blob", provider="codex", name=12345, access_token=b"\x00\xff-fake")
        self.insere_a_boa()
        saida = self.status()
        self.assertIn("Conexões Registradas (3)", saida)
        self.assertIn("12345", saida)
        self.assertIn("fake-boa", saida)
        self.assertIn("[!] linha fora do formato esperado: provider vazio ou que não é texto", saida)
        self.assertIn("[!] linha fora do formato esperado: access_token é bytes, não texto", saida)
        self.assertNotIn("fake-boa\n      [!]", saida)

    def test_a_combo_whose_models_column_is_not_a_list_counts_zero(self):
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE combos (id TEXT PRIMARY KEY, name TEXT, kind TEXT, models TEXT)")
        conn.execute("INSERT INTO combos VALUES ('1', 'nulo', 'fallback', NULL)")
        conn.execute("INSERT INTO combos VALUES ('2', 'objeto', 'fallback', '{\"a\": 1}')")
        conn.execute("INSERT INTO combos VALUES ('3', 'bom', 'fallback', '[\"a\", \"b\"]')")
        conn.commit()
        conn.close()
        self.assertEqual([c["models"] for c in get_all_combos(self.db)], [[], [], ["a", "b"]])
        saida = self.status()
        self.assertIn("nulo (0 modelos)", saida)
        self.assertIn("bom (2 modelos)", saida)


if __name__ == "__main__":
    unittest.main()
