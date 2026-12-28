"""O sincronizador só toca um banco que reconhece como o do OmniRoute.

`storage.sqlite` e `provider_connections` não são nomes exclusivos deste
gateway. O gomniroute (reescrita em Go) usa os dois com outras colunas e outros
tipos: `id INTEGER`, `label`, `expires_at INTEGER` em segundos. Medido ao vivo,
um `--once` contra ele saía com código 0 e regravava `expires_at` e
`updated_at` -- colunas numéricas -- com texto ISO, e o `--status` terminava em
traceback. Já a reescrita em Rust não tem SQLite nenhum: guarda o estado em
arquivos JSON, e o sincronizador ficava "aguardando o banco" para sempre.

`banco_utilizavel` responde antes de qualquer leitura ou escrita, e nunca cria
nem modifica nada.
"""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from omni_rtksync import gateway
from omni_rtksync.cli import OmniSyncEngine, main
from omni_rtksync.config import Settings
from omni_rtksync.gateway import (
    COLUNAS_OBRIGATORIAS,
    banco_ainda_nao_criado,
    banco_utilizavel,
    get_all_connections,
    get_db_connection,
    normalize_expiry_format,
    update_connection,
    update_connection_health,
)

# Tabela do gomniroute v1.1.1, copiada do banco que o próprio gateway criou no
# teste ao vivo (colunas e tipos medidos; os comentários do original saíram).
SCHEMA_DO_GOMNIROUTE = """
CREATE TABLE provider_connections (
  id                    INTEGER PRIMARY KEY AUTOINCREMENT,
  provider              TEXT    NOT NULL,
  label                 TEXT    NOT NULL DEFAULT '',
  auth_type             TEXT    NOT NULL DEFAULT 'apikey',
  api_key               TEXT,
  access_token          TEXT,
  refresh_token         TEXT,
  id_token              TEXT,
  expires_at            INTEGER,
  scope                 TEXT,
  account_id            TEXT,
  base_url              TEXT,
  provider_specific     TEXT,
  is_active             INTEGER NOT NULL DEFAULT 1,
  priority              INTEGER NOT NULL DEFAULT 0,
  global_priority       INTEGER NOT NULL DEFAULT 0,
  weight                INTEGER NOT NULL DEFAULT 1,
  max_concurrent        INTEGER NOT NULL DEFAULT 0,
  rate_limited_until    INTEGER NOT NULL DEFAULT 0,
  backoff_level         INTEGER NOT NULL DEFAULT 0,
  consecutive_failures  INTEGER NOT NULL DEFAULT 0,
  consecutive_use_count INTEGER NOT NULL DEFAULT 0,
  test_status           TEXT    NOT NULL DEFAULT '',
  last_error            TEXT,
  last_error_type       TEXT,
  error_code            TEXT,
  last_used_at          INTEGER NOT NULL DEFAULT 0,
  last_success_at       INTEGER NOT NULL DEFAULT 0,
  created_at            INTEGER NOT NULL DEFAULT 0,
  updated_at            INTEGER NOT NULL DEFAULT 0
)
"""

AMBIENTE = {"CREDENTIAL_CHECK_ENABLED": "0", "DATA_DIR": "", "DASHBOARD_RECOVERY_HASH": ""}


def despejo(caminho):
    """Conteúdo lógico do banco, com o tipo de cada valor: INTEGER 1 não é TEXT '1'."""
    conn = sqlite3.connect(caminho)
    try:
        linhas = list(conn.iterdump())
        tipos = conn.execute(
            "SELECT id, typeof(id), typeof(expires_at), typeof(updated_at) FROM provider_connections"
        ).fetchall()
    finally:
        conn.close()
    return linhas, tipos


def impressao_digital(caminho):
    with open(caminho, "rb") as arquivo:
        return hashlib.sha256(arquivo.read()).hexdigest()


def roda_cli(*argumentos, ambiente=None):
    """Roda o CLI e devolve (código de saída, stdout, stderr)."""
    saida, erro = io.StringIO(), io.StringIO()
    codigo = 0
    with patch.dict(os.environ, {**AMBIENTE, **(ambiente or {})}), patch(
        "sys.argv", ["omnirtksync", *argumentos]
    ), redirect_stdout(saida), redirect_stderr(erro):
        try:
            main()
        except SystemExit as fim:
            codigo = fim.code if isinstance(fim.code, int) else 1
    return codigo, saida.getvalue(), erro.getvalue()


class BancoDeOutroProjetoERecusado(unittest.TestCase):
    """O schema do gomniroute: mesmo arquivo, mesma tabela, outros tipos."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(SCHEMA_DO_GOMNIROUTE)
        conn.executemany(
            "INSERT INTO provider_connections "
            "(provider, label, auth_type, api_key, access_token, refresh_token, expires_at, rate_limited_until) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [
                ("claude", "fake-oauth-vencendo", "oauth", None, "fake-access-AAAA", "fake-refresh-AAAA", 1798219629, 0),
                ("openai", "fake-apikey", "apikey", "sk-FAKE-0000000000000000", None, None, None, 1798219929),
                ("gemini", "fake-oauth-vencido", "oauth", None, "fake-access-BBBB", "fake-refresh-BBBB", 1798215429, 0),
            ],
        )
        conn.commit()
        conn.close()
        self.antes = despejo(self.db)
        self.digital = impressao_digital(self.db)

    def assert_banco_intacto(self):
        self.assertEqual(despejo(self.db), self.antes, "o banco de outro projeto foi alterado")
        self.assertEqual(impressao_digital(self.db), self.digital, "o arquivo mudou byte a byte")
        self.assertEqual(
            sorted(nome for nome in os.listdir(self.tmp.name) if nome.startswith("storage.sqlite")),
            ["storage.sqlite"],
            "a conferência deixou arquivo auxiliar do SQLite ao lado do banco",
        )

    def test_the_reason_names_the_schema_the_column_and_the_other_project(self):
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("não tem o schema do OmniRoute", motivo)
        self.assertIn("provider_connections.id", motivo)
        self.assertIn("INTEGER", motivo)
        self.assertIn("gomniroute", motivo)
        self.assertIn("não são suportados", motivo)
        self.assert_banco_intacto()

    def test_once_exits_non_zero_and_writes_nothing(self):
        codigo, saida, erro = roda_cli("--db-path", self.db, "--once", "--no-web")
        self.assertEqual(codigo, 1)
        self.assertIn("não tem o schema do OmniRoute", erro)
        self.assertNotIn("Traceback", saida + erro)
        self.assertNotIn("renovadas", saida, "nenhum resumo de sucesso para um banco recusado")
        self.assert_banco_intacto()

    def test_status_exits_non_zero_without_a_traceback(self):
        # Antes: TypeError: unsupported format string passed to NoneType.__format__
        codigo, saida, erro = roda_cli("--db-path", self.db, "--status")
        self.assertEqual(codigo, 1)
        self.assertIn("não tem o schema do OmniRoute", erro)
        self.assertNotIn("Traceback", saida + erro)
        self.assertNotIn("Conexões Registradas", saida)
        self.assert_banco_intacto()

    def test_the_daemon_cycle_is_skipped_and_the_reason_is_logged_once(self):
        motor = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        with patch("omni_rtksync.cli.log_msg") as registro:
            primeiro = motor.sync_all()
            segundo = motor.sync_all()
        for resumo in (primeiro, segundo):
            self.assertFalse(resumo["success"])
            self.assertIn("não tem o schema do OmniRoute", resumo["error"])
            self.assertEqual(resumo["refreshed"], 0)
            self.assertEqual(resumo["total_connections"], 0)
        falhas = [chamada for chamada in registro.call_args_list if chamada.args[0] == "FALHA"]
        self.assertEqual(len(falhas), 1, "o motivo sai uma vez por execução, não a cada ciclo")
        self.assertIn("nada foi gravado", falhas[0].args[1])
        self.assert_banco_intacto()

    def test_a_database_in_wal_mode_gets_no_side_files_from_the_check(self):
        conn = sqlite3.connect(self.db)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.close()
        antes = sorted(os.listdir(self.tmp.name))
        self.assertFalse(banco_utilizavel(self.db)[0])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), antes)


class BancoAusente(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")

    def test_json_state_beside_the_missing_file_means_an_unsupported_gateway(self):
        # Layout do omniroute-rust: o estado são arquivos JSON na pasta de dados.
        for nome in ("provider-connections.json", "dashboard-auth.json"):
            with open(os.path.join(self.tmp.name, nome), "w", encoding="utf-8") as arquivo:
                arquivo.write("[]")
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("arquivos JSON", motivo)
        self.assertIn("provider-connections.json", motivo)
        self.assertIn("não tem storage.sqlite", motivo)
        self.assertIn("OmniRTKSync não funciona com ele", motivo)
        self.assertFalse(banco_ainda_nao_criado(self.db), "isto não é espera: o banco nunca vai existir")

        motor = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        resumo = motor.sync_all()
        self.assertFalse(resumo["success"])
        self.assertFalse(resumo.get("waiting_for_gateway"))
        self.assertIn("arquivos JSON", resumo["error"])

        codigo, _, erro = roda_cli("--db-path", self.db, "--once", "--no-web")
        self.assertEqual(codigo, 1)
        self.assertIn("arquivos JSON", erro)
        self.assertFalse(os.path.exists(self.db))

    def test_the_panel_own_files_are_not_mistaken_for_gateway_state(self):
        with open(os.path.join(self.tmp.name, ".dashboard_auth.json"), "w", encoding="utf-8") as arquivo:
            arquivo.write("{}")
        self.assertTrue(banco_ainda_nao_criado(self.db))
        self.assertIn("não encontrado", banco_utilizavel(self.db)[1])

    def test_a_missing_file_is_the_waiting_state_for_the_daemon_and_nothing_is_created(self):
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("não encontrado", motivo)
        self.assertIn(self.db, motivo)

        motor = OmniSyncEngine(Settings(db_path=self.db, enable_web=False, validate_credentials=False))
        with patch("omni_rtksync.cli.log_msg") as registro:
            resumo = motor.sync_all()
        self.assertTrue(resumo["success"])
        self.assertTrue(resumo["waiting_for_gateway"])
        registro.assert_called_once_with("INFO", f"Aguardando o gateway criar o banco em: {self.db}")
        self.assertFalse(os.path.exists(self.db), "nenhum caminho pode criar o banco do gateway")

    def test_status_and_once_do_not_wait_and_do_not_create_the_file(self):
        for modo in ("--status", "--once"):
            with self.subTest(modo=modo):
                codigo, saida, erro = roda_cli("--db-path", self.db, modo, "--no-web")
                self.assertEqual(codigo, 1)
                self.assertIn("não encontrado", erro)
                self.assertNotIn("Traceback", saida + erro)
                self.assertFalse(os.path.exists(self.db))

    def test_opening_never_creates_the_file_even_if_it_vanishes_after_the_check(self):
        # A conferência de existência e a abertura não são atômicas. Sem o modo
        # `rw` na URI, o sqlite3.connect criava um storage.sqlite vazio aqui.
        with patch.object(gateway.os.path, "exists", return_value=True):
            with self.assertRaises(sqlite3.OperationalError):
                get_db_connection(self.db)
        self.assertFalse(os.path.isfile(self.db))


class BancoDoOmniRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")

    def cria(self, colunas, tipo_do_id="TEXT PRIMARY KEY"):
        if os.path.exists(self.db):
            os.remove(self.db)
        definicao = ", ".join(
            f"{nome} {tipo_do_id}" if nome == "id" else f"{nome} TEXT" for nome in colunas
        )
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({definicao})")
        conn.execute(
            "INSERT INTO provider_connections (id) VALUES ('c1')"
            if "id" in colunas and "INTEGER" not in tipo_do_id
            else "SELECT 1"
        )
        conn.commit()
        conn.close()

    def test_the_minimal_schema_is_accepted(self):
        self.cria(COLUNAS_OBRIGATORIAS)
        self.assertEqual(banco_utilizavel(self.db), (True, ""))

    def test_the_required_columns_are_enough_for_every_statement_of_the_module(self):
        """A lista vem do SQL do módulo: com ela, nenhuma instrução falha por coluna ausente."""
        self.cria(COLUNAS_OBRIGATORIAS)
        self.assertEqual(len(get_all_connections(self.db)), 1)
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1789226422362))
        self.assertTrue(update_connection(self.db, "c1", "fake-access", "fake-refresh", 1789226422362))
        self.assertTrue(update_connection_health(self.db, "c1", test_status="invalid"))

    def test_each_missing_column_is_named(self):
        for ausente in COLUNAS_OBRIGATORIAS:
            with self.subTest(coluna=ausente):
                self.cria([c for c in COLUNAS_OBRIGATORIAS if c != ausente])
                utilizavel, motivo = banco_utilizavel(self.db)
                self.assertFalse(utilizavel)
                self.assertIn(f"falta a coluna provider_connections.{ausente}", motivo)
                self.assertIn("não tem o schema do OmniRoute", motivo)

    def test_an_integer_id_is_named_as_mistyped(self):
        self.cria(COLUNAS_OBRIGATORIAS, tipo_do_id="INTEGER PRIMARY KEY")
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("provider_connections.id é INTEGER", motivo)

    def test_a_database_without_the_table_is_refused(self):
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE outra (id TEXT)")
        conn.commit()
        conn.close()
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("falta a tabela provider_connections", motivo)

    def test_a_file_that_is_not_sqlite_is_refused_and_left_alone(self):
        with open(self.db, "w", encoding="utf-8") as arquivo:
            arquivo.write('[{"id": "conn_1", "provider": "codex"}]' * 8)
        digital = impressao_digital(self.db)
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("não é um banco SQLite", motivo)
        self.assertEqual(impressao_digital(self.db), digital)
        self.assertEqual(os.listdir(self.tmp.name), ["storage.sqlite"])

    def test_an_unreadable_file_says_who_runs_and_who_owns(self):
        self.cria(COLUNAS_OBRIGATORIAS)
        # `os.access` simulado: a suíte pode rodar como root, que lê qualquer modo.
        with patch.object(gateway.os, "access", return_value=False):
            utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("Sem permissão para ler", motivo)
        self.assertIn(f"uid {os.getuid()}", motivo)
        self.assertIn(f"pertence ao uid {os.stat(self.db).st_uid}", motivo)

    @unittest.skipIf(os.getuid() == 0, "root atravessa qualquer pasta")
    def test_an_unreachable_folder_is_a_permission_problem_not_a_wait(self):
        self.cria(COLUNAS_OBRIGATORIAS)
        os.chmod(self.tmp.name, 0o000)
        self.addCleanup(os.chmod, self.tmp.name, 0o700)
        utilizavel, motivo = banco_utilizavel(self.db)
        self.assertFalse(utilizavel)
        self.assertIn("Sem permissão para acessar", motivo)
        self.assertIn(f"uid {os.getuid()}", motivo)
        self.assertFalse(banco_ainda_nao_criado(self.db))


if __name__ == "__main__":
    unittest.main()
