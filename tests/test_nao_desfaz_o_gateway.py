"""O sincronizador não desfaz o que o gateway decidiu.

Medido contra o OmniRoute 3.8.56:

- `update_connection` gravava `test_status='active'` por cima de `banned`, que
  é terminal no gateway, e deixava `error_code`/`last_error` de uma falha
  antiga ao lado do `active` novo;
- `token_expires_at` não era gravada, e o gateway -- que a prefere a
  `expires_at` -- renovava de novo a conta recém-renovada;
- a escrita partia da foto do início do ciclo: um token que o gateway
  rotacionou nesse meio-tempo voltava a ser o antigo;
- duas chamadas seguidas do gravador de sondagem, com o mesmo veredito,
  regravavam `last_tested`, `last_health_check_at`, `updated_at` e
  `credentialCheckedAt`.

Só segredos falsos, e o schema é um recorte do `provider_connections` real.
"""

import base64
import json
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from omni_rtksync import cli, gateway
from omni_rtksync.cli import OmniSyncEngine
from omni_rtksync.config import Settings
from omni_rtksync.models import ConnectionRecord
from omni_rtksync.gateway import (
    ESTADOS_TERMINAIS,
    RECUSA_ALTERADA,
    get_all_connections,
    normalize_expiry_format,
    to_iso_utc,
    update_connection,
    update_connection_health,
)

COLUNAS = (
    "id TEXT PRIMARY KEY, provider TEXT NOT NULL, auth_type TEXT, name TEXT, "
    "is_active INTEGER DEFAULT 1, access_token TEXT, refresh_token TEXT, expires_at TEXT, "
    "token_expires_at TEXT, test_status TEXT, error_code TEXT, last_error TEXT, "
    "last_error_at TEXT, last_error_type TEXT, last_error_source TEXT, "
    "backoff_level INTEGER DEFAULT 0, rate_limited_until TEXT, last_health_check_at TEXT, "
    "last_tested TEXT, api_key TEXT, provider_specific_data TEXT, email TEXT, "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL"
)
ERRO_ANTIGO = {
    "error_code": "network_error",
    "last_error": "fetch failed",
    "last_error_at": "2026-12-25T17:00:00.000Z",
    "last_error_type": "network",
    "last_error_source": "oauth",
}
NOVA_EXPIRACAO_MS = 1893456000000  # 2030-01-01T00:00:00.000Z


def iso(segundos_a_partir_de_agora):
    return (
        datetime.fromtimestamp(time.time() + segundos_a_partir_de_agora, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


class Banco(unittest.TestCase):
    colunas = COLUNAS

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = os.path.join(self.tmp.name, "host")
        os.makedirs(self.host)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(f"CREATE TABLE provider_connections ({self.colunas})")
        conn.commit()
        conn.close()
        ambiente = patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": "", "HOST_HOME": self.host})
        ambiente.start()
        self.addCleanup(ambiente.stop)

    def insere(self, cid="c1", provider="codex", **colunas):
        campos = {
            "id": cid, "provider": provider, "name": f"fake-{cid}",
            "access_token": "fake-access-antigo", "refresh_token": "fake-refresh-antigo",
            "expires_at": "2026-01-01T00:00:00.000Z", "test_status": "active",
            "created_at": "2026-01-01T00:00:00.000Z", "updated_at": "2026-01-01T00:00:00.000Z",
        }
        if "email TEXT" in self.colunas:
            campos["email"] = "owner@example.invalid"
        campos.update(colunas)
        conn = sqlite3.connect(self.db)
        conn.execute(
            f"INSERT INTO provider_connections ({', '.join(campos)}) "
            f"VALUES ({', '.join('?' * len(campos))})",
            list(campos.values()),
        )
        conn.commit()
        conn.close()

    def sql(self, instrucao, *valores):
        conn = sqlite3.connect(self.db)
        conn.execute(instrucao, valores)
        conn.commit()
        conn.close()

    def linha(self, cid="c1"):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM provider_connections WHERE id = ?", (cid,)).fetchone())
        finally:
            conn.close()

    def foto(self, cid="c1"):
        return next(c for c in get_all_connections(self.db) if c["id"] == cid)

    def motor(self, **ajustes):
        ajustes.setdefault("validate_credentials", False)
        return OmniSyncEngine(Settings(db_path=self.db, host_home=self.host, enable_web=False, **ajustes))

    def credencial_do_codex_no_host(self):
        os.makedirs(os.path.join(self.host, ".codex"))
        with open(os.path.join(self.host, ".codex", "auth.json"), "w", encoding="utf-8") as arquivo:
            json.dump({"tokens": {"access_token": "fake-host-access", "refresh_token": "fake-host-refresh",
                                  "id_token": "h." + base64.urlsafe_b64encode(b'{"email":"owner@example.invalid"}').decode() + ".s"}}, arquivo)


class ATestThatNeverReachedTheProvider(Banco):
    def test_the_reader_carries_the_kind_of_error_the_gateway_stored(self):
        self.insere(provider="deepseek", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", last_error="fetch failed", last_error_type="network_error")
        self.assertEqual(ConnectionRecord.from_row(self.foto()).health_status, "not_checked")


class EstadoTerminalFica(Banco):
    def test_a_renewal_keeps_each_terminal_state_and_its_error_fields(self):
        for estado in ESTADOS_TERMINAIS:
            with self.subTest(estado=estado):
                self.insere(cid=estado, test_status=estado, **ERRO_ANTIGO)
                self.assertTrue(update_connection(self.db, estado, "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
                depois = self.linha(estado)
                self.assertEqual(depois["access_token"], "fake-novo", "o token novo é gravado mesmo assim")
                self.assertEqual(depois["test_status"], estado)
                for campo, valor in ERRO_ANTIGO.items():
                    self.assertEqual(depois[campo], valor)

    def test_a_terminal_state_is_recognised_whatever_its_case_or_padding(self):
        self.insere(test_status=" Banned ", **ERRO_ANTIGO)
        self.assertTrue(update_connection(self.db, "c1", "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
        depois = self.linha()
        self.assertEqual(depois["test_status"], " Banned ")
        self.assertEqual(depois["last_error"], "fetch failed")

    def test_the_terminal_set_is_the_gateway_one(self):
        self.assertEqual(set(ESTADOS_TERMINAIS), {"banned", "expired", "deactivated", "credits_exhausted"})

    def test_a_renewal_over_an_ordinary_error_writes_active_and_clears_the_error(self):
        # A linha medida: 'error' virava 'active' com network_error ao lado.
        self.insere(test_status="error", backoff_level=2, **ERRO_ANTIGO)
        self.assertTrue(update_connection(self.db, "c1", "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
        depois = self.linha()
        self.assertEqual(depois["test_status"], "active")
        for campo in ERRO_ANTIGO:
            self.assertIsNone(depois[campo], f"{campo} sobrou ao lado de 'active'")
        self.assertEqual(depois["backoff_level"], 2, "o recuo é do gateway; renovar não prova que a cota voltou")

    def test_a_cooldown_still_in_force_keeps_the_health_state(self):
        ate = iso(1800)
        self.insere(test_status="unavailable", rate_limited_until=ate, **ERRO_ANTIGO)
        self.assertTrue(update_connection(self.db, "c1", "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
        depois = self.linha()
        self.assertEqual(depois["access_token"], "fake-novo")
        self.assertEqual(depois["test_status"], "unavailable")
        self.assertEqual(depois["rate_limited_until"], ate)
        self.assertEqual(depois["last_error"], "fetch failed")

    def test_a_probe_verdict_does_not_replace_a_terminal_state(self):
        for veredito in ("active", "invalid", "unreachable"):
            with self.subTest(veredito=veredito):
                self.insere(cid=veredito, provider="groq", test_status="banned", last_error="conta banida")
                update_connection_health(self.db, veredito, test_status=veredito, last_error="HTTP 401")
                depois = self.linha(veredito)
                self.assertEqual(depois["test_status"], "banned")
                self.assertEqual(depois["last_error"], "conta banida")

    def test_a_valid_probe_over_invalid_clears_the_error_it_left(self):
        self.insere(provider="groq", test_status="invalid", last_error="HTTP 401", error_code="401")
        # O ciclo devolve em last_error o erro que leu da própria linha.
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", last_error="HTTP 401"))
        depois = self.linha()
        self.assertEqual(depois["test_status"], "active")
        self.assertIsNone(depois["last_error"])
        self.assertIsNone(depois["error_code"])


class ExpiracaoNasDuasColunas(Banco):
    def test_a_renewal_writes_the_same_iso_to_both_columns(self):
        self.insere(token_expires_at=iso(150))
        self.assertTrue(update_connection(self.db, "c1", "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
        depois = self.linha()
        self.assertEqual(depois["expires_at"], "2030-01-01T00:00:00.000Z")
        self.assertEqual(depois["token_expires_at"], depois["expires_at"])

    def test_normalization_fills_an_empty_or_equally_broken_column(self):
        for cid, antes in (("vazia", None), ("igual", "1800000000000")):
            with self.subTest(token_expires_at=antes):
                self.insere(cid=cid, expires_at="1800000000000", token_expires_at=antes)
                self.assertTrue(normalize_expiry_format(self.db, cid, 1800000000000, lido="1800000000000"))
                depois = self.linha(cid)
                self.assertEqual(depois["expires_at"], to_iso_utc(1800000000000))
                self.assertEqual(depois["token_expires_at"], depois["expires_at"])

    def test_normalization_leaves_a_different_expiry_the_gateway_wrote(self):
        do_gateway = iso(8 * 3600)
        self.insere(expires_at="1800000000000", token_expires_at=do_gateway)
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1800000000000, lido="1800000000000"))
        self.assertEqual(self.linha()["token_expires_at"], do_gateway)


class SemAColunaNova(Banco):
    """Instalação mais antiga, sem token_expires_at nem provider_specific_data."""

    colunas = (
        "id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT, access_token TEXT, "
        "refresh_token TEXT, expires_at TEXT, test_status TEXT, created_at TEXT, updated_at TEXT"
    )

    def test_both_writers_still_work(self):
        self.insere(expires_at="1800000000000")
        self.assertTrue(normalize_expiry_format(self.db, "c1", 1800000000000, lido="1800000000000"))
        self.assertTrue(update_connection(self.db, "c1", "fake-novo", "fake-novo-r", NOVA_EXPIRACAO_MS))
        self.assertEqual(self.linha()["expires_at"], "2030-01-01T00:00:00.000Z")


class ComparaAntesDeGravar(Banco):
    def gateway_rotaciona(self, cid="c1"):
        self.sql(
            "UPDATE provider_connections SET access_token = ?, refresh_token = ?, expires_at = ?, "
            "token_expires_at = ? WHERE id = ?",
            "fake-ROTATED-by-gateway-access", "fake-ROTATED-by-gateway-refresh", self.rotacao, self.rotacao, cid,
        )

    def setUp(self):
        super().setUp()
        self.rotacao = iso(8 * 3600)

    def assert_rotacao_intacta(self):
        depois = self.linha()
        self.assertEqual(depois["access_token"], "fake-ROTATED-by-gateway-access")
        self.assertEqual(depois["refresh_token"], "fake-ROTATED-by-gateway-refresh")
        self.assertEqual(depois["expires_at"], self.rotacao)
        self.assertEqual(depois["token_expires_at"], self.rotacao)

    def test_a_rotation_between_the_snapshot_and_the_write_aborts_the_write(self):
        self.insere()
        foto = self.foto()
        self.gateway_rotaciona()
        recusa = []
        gravou = update_connection(
            self.db, "c1", "fake-host-access", "fake-host-refresh", NOVA_EXPIRACAO_MS,
            lidos=(foto["accessToken"], foto["refreshToken"]), recusa=recusa,
        )
        self.assertFalse(gravou)
        self.assertEqual(recusa, [RECUSA_ALTERADA])
        self.assert_rotacao_intacta()

    def test_an_unchanged_row_is_written(self):
        self.insere()
        foto = self.foto()
        self.assertTrue(update_connection(
            self.db, "c1", "fake-host-access", "fake-host-refresh", NOVA_EXPIRACAO_MS,
            lidos=(foto["accessToken"], foto["refreshToken"]),
        ))
        self.assertEqual(self.linha()["access_token"], "fake-host-access")

    def test_the_cycle_logs_it_and_does_not_count_a_renewal(self):
        self.insere()
        self.credencial_do_codex_no_host()
        leitura_de_verdade = cli.get_all_connections

        def le_e_o_gateway_rotaciona_em_seguida(db_path):
            conexoes = leitura_de_verdade(db_path)
            self.gateway_rotaciona()
            return conexoes

        with patch.object(cli, "get_all_connections", side_effect=le_e_o_gateway_rotaciona_em_seguida), patch(
            "omni_rtksync.cli.log_msg"
        ) as registro:
            resumo = self.motor().sync_all()
        self.assert_rotacao_intacta()
        self.assertEqual(resumo["refreshed"], 0)
        self.assertTrue(resumo["success"], "o gateway ter sido mais rápido não é falha")
        avisos = [c.args[1] for c in registro.call_args_list if c.args[0] == "AVISO"]
        self.assertEqual(len(avisos), 1)
        self.assertIn("O gateway alterou esta conexão durante o ciclo: nada foi gravado", avisos[0])
        self.assertFalse([c for c in registro.call_args_list if c.args[0] == "SUCESSO"])

    def test_an_expired_hold_is_removed_only_if_it_is_still_the_one_that_was_read(self):
        vencida = iso(-7200)
        self.insere(rate_limited_until=vencida)
        nova = iso(1800)
        self.sql("UPDATE provider_connections SET rate_limited_until = ? WHERE id = 'c1'", nova)
        self.assertFalse(update_connection_health(self.db, "c1", clear_rate_limit=True, trava_lida=vencida))
        self.assertEqual(self.linha()["rate_limited_until"], nova)

        self.assertTrue(update_connection_health(self.db, "c1", clear_rate_limit=True, trava_lida=nova))
        self.assertIsNone(self.linha()["rate_limited_until"])

    def test_the_cycle_keeps_a_hold_the_gateway_set_after_the_snapshot(self):
        self.insere(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    rate_limited_until=iso(-7200))
        nova = iso(1800)
        leitura_de_verdade = cli.get_all_connections

        def le_e_o_gateway_trava_em_seguida(db_path):
            conexoes = leitura_de_verdade(db_path)
            self.sql("UPDATE provider_connections SET rate_limited_until = ? WHERE id = 'c1'", nova)
            return conexoes

        with patch.object(cli, "get_all_connections", side_effect=le_e_o_gateway_trava_em_seguida), patch(
            "omni_rtksync.cli.log_msg"
        ) as registro:
            self.motor().sync_all()
        self.assertEqual(self.linha()["rate_limited_until"], nova)
        self.assertTrue([c for c in registro.call_args_list if "alterou a trava de rate limit" in c.args[1]])

    def test_normalization_does_not_replace_an_expiry_the_gateway_just_wrote(self):
        self.insere(expires_at="1800000000000")
        do_gateway = iso(8 * 3600)
        self.sql("UPDATE provider_connections SET expires_at = ? WHERE id = 'c1'", do_gateway)
        self.assertFalse(normalize_expiry_format(self.db, "c1", 1800000000000, lido="1800000000000"))
        self.assertEqual(self.linha()["expires_at"], do_gateway)


class ContaDesativadaFicaComoEsta(Banco):
    def test_the_reader_says_whether_the_account_is_active(self):
        self.insere(cid="ligada", is_active=1)
        self.insere(cid="desligada", is_active=0)
        self.assertTrue(self.foto("ligada")["isActive"])
        self.assertFalse(self.foto("desligada")["isActive"])

    def test_an_inactive_connection_is_neither_renewed_nor_probed_nor_written(self):
        # Tudo o que o ciclo faria numa conta ligada: formato numérico, trava
        # vencida, token vencido e credencial diferente no host.
        self.insere(is_active=0, expires_at="1500000000000", rate_limited_until=iso(-7200))
        self.insere(cid="k1", provider="groq", is_active=0, access_token=None, refresh_token=None,
                    api_key="sk-fake")
        self.credencial_do_codex_no_host()
        antes = (self.linha("c1"), self.linha("k1"))
        motor = self.motor(validate_credentials=True)
        with patch.object(motor.oauth_provider, "check_and_refresh") as oauth, patch.object(
            motor.api_provider, "check_and_refresh"
        ) as chave, patch.object(motor.local_provider, "check_and_refresh") as local, patch(
            "omni_rtksync.cli.log_msg"
        ) as registro:
            resumo = motor.sync_all()
        for provedor in (oauth, chave, local):
            provedor.assert_not_called()
        self.assertTrue(resumo["success"])
        self.assertEqual((self.linha("c1"), self.linha("k1")), antes)
        desativadas = [c for c in registro.call_args_list if "desativada no gateway" in c.args[1]]
        self.assertEqual(len(desativadas), 2)


class ARefusalTheGatewayRecordedAfterOurProbe(Banco):
    """A key the last cycle accepted and the gateway's own test then refused."""

    def refused_after_an_accepted_probe(self):
        probe = {"credentialState": "valid", "credentialCheckedAt": iso(-80)}
        self.insere(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", last_error="Invalid API key", last_error_type="upstream_auth_error",
                    last_error_at=iso(-5), rate_limited_until=iso(25), last_tested=iso(-5),
                    provider_specific_data=json.dumps(probe))

    def state(self):
        return ConnectionRecord.from_row(self.foto()).health_status

    def test_the_refusal_wins_over_the_older_probe(self):
        self.refused_after_an_accepted_probe()
        self.assertEqual(self.state(), "invalid")

    def test_a_probe_that_accepts_the_key_again_is_recorded_as_newer(self):
        # During the gateway's cooldown the row keeps its "error": only the time
        # of our verdict can say that it came after the refusal.
        self.refused_after_an_accepted_probe()
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"))
        self.assertEqual(self.linha()["test_status"], "error")
        self.assertEqual(self.state(), "rate_limited")
        time.sleep(0.01)
        self.assertFalse(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"),
                         "nothing is newer than our verdict now")

    def test_a_cycle_that_accepts_the_key_records_it(self):
        self.refused_after_an_accepted_probe()

        class Accepted:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        motor = self.motor(validate_credentials=True)
        motor.api_provider.opener = lambda request, timeout=None: Accepted()
        with patch("omni_rtksync.cli.log_msg"):
            motor.sync_all()
        self.assertEqual(self.state(), "rate_limited")


class QuemNaoMudaNaoGrava(Banco):
    def test_the_same_verdict_twice_leaves_the_row_alone(self):
        self.insere(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="invalid", last_error="HTTP 401")
        self.assertTrue(update_connection_health(self.db, "c1", test_status="active", credential_state="valid"))
        primeira = self.linha()
        self.assertEqual(primeira["test_status"], "active")
        self.assertIsNotNone(primeira["last_tested"])
        self.assertIn("credentialCheckedAt", json.loads(primeira["provider_specific_data"]))

        time.sleep(0.01)  # o carimbo tem resolução de milissegundos
        self.assertFalse(
            update_connection_health(self.db, "c1", test_status="active", credential_state="valid"),
            "nada mudou: nada a gravar",
        )
        self.assertEqual(self.linha(), primeira)

    def test_the_gateway_own_sweep_stamp_is_never_written(self):
        self.insere(provider="groq", api_key="sk-fake", test_status="active")
        update_connection_health(self.db, "c1", test_status="invalid", credential_state="invalid", last_error="HTTP 401")
        update_connection_health(self.db, "c1", clear_rate_limit=True)
        self.assertIsNone(self.linha()["last_health_check_at"])

        self.sql("UPDATE provider_connections SET last_health_check_at = '2026-12-25T17:00:00.000Z' WHERE id = 'c1'")
        update_connection_health(self.db, "c1", test_status="active", credential_state="valid")
        self.assertEqual(self.linha()["last_health_check_at"], "2026-12-25T17:00:00.000Z")

    def test_removing_an_expired_hold_is_not_a_test(self):
        self.insere(rate_limited_until=iso(-60))
        self.assertTrue(update_connection_health(self.db, "c1", clear_rate_limit=True))
        depois = self.linha()
        self.assertIsNone(depois["rate_limited_until"])
        self.assertIsNone(depois["last_tested"])
        self.assertFalse(update_connection_health(self.db, "c1", clear_rate_limit=True), "já não há trava")

    def test_the_second_cycle_with_live_checks_writes_nothing(self):
        """O caminho do padrão (CREDENTIAL_CHECK_ENABLED=1), com o provedor simulado."""
        self.insere(provider="groq", access_token=None, refresh_token=None, api_key="sk-fake",
                    test_status="error", **ERRO_ANTIGO)
        self.insere(cid="o1", provider="codex", expires_at=iso(86400), token_expires_at=iso(86400))

        class Resposta:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        motor = self.motor(validate_credentials=True)
        motor.api_provider.opener = lambda requisicao, timeout=None: Resposta()
        with patch("omni_rtksync.cli.log_msg"):
            motor.sync_all()
        primeira = (self.linha("c1"), self.linha("o1"))
        self.assertEqual(primeira[0]["test_status"], "active")
        self.assertIsNone(primeira[0]["last_error"])

        time.sleep(0.01)
        with patch("omni_rtksync.cli.log_msg"):
            resumo = motor.sync_all()
        self.assertTrue(resumo["success"])
        self.assertEqual((self.linha("c1"), self.linha("o1")), primeira, "um ciclo sem novidade não grava nada")


class RespostaSemTokenNaoApagaOQueEstaGravado(Banco):
    """Uma resposta 200 do provedor que não traz o token não pode custar o token guardado.

    Medido antes do conserto: `{"access_token": null}` na resposta do Google
    gravava NULL em `access_token` e registrava "OAuth renovado com sucesso".
    """

    def ciclo_do_google(self, resposta):
        self.insere(provider="antigravity", expires_at="2020-01-01T00:00:00.000Z")
        motor = self.motor()
        with patch.object(motor.google_provider, "refresh", return_value=(True, resposta, "OK")), patch.dict(
            os.environ, {"GOOGLE_CLIENT_ID": "fake-client", "GOOGLE_CLIENT_SECRET": "fake-secret"}
        ), patch("omni_rtksync.cli.log_msg") as registro:
            resumo = motor.sync_all()
        return resumo, [c.args for c in registro.call_args_list]

    def test_a_google_answer_without_an_access_token_writes_nothing(self):
        for resposta in ({"access_token": None, "expires_in": 3599}, {"access_token": "", "expires_in": 3599},
                         {"access_token": "   ", "expires_in": 3599}, {"expires_in": 3599}):
            with self.subTest(resposta=resposta):
                self.sql("DELETE FROM provider_connections")
                resumo, registros = self.ciclo_do_google(resposta)
                depois = self.linha()
                self.assertEqual(depois["access_token"], "fake-access-antigo")
                self.assertEqual(depois["refresh_token"], "fake-refresh-antigo")
                self.assertEqual(depois["updated_at"], "2026-01-01T00:00:00.000Z")
                self.assertEqual(resumo["refreshed"], 0)
                self.assertFalse(resumo["success"])
                self.assertFalse([t for p, t in registros if p == "SUCESSO"])
                self.assertTrue([t for p, t in registros if p == "FALHA" and "sem access_token" in t], registros)

    def test_a_google_answer_with_a_null_refresh_token_keeps_the_stored_one(self):
        resumo, _ = self.ciclo_do_google({"access_token": "fake-access-novo", "refresh_token": None, "expires_in": 3599})
        depois = self.linha()
        self.assertEqual(resumo["refreshed"], 1)
        self.assertEqual(depois["access_token"], "fake-access-novo")
        self.assertEqual(depois["refresh_token"], "fake-refresh-antigo")

    def test_a_generic_answer_with_a_null_refresh_token_keeps_the_one_in_use(self):
        class Resposta:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return json.dumps({"access_token": "fake-access-novo", "refresh_token": None}).encode("utf-8")

        conexao = {"provider": "claude", "isOAuth": True, "accessToken": "fake-access-antigo",
                   "refreshToken": "fake-refresh-antigo", "expiresAt": "2020-01-01T00:00:00.000Z"}
        with patch.dict(os.environ, {"CLAUDE_CLIENT_ID": "fake-client"}), patch.object(
            gateway.urllib.request.OpenerDirector, "open", return_value=Resposta()
        ):
            renovou, dados, _ = gateway.GenericOAuthProvider().check_and_refresh(conexao)
        self.assertTrue(renovou)
        self.assertEqual(dados["accessToken"], "fake-access-novo")
        self.assertEqual(dados["refreshToken"], "fake-refresh-antigo")


if __name__ == "__main__":
    unittest.main()
