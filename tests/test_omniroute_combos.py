"""The steps of an OmniRoute combo are in the JSON of the `data` column.

Measured against OmniRoute 3.8.56: the `combos` table has no `models` column, and
`--status` showed "rtkval-fake-combo (0 models)" for a combo with two steps. The
row below is the one the gateway wrote in the live test.
"""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from omni_rtksync.cli import print_status
from omni_rtksync.config import Settings
from omni_rtksync.gateway import get_all_combos

# src/lib/db/migrations/001_initial_schema.sql, plus the columns that came later.
TABLE_DDL = (
    "CREATE TABLE combos (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, data TEXT NOT NULL, "
    "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, sort_order INTEGER, "
    "context_cache_protection INTEGER DEFAULT 0)"
)
MEASURED_ROW = {
    "name": "rtkval-fake-combo",
    "models": [
        {"id": "rtkval-fake-combo-model-1-openai-gpt-4o-mini", "kind": "model",
         "model": "openai/gpt-4o-mini", "providerId": "openai", "weight": 0},
        {"id": "rtkval-fake-combo-model-2-claude-claude-sonnet-4-5", "kind": "model",
         "model": "claude/claude-sonnet-4-5", "providerId": "claude", "weight": 0},
    ],
    "strategy": "priority",
    "id": "c4ec074a-3982-47c5-beb3-f0f020917094",
    "config": {},
    "isHidden": False,
}


class CombosInDataJson(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "storage.sqlite")
        conn = sqlite3.connect(self.db)
        conn.execute(
            "CREATE TABLE provider_connections (id TEXT PRIMARY KEY, provider TEXT NOT NULL, name TEXT, "
            "access_token TEXT, refresh_token TEXT, expires_at TEXT, test_status TEXT, updated_at TEXT)"
        )
        conn.execute(TABLE_DDL)
        conn.commit()
        conn.close()

    def save_row(self, name, data):
        conn = sqlite3.connect(self.db)
        conn.execute(
            "INSERT INTO combos (id, name, data, created_at, updated_at, sort_order) VALUES (?, ?, ?, ?, ?, 1)",
            (f"id-{name}", name, data if isinstance(data, str) else json.dumps(data),
             "2026-12-25T17:00:00.000Z", "2026-12-25T17:00:00.000Z"),
        )
        conn.commit()
        conn.close()

    def models(self, name):
        return next(c for c in get_all_combos(self.db) if c["name"] == name)["models"]

    def test_the_measured_row_lists_its_two_models(self):
        self.save_row("rtkval-fake-combo", MEASURED_ROW)
        self.assertEqual(self.models("rtkval-fake-combo"), ["openai/gpt-4o-mini", "claude/claude-sonnet-4-5"])

    def test_status_counts_the_models_of_the_measured_row(self):
        self.save_row("rtkval-fake-combo", MEASURED_ROW)
        output = io.StringIO()
        with patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": ""}), contextlib.redirect_stdout(output):
            print_status(Settings(db_path=self.db))
        self.assertIn("rtkval-fake-combo (2 modelos)", output.getvalue())

    def test_each_kind_of_step_becomes_one_string(self):
        self.save_row("misto", {"name": "misto", "models": [
            {"id": "a", "kind": "model", "model": "openai/gpt-4o-mini", "providerId": "openai", "weight": 0},
            {"id": "b", "kind": "combo-ref", "comboName": "outro-combo", "weight": 0},
            {"id": "c", "kind": "provider-wildcard", "providerId": "groq", "weight": 0},
            {"id": "d", "kind": "provider-wildcard", "providerId": "openai", "modelPattern": "gpt-4*", "weight": 0},
            "claude/claude-sonnet-4-5",
        ]})
        self.assertEqual(
            self.models("misto"),
            ["openai/gpt-4o-mini", "outro-combo", "groq/*", "openai/gpt-4*", "claude/claude-sonnet-4-5"],
        )

    def test_a_step_that_names_nothing_is_left_out_and_the_rest_stays(self):
        self.save_row("torto", {"name": "torto", "models": [
            None, 7, {}, {"id": "x", "kind": "model", "model": ""}, {"id": "y", "kind": "model", "model": 3},
            {"id": "z", "kind": "model", "model": "openai/gpt-4o-mini"},
        ]})
        self.assertEqual(self.models("torto"), ["openai/gpt-4o-mini"])

    def test_unreadable_data_is_an_empty_combo_and_the_others_are_read(self):
        self.save_row("quebrado", "{isto não é JSON")
        self.save_row("lista", "[1, 2]")
        self.save_row("sem-passos", {"name": "sem-passos", "models": "openai/gpt-4o-mini"})
        self.save_row("rtkval-fake-combo", MEASURED_ROW)
        self.assertEqual(self.models("quebrado"), [])
        self.assertEqual(self.models("lista"), [])
        self.assertEqual(self.models("sem-passos"), [])
        self.assertEqual(len(self.models("rtkval-fake-combo")), 2)


class LayoutWithModelsColumn(unittest.TestCase):
    """The format the reader already understood still works."""

    def test_a_models_column_is_still_read_as_before(self):
        with tempfile.TemporaryDirectory() as folder:
            db = os.path.join(folder, "storage.sqlite")
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE combos (id TEXT PRIMARY KEY, name TEXT, kind TEXT, models TEXT)")
            conn.execute("INSERT INTO combos VALUES ('1', 'antigo', 'fallback', '[\"a\", \"b\", \"c\"]')")
            conn.commit()
            conn.close()
            self.assertEqual(
                get_all_combos(db), [{"id": "1", "name": "antigo", "kind": "fallback", "models": ["a", "b", "c"]}]
            )


if __name__ == "__main__":
    unittest.main()
