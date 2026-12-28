"""Os SEIS cartoes do painel, sempre os mesmos e sempre na mesma ordem.

A regra do dono e uma so: "as telas tem cards diferentes entre Litellmrtk,
omnirtk e etc, tem que ter todos os cards iguais". O cartao EXISTE nos tres,
sempre; o que muda e o conteudo. Quando este gateway nao tem aquele conceito, o
cartao aparece com o estado vazio dizendo por que esta vazio AQUI -- e nao some
da tela.

Esta guarda existe porque a alternativa e alguem abrir as tres telas lado a lado
e reparar na falta. Foi assim que "Chaves virtuais" e "Modelos cadastrados"
ficaram so no LiteLlmRTKSync por tempo demais.
"""

import os
import sqlite3
import tempfile
import time
import unittest

from omni_rtksync.gateway import get_all_api_keys, get_all_registered_models
from omni_rtksync.models import (
    ConnectionRecord,
    RegisteredModelRecord,
    VirtualKeyRecord,
)
from omni_rtksync import render

# A ordem e contrato, nao gosto: e a mesma nos tres paineis.
CARD_ORDER = [
    "gateway.title",
    "cron.title",
    "connections.title",
    "keys.title",
    "models.title",
    "combos.title",
]


def page(**overrides):
    base = dict(
        connections=[],
        combos=[],
        cron={"active": True, "intervalSeconds": 300, "totalRenewals": 0},
        gateway={"url": "http://gw:20128", "online": True, "statusCode": 200,
                 "latencyMs": 3, "dbOk": True, "dbConnections": 0, "dbCombos": 0},
        db_path="/app/data/storage.sqlite",
        router_url="http://gw:20128",
        current_user="admin",
        is_default_password=False,
        refresh_margin=900,
    )
    base.update(overrides)
    return render.render_dashboard(**base)


class TheSixCardsAreOnScreen(unittest.TestCase):
    def test_the_six_titles_appear_in_contract_order(self):
        for lang in ("en", "pt", "es"):
            html = page(lang=lang)
            positions = []
            for key in CARD_ORDER:
                title = render.translate(key, lang)
                self.assertIn(title, html, f"cartao ausente em {lang}: {key}")
                positions.append(html.index(title))
            self.assertEqual(
                positions,
                sorted(positions),
                f"os cartoes sairam fora de ordem em {lang}: {CARD_ORDER}",
            )

    def test_card_without_data_shows_empty_state_and_stays(self):
        """Estado vazio honesto e melhor que assimetria: o cartao continua la."""
        html = page(lang="pt")
        for key in ("connections.empty", "keys.empty", "models.empty", "combos.empty"):
            self.assertIn(render.translate(key, "pt"), html)
        # Os quatro usam o MESMO bloco de estado vazio da familia.
        self.assertEqual(html.count("bi-inbox fs-1"), 4)


class VirtualKeysOnScreen(unittest.TestCase):
    def _key_record(self, **fields):
        data = {
            "id": "72ad7e37-27fd-40cb-9d94-cb4f52471e99",
            "name": "litellm-bridge",
            "createdAt": "2026-09-13T20:21:08.112Z",
            "expiresAt": None,
            "revokedAt": None,
            "lastUsedAt": "2026-09-13T21:13:02.897Z",
            "isActive": True,
            "isBanned": False,
            "modelAccessMode": "all",
            "allowedModels": [],
            "scopes": ["self:usage"],
        }
        data.update(fields)
        return VirtualKeyRecord.from_row(data)

    def test_row_uses_the_seven_family_columns(self):
        html = render.render_keys_table([self._key_record()], "pt")
        self.assertIn("litellm-bridge", html)
        self.assertIn("Chave virtual", html)
        self.assertIn("key-detail-0", html)
        # As mesmas sete colunas dos irmaos, na mesma casca.
        for css_class in ("c-provider", "c-name", "c-type", "c-status",
                       "c-expiry", "c-renewal", "c-detail"):
            self.assertIn(css_class, html)

    def test_unnamed_key_is_identified_by_id_never_by_token(self):
        html = render.render_keys_table([self._key_record(name="")], "pt")
        self.assertIn("72ad7e37-27fd-40cb-9d94-cb4f52471e99", html)

    def test_three_refusal_paths_give_the_same_cell_state(self):
        """Revogada, banida e desativada: o gateway recusa as tres."""
        for field_name, value in (("revokedAt", "2026-09-13T22:00:00Z"),
                             ("isBanned", True),
                             ("isActive", False)):
            self.assertEqual(self._key_record(**{field_name: value}).health_status, "invalid")
        self.assertEqual(self._key_record().health_status, "no_expiration")

    def test_modal_shows_which_refusal_path_happened(self):
        html = render.render_keys_table([self._key_record(isBanned=True)], "pt")
        self.assertIn("Banida", html)

    def test_expiry_is_derived_from_expires_at(self):
        future = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7200))
        past = "2020-01-01T00:00:00Z"
        self.assertEqual(self._key_record(expiresAt=future).health_status, "active")
        self.assertEqual(self._key_record(expiresAt=past).health_status, "expired")


class RegisteredModelsOnScreen(unittest.TestCase):
    def _model_record(self, connection=None, **fields):
        data = {
            "id": "gemini-2.5-pro",
            "name": "Gemini 2.5 Pro",
            "provider": "gemini",
            "connectionId": "conn-1",
            "source": "imported",
            "description": "Stable release of Gemini 2.5 Pro",
            "inputTokenLimit": 1048576,
            "outputTokenLimit": 65536,
            "supportedEndpoints": ["chat"],
        }
        data.update(fields)
        return RegisteredModelRecord.from_row(data, connection)

    def test_row_uses_the_seven_family_columns(self):
        html = render.render_models_table([self._model_record()], "pt")
        self.assertIn("gemini-2.5-pro", html)
        self.assertIn("Modelo sincronizado", html)
        self.assertIn("model-detail-0", html)
        for css_class in ("c-provider", "c-name", "c-type", "c-status",
                       "c-expiry", "c-renewal", "c-detail"):
            self.assertIn(css_class, html)

    def test_status_is_inherited_from_the_serving_connection(self):
        connection = ConnectionRecord(
            id="conn-1", provider="gemini", name="Google AI Studio PathBit",
            data={"apiKey": "k", "credentialState": "invalid"},
        )
        model = self._model_record(connection=connection)
        self.assertEqual(model.health_status, "invalid")
        html = render.render_models_table([model], "pt")
        self.assertIn("Google AI Studio PathBit", html)
        self.assertIn("vêm da conexão", html)

    def test_orphan_model_claims_no_unmeasured_health(self):
        self.assertEqual(self._model_record().health_status, "not_checked")

    def test_a_large_catalog_is_paginated_by_ten(self):
        """Paginar substituiu o corte fixo em 150 linhas.

        Truncar em silencio mentia sobre o tamanho do catalogo, e truncar
        avisando ("mostrando 150 de 550") deixava as outras 400 linhas
        inalcancaveis. Dez por pagina mostra menos e nao esconde nada.
        """
        many = [self._model_record(id=f"m-{i}") for i in range(25)]
        html = render.render_models_table(many, "pt")
        self.assertIn("model-detail-9", html)
        self.assertNotIn("model-detail-10", html)
        self.assertIn("page_models=2", html, "a barra leva a pagina seguinte")

    def test_last_catalog_page_holds_the_rest(self):
        many = [self._model_record(id=f"m-{i}") for i in range(25)]
        html = render.render_models_table(many, "pt", query={"page_models": ["3"]})
        self.assertIn("model-detail-4", html)
        self.assertNotIn("model-detail-5", html)


class NothingSecretOnScreen(unittest.TestCase):
    """O material da chave virtual nao sai do banco -- nem por engano."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "storage.sqlite")
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE api_keys (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, key TEXT NOT NULL UNIQUE,
                key_prefix TEXT, key_hash TEXT, created_at TEXT NOT NULL,
                expires_at TEXT, revoked_at TEXT, last_used_at TEXT,
                is_active INTEGER NOT NULL DEFAULT 1, is_banned INTEGER NOT NULL DEFAULT 0,
                model_access_mode TEXT NOT NULL DEFAULT 'all',
                allowed_models TEXT DEFAULT '[]', scopes TEXT
            )
        """)
        conn.execute(
            "INSERT INTO api_keys (id, name, key, key_prefix, key_hash, created_at, scopes) "
            "VALUES ('k1', 'ponte', 'sk-segredo-inteiro-nao-pode-vazar', 'sk-segred', "
            "'hash-tambem-nao', '2026-09-13T20:21:08.112Z', '[\"self:usage\"]')"
        )
        conn.execute("""
            CREATE TABLE key_value (
                namespace TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY (namespace, key)
            )
        """)
        conn.execute(
            "INSERT INTO key_value VALUES ('syncedAvailableModels', 'gemini:conn-1', "
            '\'[{"id":"gemini-2.5-pro","name":"Gemini 2.5 Pro","source":"imported"}]\')'
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_reading_returns_no_token_prefix_or_hash(self):
        keys = get_all_api_keys(self.db_path)
        self.assertEqual(len(keys), 1)
        raw = repr(keys)
        for secret in ("sk-segredo-inteiro-nao-pode-vazar", "sk-segred", "hash-tambem-nao"):
            self.assertNotIn(secret, raw)
        self.assertEqual(keys[0]["name"], "ponte")

    def test_rendered_page_does_not_contain_the_token(self):
        keys = [VirtualKeyRecord.from_row(k) for k in get_all_api_keys(self.db_path)]
        html = page(keys=keys, lang="pt")
        for secret in ("sk-segredo-inteiro-nao-pode-vazar", "sk-segred", "hash-tambem-nao"):
            self.assertNotIn(secret, html)
        self.assertIn("ponte", html)

    def test_catalog_comes_from_key_value_with_provider_and_connection(self):
        models = get_all_registered_models(self.db_path)
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], "gemini-2.5-pro")
        self.assertEqual(models[0]["provider"], "gemini")
        self.assertEqual(models[0]["connectionId"], "conn-1")


class OldSchemaDoesNotBreakTheDashboard(unittest.TestCase):
    """Instalacao sem as tabelas novas mostra o cartao vazio, nao um erro."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "storage.sqlite")
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT)")
        conn.commit()
        conn.close()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_without_api_keys_and_key_value_returns_empty_list(self):
        self.assertEqual(get_all_api_keys(self.db_path), [])
        self.assertEqual(get_all_registered_models(self.db_path), [])


if __name__ == "__main__":
    unittest.main()
