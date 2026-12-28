"""The SIX cards of the dashboard, always the same and always in the same order.

The owner's rule is a single one: "the screens have different cards between
Litellmrtk, omnirtk and so on, they all have to have the same cards". The card
EXISTS in all three, always; what changes is the content. When this gateway does
not have that concept, the card shows up with the empty state saying why it is
empty HERE -- and does not vanish from the screen.

This guard exists because the alternative is someone opening the three screens
side by side and noticing what is missing. That is how "Virtual keys" and
"Registered models" stayed only in LiteLlmRTKSync for too long.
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
from omni_rtksync.i18n import translate

# The order is a contract, not taste: it is the same on all three dashboards.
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
                self.assertIn(title, html, f"card missing in {lang}: {key}")
                positions.append(html.index(title))
            self.assertEqual(
                positions,
                sorted(positions),
                f"the cards came out of order in {lang}: {CARD_ORDER}",
            )

    def test_card_without_data_shows_empty_state_and_stays(self):
        """An honest empty state is better than asymmetry: the card is still there."""
        html = page(lang="pt")
        for key in ("connections.empty", "keys.empty", "models.empty", "combos.empty"):
            self.assertIn(render.translate(key, "pt"), html)
        # All four use the SAME empty-state block of the family.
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
        self.assertIn(translate("type.virtual_key", "pt"), html)
        self.assertIn("key-detail-0", html)
        # The same seven columns as the siblings, in the same shell.
        for css_class in ("c-provider", "c-name", "c-type", "c-status",
                       "c-expiry", "c-renewal", "c-detail"):
            self.assertIn(css_class, html)

    def test_unnamed_key_is_identified_by_id_never_by_token(self):
        html = render.render_keys_table([self._key_record(name="")], "pt")
        self.assertIn("72ad7e37-27fd-40cb-9d94-cb4f52471e99", html)

    def test_three_refusal_paths_give_the_same_cell_state(self):
        """Revoked, banned and disabled: the gateway refuses all three."""
        for field_name, value in (("revokedAt", "2026-09-13T22:00:00Z"),
                             ("isBanned", True),
                             ("isActive", False)):
            self.assertEqual(self._key_record(**{field_name: value}).health_status, "invalid")
        self.assertEqual(self._key_record().health_status, "no_expiration")

    def test_modal_shows_which_refusal_path_happened(self):
        html = render.render_keys_table([self._key_record(isBanned=True)], "pt")
        self.assertIn(translate("keys.banned", "pt"), html)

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
        self.assertIn(translate("type.synced_model", "pt"), html)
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
        self.assertIn(translate("models.inherited", "pt"), html)

    def test_orphan_model_claims_no_unmeasured_health(self):
        self.assertEqual(self._model_record().health_status, "not_checked")

    def test_a_large_catalog_is_paginated_by_ten(self):
        """Pagination replaced the fixed cut at 150 rows.

        Truncating in silence lied about the size of the catalog, and truncating with a
        notice ("showing 150 of 550") left the other 400 rows unreachable. Ten per page
        shows less and hides nothing.
        """
        many = [self._model_record(id=f"m-{i}") for i in range(25)]
        html = render.render_models_table(many, "pt")
        self.assertIn("model-detail-9", html)
        self.assertNotIn("model-detail-10", html)
        self.assertIn("page_models=2", html, "the bar leads to the next page")

    def test_last_catalog_page_holds_the_rest(self):
        many = [self._model_record(id=f"m-{i}") for i in range(25)]
        html = render.render_models_table(many, "pt", query={"page_models": ["3"]})
        self.assertIn("model-detail-4", html)
        self.assertNotIn("model-detail-5", html)


class NothingSecretOnScreen(unittest.TestCase):
    """Virtual key material does not leave the database -- not even by mistake."""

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
            "VALUES ('k1', 'bridge', 'sk-whole-secret-must-not-leak', 'sk-whole-', "
            "'hash-not-either', '2026-09-13T20:21:08.112Z', '[\"self:usage\"]')"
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
        for secret in ("sk-whole-secret-must-not-leak", "sk-whole-", "hash-not-either"):
            self.assertNotIn(secret, raw)
        self.assertEqual(keys[0]["name"], "bridge")

    def test_rendered_page_does_not_contain_the_token(self):
        keys = [VirtualKeyRecord.from_row(k) for k in get_all_api_keys(self.db_path)]
        html = page(keys=keys, lang="pt")
        for secret in ("sk-whole-secret-must-not-leak", "sk-whole-", "hash-not-either"):
            self.assertNotIn(secret, html)
        self.assertIn("bridge", html)

    def test_catalog_comes_from_key_value_with_provider_and_connection(self):
        models = get_all_registered_models(self.db_path)
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["id"], "gemini-2.5-pro")
        self.assertEqual(models[0]["provider"], "gemini")
        self.assertEqual(models[0]["connectionId"], "conn-1")


class OldSchemaDoesNotBreakTheDashboard(unittest.TestCase):
    """An install without the new tables shows the empty card, not an error."""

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
