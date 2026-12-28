"""The gateway variants page has to exist, be linked and agree with the code.

Someone who arrives with a fork or a rewrite of the gateway has one question:
does it work, and what do I set? The answer lives in
`docs/wiki/Gateway-Variants.md` and its translations. If the page disappears,
drops out of the index, loses the row of a measured variant, stops naming a
gateway that the code's refusal names, or lists the places of the encryption key
in an order the code does not follow, nothing else breaks -- and the reader is
left without it, or with the wrong order in hand.
"""

import os
import re
import sqlite3
import tempfile
import unittest.mock

from omni_rtksync.gateway import (
    GATEWAY_SECRET_FILES,
    JSON_STATE_FILES,
    SOURCE_ENVIRONMENT,
    db_is_usable,
    encryption_key,
)
from omni_rtksync.identity import GATEWAY_NAME

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(ROOT, "docs", "wiki")
PAGE = "Gateway-Variants.md"
# The Portuguese page is required. Any other translation is checked once it exists.
REQUIRED_TRANSLATION = "Gateway-Variants-pt-BR.md"

# One row of the compatibility table per measured variant. The marker identifies
# the variant in the first column and is written the same way in every language.
VARIANTS = {
    "the original gateway": GATEWAY_NAME,
    "Rust rewrite with the same database": "heterion-router",
    "Go rewrite": "gomniroute",
    "Rust rewrite with JSON state": "omniroute-rust",
}

# What each refusal names: the expected gateway, the project refused by name and
# the two kinds of storage. Read from the messages, never repeated here.
NAMES_IN_REFUSALS = (
    r"the ([\w-]+) schema",
    r"Projects like ([\w-]+)",
    r"state in ([A-Z]+) files\b",
    r"has no ([\w-]+\.sqlite)",
    r"([A-Z]\w+) database",
)


def read(name: str) -> str:
    with open(os.path.join(WIKI, name), encoding="utf-8") as f:
        return f.read()


def pages() -> dict:
    """The English page and every translation of it, by file name."""
    stem = PAGE[: -len(".md")]
    names = sorted(n for n in os.listdir(WIKI) if n.startswith(stem + "-") and n.endswith(".md"))
    assert REQUIRED_TRANSLATION in names, f"missing docs/wiki/{REQUIRED_TRANSLATION}"
    return {name: read(name) for name in [PAGE, *names]}


def first_table(text: str) -> list:
    """The first cell of every row of the first table: the compatibility one."""
    cells = []
    for line in text.splitlines():
        if line.startswith("|"):
            if not line.startswith("| :---"):
                cells.append(line.split("|")[1])
        elif cells:
            break
    return cells


def numbered_items(text: str) -> list:
    return [line for line in text.splitlines() if re.match(r"\d+\. ", line)]


def refusals_of_the_code() -> list:
    """The reasons `db_is_usable` returns, provoked in a temporary folder."""
    reasons = []
    with tempfile.TemporaryDirectory() as folder:
        # Same file and table name, another schema: an integer `id`.
        other_schema = os.path.join(folder, "other-schema.sqlite")
        conn = sqlite3.connect(other_schema)
        conn.execute("CREATE TABLE provider_connections (id INTEGER PRIMARY KEY)")
        conn.commit()
        conn.close()
        reasons.append(db_is_usable(other_schema))

        # State in JSON files, and no database.
        json_state = os.path.join(folder, "json-state")
        os.mkdir(json_state)
        with open(os.path.join(json_state, JSON_STATE_FILES[0]), "w", encoding="utf-8") as f:
            f.write("{}")
        reasons.append(db_is_usable(os.path.join(json_state, "database.sqlite")))

        # An empty folder.
        empty = os.path.join(folder, "empty")
        os.mkdir(empty)
        reasons.append(db_is_usable(os.path.join(empty, "database.sqlite")))

        # A file that is not a database.
        not_a_database = os.path.join(folder, "text.sqlite")
        with open(not_a_database, "w", encoding="utf-8") as f:
            f.write("this is not a database\n" * 64)
        reasons.append(db_is_usable(not_a_database))

    assert not any(ok for ok, _ in reasons), "an unusable database was accepted"
    return [reason for _, reason in reasons]


def refusals_as_the_page_quotes_them() -> list:
    """Every refusal of `db_is_usable`, with the path replaced by the page's placeholder.

    The page quotes the sentences letter for letter, with `<DB_PATH>`, `<folder>`,
    `<column>`, `<uid>` and `<owner>` in place of what changes between installations.
    What the code returns in parentheses after "is not a SQLite database" is SQLite's
    own text, and the page shortens it to `(...)`.
    """
    quoted = []
    with tempfile.TemporaryDirectory() as folder:
        database = os.path.join(folder, "storage.sqlite")

        def refusal() -> str:
            accepted, reason = db_is_usable(database)
            assert not accepted, "an unusable database was accepted"
            return reason.replace(database, "<DB_PATH>").replace(folder, "<folder>")

        def create(columns: str) -> None:
            if os.path.exists(database):
                os.remove(database)
            conn = sqlite3.connect(database)
            conn.execute(f"CREATE TABLE {columns}")
            conn.commit()
            conn.close()

        quoted.append(refusal())  # no file, and no JSON state beside it

        state = os.path.join(folder, "dashboard-auth.json")
        with open(state, "w", encoding="utf-8") as f:
            f.write("{}")
        quoted.append(refusal())  # JSON state, and no database
        os.remove(state)

        create("provider_connections (id INTEGER PRIMARY KEY)")
        quoted.append(refusal())  # the gomniroute schema

        create("other_table (id TEXT)")
        quoted.append(re.search(r": (the [\w.]+ table is missing)\. ", refusal()).group(1))

        create("provider_connections (id TEXT PRIMARY KEY)")
        missing = re.search(r": (the [\w.]+) column is missing\. ", refusal()).group(1)
        quoted.append(missing.rsplit(".", 1)[0] + ".<column> column is missing")

        with unittest.mock.patch("omni_rtksync.gateway.os.access", return_value=False):
            unreadable = refusal()
        uid = os.getuid()
        quoted.append(
            unreadable.replace(f"with uid {uid} and", "with uid <uid> and").replace(f"to uid {uid}.", "to uid <owner>.")
        )

        os.remove(database)
        with open(database, "w", encoding="utf-8") as f:
            f.write("this is not a database\n" * 64)
        quoted.append(refusal().split("(", 1)[0] + "(...)")

        # Where the key came from: the same log line, with the example's folder.
        for name in GATEWAY_SECRET_FILES:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write("STORAGE_ENCRYPTION_KEY=fake-value\n")
            with unittest.mock.patch.dict(os.environ, {"STORAGE_ENCRYPTION_KEY": ""}):
                quoted.append("source = " + encryption_key(database)[1].replace(folder, "/app/data"))
            os.remove(os.path.join(folder, name))
    return quoted


def key_order_in_the_code() -> list:
    """The places the encryption key is read from, in the order `encryption_key` follows.

    The order is measured: every place starts filled (with fake values) and the
    winner of each round is removed before the next one.
    """
    variable = re.search(r"\((\w+)\)", SOURCE_ENVIRONMENT).group(1)
    order = []
    with tempfile.TemporaryDirectory() as folder:
        database = os.path.join(folder, "database.sqlite")
        for name in GATEWAY_SECRET_FILES:
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(f"{variable}=fake-value-of-{name}\n")

        with unittest.mock.patch.dict(os.environ, {variable: "fake-value-of-the-environment"}):
            assert encryption_key(database)[1] == SOURCE_ENVIRONMENT, "the environment did not win over the files"
        order.append(variable)

        remaining = list(GATEWAY_SECRET_FILES)
        with unittest.mock.patch.dict(os.environ, {variable: ""}):
            while remaining:
                source = encryption_key(database)[1]
                winner = next(name for name in remaining if source.startswith(name + " ("))
                order.append(winner)
                remaining.remove(winner)
                os.remove(os.path.join(folder, winner))
    return order


def quoted_place(item: str, order: list):
    """Which of the key's places a numbered list item names, if any."""
    files = [name for name in order[1:] if f"`{name}`" in item]
    if files:
        return files[0]
    return order[0] if order[0] in item else None


class TestDocumentedVariants(unittest.TestCase):
    def test_the_page_exists_and_the_indexes_link_to_it(self):
        self.assertTrue(os.path.isfile(os.path.join(WIKI, PAGE)), f"missing docs/wiki/{PAGE}")
        for index in ("_Sidebar.md", "Home.md"):
            self.assertIn(f"({PAGE})", read(index), f"{index} does not link {PAGE}")
        for name in pages():
            self.assertIn(f"({name})", read("_Sidebar.md") + read(PAGE), f"nothing links {name}")

    def test_every_measured_variant_has_a_table_row_in_every_language(self):
        for name, text in pages().items():
            columns = first_table(text)
            for variant, marker in VARIANTS.items():
                self.assertTrue(
                    any(marker in cell for cell in columns),
                    f"{name} has no compatibility table row for the variant: {variant}",
                )

    def test_every_gateway_and_store_the_refusals_name_is_on_the_page(self):
        reasons = refusals_of_the_code()
        names = set()
        for pattern in NAMES_IN_REFUSALS:
            found = {name for reason in reasons for name in re.findall(pattern, reason)}
            self.assertTrue(found, f"no refusal of the code matches: {pattern}")
            names |= found
        self.assertIn(GATEWAY_NAME, names, "the schema refusal does not name the expected gateway")
        for name, text in pages().items():
            for word in sorted(names):
                self.assertIn(word, text, f"{name} does not quote what the refusal names: {word}")

    def test_the_messages_the_page_quotes_are_the_ones_the_code_gives(self):
        """A quote that is no longer the code's sentence sends the reader after nothing."""
        quoted = refusals_as_the_page_quotes_them()
        self.assertEqual(len(quoted), 9)
        for name, text in pages().items():
            for sentence in quoted:
                self.assertIn(sentence, text, f"{name} does not quote, letter for letter, what the code says")

    def test_the_encryption_key_places_are_listed_in_the_order_the_code_reads_them(self):
        order = key_order_in_the_code()
        self.assertEqual(len(order), 3, f"the code reads the key from {len(order)} places, not three")
        for name, text in pages().items():
            quoted = [quoted_place(item, order) for item in numbered_items(text)]
            self.assertEqual(
                [place for place in quoted if place],
                order,
                f"{name}: the numbered list of the encryption key does not follow the code's order",
            )

    def test_the_key_guidance_names_every_file_and_the_page_quotes_it(self):
        """The refusal over the key names both files, and the page quotes them as written."""
        from omni_rtksync.cli import KEY_GUIDANCE

        # ".env" is inside "server.env": the longer name goes out before the other is searched.
        rest = KEY_GUIDANCE
        for file_name in sorted(GATEWAY_SECRET_FILES, key=len, reverse=True):
            self.assertIn(file_name, rest, "the guidance does not name a file the key is read from")
            rest = rest.replace(file_name, "", 1)

        excerpt = re.search(r"copy the value from (.+?\));", KEY_GUIDANCE).group(1)
        for name, text in pages().items():
            self.assertIn(f"(`{excerpt}`)", text, f"{name} does not quote the files as the message writes them")


if __name__ == "__main__":
    unittest.main()
