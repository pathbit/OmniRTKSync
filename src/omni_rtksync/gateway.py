"""Domain: everything this synchronizer knows about the gateway it connects to.

This is the ONLY module of the package where divergence among the three siblings
is legitimate and stays. Dashboard, render, session, SSO and i18n are the same
text in all three; what changes is what exists behind this file — here a SQLite
on the gateway's disk, in one sibling a proxy with an HTTP API and Postgres.

It brings together what used to live in three separate modules (`database.py`,
`discovery.py` and `providers.py`). Separate, they were three file names the
siblings did not have, and as long as the names differed no test could assert
that the rest was the same.

Why a database and not an API: this gateway keeps connections, keys and catalog
in its own SQLite, and publishes no administrative API to write them. The
dashboard reads the file directly and only writes to a column that the installed
schema has.
"""

import base64
import functools
import hashlib
import http.client
import json
import os
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .credential_check import (
    DEFAULT_TIMEOUT_SECONDS,
    STATE_INVALID,
    STATE_RATE_LIMITED,
    STATE_UNREACHABLE,
    STATE_VALID,
    check_connection,
    close_http_error,
)
from .config import CONTAINER_GEMINI_DIR
from .identity import GATEWAY_NAME, PRODUCT_NAME
from .models import ConnectionRecord, parse_instant
from .normalizer import ttl_seconds

# ---------------------------------------------------------------------------
# Encrypted storage of the gateway (enc:v1)
#
# The gateway encrypts credentials at rest with AES-256-GCM. Format (measured in
# the server bundle):
#
#     enc:v1:<iv_hex>:<ciphertext_hex>:<auth_tag_hex>
#
# Key derivation (exact line of the bundle: scryptSync(key, context, 32)):
#
#     key32 = scrypt(password=STORAGE_ENCRYPTION_KEY,
#                    salt="omniroute-field-encryption-v1",
#                    n=16384, r=8, p=1, dklen=32)
#
# The salt is the static CONTEXT above -- the sha256 of the key only shows up in
# the legacy migration path, not in the current format. The key arrives through
# an environment variable and never goes to a log: failures return None or the
# original value, with no detail of the material.
#
# It lives here, and not in its own module, because the format and the gateway
# name are exactly what this file exists to concentrate.
# ---------------------------------------------------------------------------

ENC_PREFIX = "enc:v1:"
ENC_CONTEXT_SALT = b"omniroute-field-encryption-v1"


def _aes():
    """pycryptodome's AES, imported at the point of use; None when absent.

    Importing at the top would break collection in any environment that runs the
    package from source without installing the dependencies. Without the library
    the module behaves as it did before this change: the encrypted value stays
    intact and the dashboard treats it as "cannot be checked from here".
    """

    try:
        from Crypto.Cipher import AES
    except ImportError:
        return None
    return AES


# scrypt is expensive on purpose (measured: 12.5 s to decrypt 50 connections,
# one derivation per field). The derived key depends only on (key, salt), so it
# stays in memory: the process already holds the key itself in the environment.
@functools.lru_cache(maxsize=8)
def _derive_key(secret: str, salt: bytes = ENC_CONTEXT_SALT) -> bytes:
    return hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )


# Files where the gateway persists the secrets it generates itself on first
# boot, in the database folder (mode 0600). When STORAGE_ENCRYPTION_KEY reaches
# the gateway empty, the key that encrypts the database exists ONLY in one of
# them: `server.env` in the original gateway, `.env` in heterion-router
# (measured on version 0.1.0).
GATEWAY_SECRET_FILES = ("server.env", ".env")

SOURCE_ENVIRONMENT = "environment (STORAGE_ENCRYPTION_KEY)"
SOURCE_NONE = "none"


def _value_from_file(raw: str) -> str:
    """The value as the gateway reads it: without the quotes and the end-of-line comment."""
    value = raw.strip()
    if value.startswith("#"):
        return ""
    quoted = re.match(r"""^(['"])(.*)\1\s*(?:#.*)?$""", value)
    if quoted:
        return quoted.group(2)
    return re.split(r"\s#", value, maxsplit=1)[0].strip()


def encryption_key(db_path: Optional[str] = None) -> Tuple[str, str]:
    """Encryption key in use and where it came from: `(value, source)`.

    The environment wins when set. When empty, the line
    `STORAGE_ENCRYPTION_KEY=<value>` of the secrets file the gateway writes next to
    the database applies. The source is text for the log; the value never goes to a
    log.

    A `export NAME=` line, which the gateway does not read, only counts when no
    file has a plain one.
    """
    secret_from_env = os.environ.get("STORAGE_ENCRYPTION_KEY", "")
    if secret_from_env.strip():
        return secret_from_env, SOURCE_ENVIRONMENT
    if not db_path:
        return "", SOURCE_NONE
    folder = os.path.dirname(os.path.abspath(db_path))
    unreadable = ""
    from_export_line: Optional[Tuple[str, str]] = None
    for file_name in GATEWAY_SECRET_FILES:
        path = os.path.join(folder, file_name)
        try:
            # utf-8-sig: an editor that writes a BOM must not hide the first line.
            with open(path, "r", encoding="utf-8-sig") as file_path:
                rows = file_path.read().splitlines()
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as error:
            reason = getattr(error, "strerror", None) or type(error).__name__
            unreadable = unreadable or f"{path} exists but could not be read: {reason}"
            continue
        # A repeated line wins as it does in the gateway: the last one, even when empty.
        plain_value = exported_value = ""
        for row in rows:
            name, separator, value = row.strip().partition("=")
            name = name.strip()
            plain_name = re.sub(r"^export\s+", "", name)
            if not separator or plain_name != "STORAGE_ENCRYPTION_KEY":
                continue
            if name == plain_name:
                plain_value = _value_from_file(value)
            else:
                exported_value = _value_from_file(value)
        origin = f"{file_name} ({path})"
        if plain_value:
            return plain_value, origin
        if exported_value:
            from_export_line = from_export_line or (exported_value, origin)
    if from_export_line:
        return from_export_line
    return "", f"{SOURCE_NONE} ({unreadable})" if unreadable else SOURCE_NONE


def is_encrypted(value: object) -> bool:
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def decrypt(value: str, *, secret: str | None = None) -> str | None:
    """Decrypts an `enc:v1:` value; None when it cannot (never raises).

    Values outside the format pass through intact (passthrough), as the gateway
    itself does when the key is missing.
    """

    if not is_encrypted(value):
        return value
    secret = secret if secret is not None else os.environ.get("STORAGE_ENCRYPTION_KEY", "")
    if not secret:
        return None
    parts = value[len(ENC_PREFIX) :].split(":")
    if len(parts) != 3:
        return None
    aes = _aes()
    if aes is None:
        return None
    iv_hex, ciphertext_hex, tag_hex = parts
    try:
        iv = bytes.fromhex(iv_hex)
        ciphertext = bytes.fromhex(ciphertext_hex)
        tag = bytes.fromhex(tag_hex)
        cipher = aes.new(_derive_key(secret), aes.MODE_GCM, nonce=iv)
        plaintext = cipher.decrypt(ciphertext)
        cipher.verify(tag)
        return plaintext.decode("utf-8")
    except (ValueError, TypeError, UnicodeDecodeError):
        return None


def decrypt_if_needed(value: str, *, secret: str | None = None) -> str:
    """Shortcut: decrypts when encrypted; returns the original when unreadable."""

    result = decrypt(value, secret=secret)
    return result if result is not None else value


def encrypt(value: str, *, secret: str | None = None) -> str:
    """Encrypts in the `enc:v1:` format; without a key, returns the original (passthrough)."""

    if not value or is_encrypted(value):
        return value
    secret = secret if secret is not None else os.environ.get("STORAGE_ENCRYPTION_KEY", "")
    if not secret:
        return value
    aes = _aes()
    if aes is None:
        return value
    iv = secrets.token_bytes(16)
    cipher = aes.new(_derive_key(secret), aes.MODE_GCM, nonce=iv)
    ciphertext, tag = cipher.encrypt_and_digest(value.encode("utf-8"))
    return f"{ENC_PREFIX}{iv.hex()}:{ciphertext.hex()}:{tag.hex()}"


def _credentials_can_be_replaced(*stored_values: object, secret: str | None = None) -> bool:
    return all(
        not is_encrypted(value) or decrypt(value, secret=secret) is not None
        for value in stored_values
    )


def _key_contradicted_by_db(cursor: Any, tbl: str, cols: Any, secret: str) -> bool:
    """True when the database has encrypted credentials and the key in use decrypts NONE.

    It is the only proof available when the row to be rewritten is in plain text: if
    the gateway encrypts (there is `enc:v1:` in the table) and the key in use opens
    nothing of what it encrypted, it is not the gateway's key -- and whatever was
    written with it (or in plain text, with no key at all) the gateway would not
    read like the rest. With no encrypted value in the table there is nothing to
    disprove: it is a legacy database, which accepts plain text.
    """
    columns = [name for name in ("access_token", "refresh_token", "api_key") if name in cols]
    has_encrypted = False
    for row in cursor.execute(f"SELECT {', '.join(columns)} FROM {tbl}").fetchall():
        for value in row:
            if is_encrypted(value):
                if decrypt(value, secret=secret) is not None:
                    return False
                has_encrypted = True
    return has_encrypted


# ---------------------------------------------------------------------------
# Gateway database: safe reading and mutation of SQLite
# ---------------------------------------------------------------------------

def _db_uri(db_path: str, mode: str) -> str:
    """SQLite URI with an explicit mode (`ro` or `rw`): neither one creates the file."""
    return "file:" + urllib.parse.quote(os.path.abspath(db_path)) + f"?mode={mode}"


def get_db_connection(db_path: str) -> sqlite3.Connection:
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Gateway SQLite database not found at: {db_path}")
    # `sqlite3.connect(path)` creates an empty file when it does not exist. If the
    # file disappears between the check above and this line, `rw` mode fails instead
    # of leaving an empty storage.sqlite in the gateway volume.
    conn = sqlite3.connect(_db_uri(db_path, "rw"), uri=True, timeout=15.0)
    conn.row_factory = sqlite3.Row
    return conn


# Columns of provider_connections that this module uses WITHOUT first checking
# they exist: `id` and `provider` on read (get_all_connections); `expires_at`
# and `updated_at` in normalize_expiry_format; `access_token`, `refresh_token`,
# `expires_at`, `test_status` and `updated_at` in update_connection. The others
# (provider_specific_data, last_tested, rate_limited_until...) are only written
# after a PRAGMA table_info, so their absence breaks nothing.
REQUIRED_COLUMNS = (
    "id",
    "provider",
    "access_token",
    "refresh_token",
    "expires_at",
    "test_status",
    "updated_at",
)

# State files of the Rust rewrite of the gateway (omniroute-rust). It has no
# SQLite: the state is JSON snapshots in the data folder, rewritten whole from
# memory. None of these names is written by this dashboard.
JSON_STATE_FILES = (
    "provider-connections.json",
    "api-keys.json",
    "combos.json",
    "quotas.json",
    "dashboard-auth.json",
    "provider-credentials.json",
    "model-catalog.json",
)


def _json_state_file(db_path: str) -> List[str]:
    """JSON state files present in the database folder (only looks, does not open)."""
    folder = os.path.dirname(os.path.abspath(db_path))
    return [name for name in JSON_STATE_FILES if os.path.isfile(os.path.join(folder, name))]


def db_not_created_yet(db_path: str) -> bool:
    """True only in the normal state of a freshly started stack: no file yet.

    An unreadable folder and a gateway that keeps its state in JSON are not
    waiting: they are refusals, and `db_is_usable` is what explains them.
    """
    try:
        os.stat(db_path)
    except FileNotFoundError:
        return not _json_state_file(db_path)
    except OSError:
        return False
    return False


def db_is_writable(db_path: str) -> bool:
    """Whether this process can read AND write the database: without it no cycle completes.

    It is the ``/healthz`` question. A readable but not writable database (the case
    of ``user:`` different from the gateway's uid) lists connections in ``--status``
    and fails on every write; saying "healthy" there hid the defect.
    """
    return os.access(db_path, os.R_OK | os.W_OK)


def db_is_usable(db_path: str) -> Tuple[bool, str]:
    """Says whether the file at `db_path` is a database this synchronizer can read and write.

    Returns `(True, "")` or `(False, reason)`. NEVER creates or modifies anything:
    the file is opened read-only and only the schema is queried. The reason is a
    full sentence, ready for the log, and never carries a credential.

    It exists because the name `storage.sqlite` and the table `provider_connections`
    are not exclusive to this gateway: gomniroute (Go) uses both with `id INTEGER`
    and `expires_at` in seconds, and a cycle against it rewrote numeric columns with
    ISO text. When in doubt, do not write.
    """
    folder = os.path.dirname(os.path.abspath(db_path))
    try:
        owner = os.stat(db_path).st_uid
    except FileNotFoundError:
        json_state = _json_state_file(db_path)
        if json_state:
            return False, (
                f"This gateway keeps its state in JSON files ({', '.join(json_state)} in {folder}) "
                f"and has no storage.sqlite: {PRODUCT_NAME} does not work with it."
            )
        return False, f"Gateway SQLite database not found at: {db_path}."
    except OSError as error:
        try:
            folder_owner = str(os.stat(folder).st_uid)
        except OSError:
            folder_owner = "unknown"
        return False, (
            f"No permission to access {db_path}: this process runs with uid {os.getuid()} "
            f"and the folder {folder} belongs to uid {folder_owner} ({error.strerror or error})."
        )

    if not os.access(db_path, os.R_OK):
        return False, (
            f"No permission to read {db_path}: this process runs with uid {os.getuid()} "
            f"and the file belongs to uid {owner}."
        )

    # Read-only, and without leaving a trace: on a WAL database that nobody has
    # open, even a reader makes SQLite create `-shm` and `-wal` next to it. Without
    # `-wal` on disk there is nothing outside the main file to read, and
    # `immutable=1` reads only that file, creating none. With `-wal` present (the
    # gateway is up) both already exist and an ordinary read makes use of them.
    uri = _db_uri(db_path, "ro")
    if not os.path.exists(db_path + "-wal"):
        uri += "&immutable=1"
    conn = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=15.0)
        columns = {
            row[1]: str(row[2] or "")
            for row in conn.execute("PRAGMA table_info(provider_connections)")
        }
    except sqlite3.Error as error:
        if "not a database" in str(error):
            return False, f"{db_path} is not a SQLite database ({error})."
        return False, f"Could not open {db_path} as a SQLite database: {error}."
    finally:
        if conn is not None:
            conn.close()

    defect = ""
    if not columns:
        defect = "the provider_connections table is missing"
    for name in REQUIRED_COLUMNS if columns else ():
        if name not in columns:
            defect = f"the provider_connections.{name} column is missing"
            break
        # The gateway writes the UUID as text. `id INTEGER` is the mark of another
        # project with the same table name.
        kind = columns[name].upper()
        if name == "id" and ("INT" in kind or not any(t in kind for t in ("CHAR", "CLOB", "TEXT"))):
            defect = (
                f"the provider_connections.id column is {columns[name] or 'untyped'} "
                "and should be TEXT"
            )
            break
    if defect:
        return False, (
            f"{db_path} does not have the {GATEWAY_NAME} schema: {defect}. "
            "Projects like gomniroute use the same file name with another schema "
            "and are not supported."
        )
    return True, ""


# `/healthz` answers without a session: the answer stays valid for a few
# seconds, so that repeating it does not open SQLite on every request.
READINESS_TTL_SECONDS = 5.0
_readiness: Dict[str, Tuple[float, bool]] = {}


def db_is_ready(db_path: str) -> bool:
    """Whether the database is this gateway's and is writable, with the answer cached briefly."""
    now = time.monotonic()
    cached = _readiness.get(db_path)
    if cached is None or now - cached[0] >= READINESS_TTL_SECONDS:
        ready = bool(db_path) and db_is_usable(db_path)[0] and db_is_writable(db_path)
        cached = _readiness[db_path] = (now, ready)
    return cached[1]


def detect_connection_table(conn: sqlite3.Connection) -> str:
    """Detects whether the gateway uses table provider_connections or providerConnections."""
    c = conn.cursor()
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('provider_connections', 'providerConnections')")
    row = c.fetchone()
    if row:
        return row[0]
    return "provider_connections"


def _decode_json(value: Any) -> Optional[Dict[str, Any]]:
    """Reads a JSON column, tolerating empty text, NULL and an already decoded dictionary."""
    if isinstance(value, dict):
        return value
    if not value:
        return None
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _json_is_replaceable(value: Any) -> bool:
    """Whether a JSON column can be rewritten without losing what the gateway put there.

    Empty, NULL or a JSON object: it can. Anything else (text that is not JSON, a
    list, a format this version does not know) stays as it is -- rewriting would
    replace with `{...}` a content that was not read.
    """
    return not value or _decode_json(value) is not None


def _attach_egress(conn: sqlite3.Connection, connections: List[Dict[str, Any]]) -> None:
    """Resolves, per connection, which network egress the gateway would use.

    The binding lives in ``proxy_assignments`` with ``scope='account'`` and
    ``scope_id`` equal to the connection id; the proxy itself is in
    ``proxy_registry``. All in a single query, and silent when the install is too
    old to have those tables.

    Read-only: nothing here writes to the database.
    """
    try:
        existing = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('proxy_assignments','proxy_registry')"
            )
        }
        if {"proxy_assignments", "proxy_registry"} - existing:
            return

        bindings: Dict[str, str] = {}
        for row in conn.execute(
            "SELECT a.scope_id, COALESCE(NULLIF(r.name,''), r.host || ':' || r.port) AS egress "
            "FROM proxy_assignments a JOIN proxy_registry r ON r.id = a.proxy_id "
            "WHERE a.scope = 'account' AND a.scope_id IS NOT NULL "
            "ORDER BY a.position ASC"
        ):
            # position ASC and the first one wins: it is the egress that rotation delivers
            # when the scope has a single bound proxy.
            bindings.setdefault(str(row[0]), str(row[1]))

        for c in connections:
            egress = bindings.get(c["id"])
            if egress:
                c["egressProxy"] = egress
    except sqlite3.Error:
        # Older schema or database in use by another process: the egress column simply
        # does not show up, without bringing down the whole listing.
        return


def get_all_connections(db_path: str) -> List[Dict[str, Any]]:
    """Loads all connections registered in the gateway."""
    conn = get_db_connection(db_path)
    # Environment or, when it is empty, the gateway's server.env next to the database.
    key, _ = encryption_key(db_path)
    try:
        tbl = detect_connection_table(conn)
        cursor = conn.cursor()
        cursor.execute(f"SELECT * FROM {tbl}")
        rows = cursor.fetchall()
        result = []
        for r in rows:
            keys = r.keys()
            item = dict(r)

            # Normalization of relational column names
            provider = item.get("provider", "")
            name = item.get("name") or item.get("display_name") or provider
            access_token = item.get("access_token") or item.get("accessToken")
            refresh_token = item.get("refresh_token") or item.get("refreshToken")
            api_key = item.get("api_key") or item.get("apiKey")
            expires_at = item.get("expires_at") or item.get("expiresAt")
            # No default: an empty column means "nobody tested", not "it is healthy". Making
            # up "active" on read made the value go back to the database at the end of the
            # cycle, and the synchronizer started claiming to the gateway a health it never
            # measured — the same defect as marking "invalid" what it could not read, only
            # in the opposite direction.
            test_status = item.get("test_status") or item.get("testStatus")

            # If there is a JSON 'data' field (the sibling gateway's format), merge the fields
            extra: Dict[str, Any] = {}
            if "data" in keys and isinstance(item["data"], str):
                try:
                    d = json.loads(item["data"])
                    access_token = access_token or d.get("accessToken")
                    refresh_token = refresh_token or d.get("refreshToken")
                    api_key = api_key or d.get("apiKey")
                    expires_at = expires_at or d.get("expiresAt")
                    test_status = test_status or d.get("testStatus")
                    if isinstance(d, dict):
                        extra = d
                except Exception:
                    pass

            # Credentials at rest are encrypted by the gateway (enc:v1). Reading decrypts
            # them with STORAGE_ENCRYPTION_KEY; what does not decrypt (no key, no library or
            # tampered with) comes back intact, and is still treated as "cannot be checked
            # from here". No path puts the material into a log.
            access_token = decrypt_if_needed(access_token, secret=key) if access_token else access_token
            refresh_token = decrypt_if_needed(refresh_token, secret=key) if refresh_token else refresh_token
            api_key = decrypt_if_needed(api_key, secret=key) if api_key else api_key

            # A row outside the format (a BLOB or number where the gateway writes text, an
            # empty provider) does not bring down the reading of the others: it comes out
            # with `defect` filled in and without the credential that is not text, and the
            # consumer decides -- the cycle skips it, --status shows it.
            defect = None
            if not isinstance(provider, str) or not provider.strip():
                defect = "provider empty or not text"
            for column, value in (
                ("access_token", access_token), ("refresh_token", refresh_token), ("api_key", api_key)
            ):
                if value is not None and not isinstance(value, str):
                    defect = f"{column} is {type(value).__name__}, not text"
            if defect:
                access_token, refresh_token, api_key = (
                    value if isinstance(value, str) else None for value in (access_token, refresh_token, api_key)
                )
            provider = provider if isinstance(provider, str) else ""
            name = str(name) if name not in (None, "") else provider

            # provider_specific_data is where the gateway keeps baseUrl and the like.
            specific = _decode_json(item.get("provider_specific_data")) or _decode_json(
                extra.get("providerSpecificData")
            )
            active = item.get("is_active")
            if active is None:
                active = extra.get("isActive", True)

            result.append({
                "id": str(item["id"]),
                "provider": provider,
                "name": name,
                "email": item.get("email"),
                "defect": defect,
                "accessToken": access_token,
                "refreshToken": refresh_token,
                "apiKey": api_key,
                "expiresAt": expires_at,
                "testStatus": test_status,
                "isOAuth": bool(access_token or refresh_token),
                "hasApiKey": bool(api_key),
                # An account the operator disabled in the gateway (is_active = 0). Without the
                # column, the gateway's own default applies: enabled.
                "isActive": str(active).strip().lower() not in ("0", "false"),
                # Health fields, projected one by one. The raw database row is NOT returned: it
                # carries access_token, refresh_token and api_key, and any consumer that
                # serialized it by mistake would publish all three at once.
                "providerSpecificData": specific,
                "baseUrl": (specific or {}).get("baseUrl") or (specific or {}).get("baseURL"),
                "discoveredModels": (specific or {}).get("discoveredModels")
                or extra.get("discoveredModels")
                or [],
                "credentialState": (specific or {}).get("credentialState")
                or extra.get("credentialState"),
                "lastTested": item.get("last_tested") or extra.get("lastTested"),
                # Refreshing and checking are different events. Without projecting this field,
                # "last refresh" on the dashboard fell back to the time of the last check, and a
                # token idle for days looked freshly refreshed on every cycle.
                "lastRefreshAt": (specific or {}).get("lastRefreshAt") or extra.get("lastRefreshAt"),
                "lastHealthCheckAt": item.get("last_health_check_at"),
                "rateLimitedUntil": item.get("rate_limited_until") or extra.get("rateLimitedUntil"),
                "lastError": item.get("last_error"),
                "lastErrorType": item.get("last_error_type"),
                # With the time of our own verdict, this says which of the two is newer.
                "lastErrorAt": item.get("last_error_at") or extra.get("lastErrorAt"),
                "credentialCheckedAt": (specific or {}).get("credentialCheckedAt")
                or extra.get("credentialCheckedAt"),
                "updatedAt": item.get("updated_at") or item.get("updatedAt"),
                # Network egress: the gateway's own per-connection switches.
                # The binding itself comes from proxy_assignments, resolved below.
                "proxyEnabled": bool(item.get("proxy_enabled")),
                "perKeyProxyEnabled": bool(item.get("per_key_proxy_enabled")),
                "egressProxy": None,
            })

        _attach_egress(conn, result)
        return result
    finally:
        conn.close()


def to_iso_utc(epoch_ms: int) -> str:
    """Converts epoch milliseconds to the UTC ISO-8601 the gateway writes natively."""
    return (
        datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# States in which the gateway parks the account on purpose
# (open-sse/utils/parkedStatus.ts, TERMINAL_TEST_STATUSES): routing and the
# sweep skip it until someone steps in. A refreshed token or a probe of ours
# does not prove that the reason is over.
TERMINAL_STATUSES = ("banned", "expired", "deactivated", "credits_exhausted")

# What the gateway also resets when it declares the account healthy itself after
# refreshing the token (src/lib/tokenHealthCheck.ts, getRefreshRecoveryUpdate).
# `rate_limited_until` and `backoff_level` are left out on purpose: refreshing
# proves that the credential is valid, not that the quota is back.
ERROR_FIELDS = ("last_error", "last_error_at", "last_error_type", "last_error_source", "error_code")


def _can_mark_active(row: Any, cols: Any) -> bool:
    """Whether writing `test_status = 'active'` leaves the gateway's decisions intact.

    It must not be written in a terminal state, nor while a rate-limit lock is
    still in force -- the same two cases in which the gateway itself, when
    refreshing a token, leaves the health state as it is.
    """
    from .normalizer import parse_expiry_to_ms

    if "test_status" in cols and str(row["test_status"] or "").strip().lower() in TERMINAL_STATUSES:
        return False
    if "rate_limited_until" in cols:
        disabled_attr = parse_expiry_to_ms(row["rate_limited_until"])
        if disabled_attr is not None and disabled_attr > int(time.time() * 1000):
            return False
    return True


def _error_after(row: Any, cols: Any, checked_at: Any) -> bool:
    """Whether the gateway recorded its error after our last verdict on this row."""
    if "last_error_at" not in cols:
        return False
    error, check = parse_instant(row["last_error_at"]), parse_instant(checked_at)
    return bool(error and (check is None or error > check))


def normalize_expiry_format(
    db_path: str, connection_id: str, expires_at_ms: int, *, read_value: Any = None
) -> bool:
    """Rewrites expires_at in ISO-8601 without touching the tokens.

    The format healing only happened together with a successful refresh. When the
    refresh fails -- revoked refresh token, missing client_id -- the numeric epoch
    stored as text stayed, and it is precisely what the gateway reads with
    `new Date(...)` and gets Invalid Date from, turning off its own preventive
    refresh. The format is healed either way.

    `read_value` is the raw value the cycle read. When given, the row is only
    rewritten if it still contains it: if the gateway refreshed the token in the
    meantime, its new expiry is not swapped for the old one in another format.
    """
    conn = get_db_connection(db_path)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    new_value = to_iso_utc(expires_at_ms)
    try:
        tbl = detect_connection_table(conn)
        cursor = conn.cursor()
        cols = {c[1] for c in cursor.execute(f"PRAGMA table_info({tbl})")}
        fields = ["expires_at = ?"]
        values: List[Any] = [new_value]
        if "token_expires_at" in cols:
            # The gateway prefers token_expires_at over expires_at. Only the format is
            # healed here: the column receives the same ISO when it is empty or holds the
            # same crooked value; a different expiry belongs to the gateway and stays.
            fields.append(
                "token_expires_at = CASE WHEN token_expires_at IS NULL OR token_expires_at = '' "
                "OR token_expires_at = expires_at THEN ? ELSE token_expires_at END"
            )
            values.append(new_value)
        fields.append("updated_at = ?")
        values.append(now_iso)
        where_condition = "id = ?"
        values.append(connection_id)
        if read_value is not None:
            where_condition += " AND expires_at = ?"
            values.append(str(read_value))
        cursor.execute(f"UPDATE {tbl} SET {', '.join(fields)} WHERE {where_condition}", values)
        conn.commit()
        return cursor.rowcount > 0
    except sqlite3.Error:
        return False
    finally:
        conn.close()

# Why update_connection returned False. The caller needs to tell them apart: a
# wrong key is a configuration failure; a row that vanished is not.
REFUSAL_UNREADABLE = "unreadable"  # the stored credential does not decrypt with the key in use
REFUSAL_MISSING = "missing"  # the row no longer exists
REFUSAL_CHANGED = "changed"  # the gateway rewrote the tokens after the cycle read them


def update_connection(
    db_path: str,
    connection_id: str,
    access_token: str,
    refresh_token: str,
    expires_at_ms: int,
    *,
    read_rows: Optional[Tuple[Optional[str], Optional[str]]] = None,
    refusal: Optional[List[str]] = None,
) -> bool:
    """Updates the normalized credentials in the detected table.

    Returns True only when the row was written. On False, `refusal` (if given)
    receives the reason, one of the `REFUSAL_*` values.

    `read_rows` is the (access token, refresh token) pair the cycle read with
    `get_all_connections`. When given, the write only happens if the row still holds
    those two values: the cycle decides on a snapshot, and a token the gateway
    rotated after it cannot be swapped for the one in the snapshot -- with a
    single-use refresh token provider that renders the account useless.
    """
    conn = get_db_connection(db_path)
    tbl = detect_connection_table(conn)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    # A legacy database accepts plain values. An already encrypted credential can
    # only be replaced when we can validate the key in use.
    key, _ = encryption_key(db_path)
    access_token = encrypt(access_token, secret=key)
    refresh_token = encrypt(refresh_token, secret=key)

    def refuse(reason: str) -> bool:
        if refusal is not None:
            refusal.append(reason)
        return False

    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(f"PRAGMA table_info({tbl})")
        cols = [c["name"] for c in cursor.fetchall()]

        if "access_token" in cols:
            cursor.execute(f"SELECT * FROM {tbl} WHERE id = ?", (connection_id,))
            current_row = cursor.fetchone()
            if current_row is None:
                return refuse(REFUSAL_MISSING)
            previous_data = (current_row["access_token"], current_row["refresh_token"])
            if not _credentials_can_be_replaced(*previous_data, secret=key):
                return refuse(REFUSAL_UNREADABLE)
            # A plain (or empty) row proves no key. Before encrypting with the key in use,
            # or writing in plain text without a key, the rest of the table is consulted:
            # when in doubt, do not write.
            if not any(is_encrypted(value) for value in previous_data) and _key_contradicted_by_db(
                cursor, tbl, cols, key
            ):
                return refuse(REFUSAL_UNREADABLE)
            if read_rows is not None:
                # Same read as get_all_connections: decrypted when possible,
                # empty and NULL equivalent.
                current_columns = tuple(
                    (decrypt_if_needed(value, secret=key) if value else None) for value in previous_data
                )
                if current_columns != tuple((value or None) for value in read_rows):
                    return refuse(REFUSAL_CHANGED)
            # Relational table of the gateway (provider_connections).
            #
            # expires_at is a TEXT column and the gateway reads it with `new Date(...)`
            # (src/lib/tokenHealthCheck.ts). A numeric epoch stored as text becomes
            # Invalid Date -> NaN -> the health check concludes that the connection has no
            # known expiry and never refreshes the token preventively.
            # That is why we write ISO-8601, the gateway's own native format.
            #
            # test_status has to be 'active': it is the only value the gateway treats as
            # healthy (src/sse/services/auth.ts::clearAccountError and
            # tokenHealthCheck.ts). 'ok' is not recognized and makes the connection look as
            # if it were in an error state.
            fields = ["access_token = ?", "refresh_token = ?", "expires_at = ?"]
            values: List[Any] = [access_token, refresh_token, to_iso_utc(expires_at_ms)]
            if "token_expires_at" in cols:
                # The gateway reads `tokenExpiresAt || expiresAt`. With the old column still in
                # place it refreshed again the account just refreshed here.
                fields.append("token_expires_at = ?")
                values.append(to_iso_utc(expires_at_ms))
            if _can_mark_active(current_row, cols):
                fields.append("test_status = 'active'")
                # 'active' with the previous error still stored is a row that contradicts
                # itself; the gateway clears these fields along with it.
                fields.extend(f"{field_name} = NULL" for field_name in ERROR_FIELDS if field_name in cols)
            # The refresh time lives in the provider_specific_data JSON: the relational
            # schema has no column for it, and without this stamp the dashboard cannot tell
            # "refreshed now" from "only checked".
            if "provider_specific_data" in cols and _json_is_replaceable(current_row["provider_specific_data"]):
                provider_data = _decode_json(current_row["provider_specific_data"]) or {}
                provider_data["lastRefreshAt"] = now_iso
                fields.append("provider_specific_data = ?")
                values.append(json.dumps(provider_data))
            fields.append("updated_at = ?")
            values.extend([now_iso, connection_id])
            cursor.execute(f"UPDATE {tbl} SET {', '.join(fields)} WHERE id = ?", values)
        elif "data" in cols:
            # JSON-compatible format
            cursor.execute(f"SELECT data FROM {tbl} WHERE id = ?", (connection_id,))
            row = cursor.fetchone()
            d = {}
            if row and row["data"]:
                try:
                    d = json.loads(row["data"])
                except Exception:
                    pass
            if not _credentials_can_be_replaced(
                d.get("accessToken"), d.get("refreshToken"), secret=key
            ):
                return refuse(REFUSAL_UNREADABLE)
            d["accessToken"] = access_token
            if refresh_token:
                d["refreshToken"] = refresh_token
            d["expiresAt"] = expires_at_ms
            # 'active' is the value that triggers the health state reset in the sibling
            # gateway (resetHealthStateOnActivation in connectionsRepo.js);
            # 'ok' is only recognized by the UI and does not clear error locks.
            d["testStatus"] = "active"
            d["lastRefreshAt"] = now_iso
            cursor.execute(
                f"UPDATE {tbl} SET data = ?, updatedAt = ? WHERE id = ?",
                (json.dumps(d), now_iso, connection_id),
            )
        conn.commit()
        return cursor.rowcount > 0 or refuse(REFUSAL_MISSING)
    finally:
        conn.close()


_REJECTION_MESSAGE = "API key rejected by the provider ({})"
_PROBE_REJECTIONS = tuple(_REJECTION_MESSAGE.format(f"HTTP {code}") for code in (400, 401, 403))
_REJECTION_FIELDS = {
    "test_status": "testStatus", "last_error": "lastError", "last_error_type": "lastErrorType",
    "last_error_at": "lastErrorAt", "last_tested": "lastTested",
}
_HEALTH_FIELDS = {
    **_REJECTION_FIELDS,
    "last_error_source": "lastErrorSource", "error_code": "errorCode",
    "last_health_check_at": "lastHealthCheckAt",
}


def _probe_owns_rejection(verdict: Dict[str, Any], health: Dict[str, Any]) -> bool:
    """Only the exact refusal written together with this probe can be undone."""
    stamp = verdict.get("credentialCheckedAt")
    checked = parse_instant(stamp)
    if verdict.get("credentialState") != STATE_INVALID or checked is None:
        return False
    if health.get("lastHealthCheckAt"):
        sweep = parse_instant(health["lastHealthCheckAt"])
        if sweep is None or sweep > checked:
            return False
    return (
        health.get("testStatus") == "error"
        and health.get("lastError") in _PROBE_REJECTIONS
        and health.get("lastErrorType", "upstream_auth_error") == "upstream_auth_error"
        and not health.get("lastErrorSource") and not health.get("errorCode")
        and health.get("lastTested", stamp) == stamp
        and health.get("lastErrorAt", stamp) == stamp
    )


def update_connection_health(
    db_path: str,
    connection_id: str,
    *,
    test_status: Optional[str] = None,
    credential_state: Optional[str] = None,
    discovered_models: Optional[List[str]] = None,
    last_error: Optional[str] = None,
    last_error_type: Optional[str] = None,
    clear_rate_limit: bool = False,
    read_lock: Optional[str] = None,
    read_checked_at: Optional[str] = None,
) -> bool:
    """Writes the result of a probe, without touching any token.

    Before this, the provider returned `testStatus`, `credentialState` and the
    discovered catalog, and the engine threw it all away: the dashboard reloaded
    the old row and never showed that a key had been refused or that the local
    instance was down.

    It only writes to a column that exists in the database — the gateway schema
    evolves between versions, and an older install must not break over it.

    It only writes what changes, and returns True only when it rewrote the row. A
    verdict equal to the one already there touches nothing: every UPDATE fires the
    gateway triggers and advances `updated_at` with no new information. The stamps
    (`last_tested`, `credentialCheckedAt`) therefore mark when the verdict
    changed. `last_health_check_at` is never written: the gateway schedules its own
    sweep by it.
    One exception: a "valid" verdict confirmed after the gateway recorded an
    error is stamped again, so that it reads as the newer of the two.

    A terminal state of the gateway (`TERMINAL_STATUSES`) is not replaced by
    anything from here. `read_lock` is the `rate_limited_until` the cycle read: when
    given, the lock is only removed if it is still that one.
    """
    conn = get_db_connection(db_path)
    try:
        tbl = detect_connection_table(conn)
        cursor = conn.cursor()
        # Read, compare and write in the same transaction: the gateway writes to this
        # row at any moment.
        cursor.execute("BEGIN IMMEDIATE")
        cols = {c[1] for c in cursor.execute(f"PRAGMA table_info({tbl})")}
        now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        row = cursor.execute(f"SELECT * FROM {tbl} WHERE id = ?", (connection_id,)).fetchone()
        if row is None:
            return False

        # Column -> desired value. Only what differs from what is there becomes an UPDATE.
        new_value: Dict[str, Any] = {}
        terminal = (
            "test_status" in cols
            and str(row["test_status"] or "").strip().lower() in TERMINAL_STATUSES
        )

        removing = credential_state == ""
        rejecting = credential_state == STATE_INVALID and last_error in _PROBE_REJECTIONS
        preserve_gateway = False
        owned = False
        health = {}
        inconclusive = credential_state in (STATE_UNREACHABLE, STATE_RATE_LIMITED)
        if removing or rejecting or inconclusive:
            if "data" in cols and "test_status" not in cols:
                verdict = health = _decode_json(row["data"]) or {}
            else:
                verdict = (_decode_json(row["provider_specific_data"]) or {}) if "provider_specific_data" in cols else {}
                health = {key: row[col] for col, key in _HEALTH_FIELDS.items() if col in cols}
            owned = _probe_owns_rejection(verdict, health)
            # A timeout or rate limit says nothing about a rejected key. Keep its
            # original stamp so disabling the check can still remove that refusal.
            if inconclusive and (
                owned or (read_checked_at is not None and verdict.get("credentialState") == STATE_INVALID)
            ):
                return False
            if removing:
                # Re-read under the write lock. An old snapshot must not clear a newer probe.
                if read_checked_at is not None and verdict.get("credentialCheckedAt") != read_checked_at:
                    return False
                test_status = last_error = None
                if owned:
                    new_value.update({col: None for col in _REJECTION_FIELDS if col in cols})
            elif rejecting and not owned and (
                str(health.get("testStatus") or "").strip().lower() in (*TERMINAL_STATUSES, "error", "invalid", "failed")
                or health.get("lastError") or health.get("lastErrorSource") or health.get("errorCode")
            ):
                # Keep an independent gateway failure intact even during the rejecting cycle.
                preserve_gateway = True
                test_status = last_error = None

        if test_status and "test_status" in cols:
            allowed = _can_mark_active(row, cols) if test_status == "active" else not terminal
            if allowed:
                new_value["test_status"] = test_status
        if new_value.get("test_status") == "active":
            # 'active' with the previous error still stored is a row that contradicts
            # itself; the gateway clears these fields along with it. Callers tend to pass
            # back in `last_error` the error they read from the row itself: it must not
            # survive the declaration of health.
            new_value.update({field_name: None for field_name in ERROR_FIELDS if field_name in cols})
        elif last_error is not None and "last_error" in cols and not terminal:
            new_value["last_error"] = last_error or None
            if last_error_type and "last_error_type" in cols:
                new_value["last_error_type"] = last_error_type
            if "last_error_at" in cols and any(row[c] != v for c, v in new_value.items() if c != "test_status"):
                new_value["last_error_at"] = now_iso

        fields: List[str] = []
        values: List[Any] = []
        for column, value in new_value.items():
            if row[column] != value:
                fields.append(f"{column} = ?")
                values.append(value)

        # credentialState and the local catalog have no column of their own: they go to
        # the provider_specific_data JSON, preserving what was already there.
        if (
            (credential_state is not None or discovered_models is not None)
            and "provider_specific_data" in cols
            and _json_is_replaceable(row["provider_specific_data"])
        ):
            current = dict(_decode_json(row["provider_specific_data"]) or {})
            provider_data = dict(current)
            if credential_state == "":
                provider_data.pop("credentialState", None)
                provider_data.pop("credentialCheckedAt", None)
            elif credential_state and (
                provider_data.get("credentialState") != credential_state
                or (rejecting and not preserve_gateway and health.get("lastError") != last_error)
                # A key accepted again after the gateway recorded an error: only
                # the time of the verdict can say that it came after that error.
                or (credential_state == "valid"
                    and _error_after(row, cols, provider_data.get("credentialCheckedAt")))
            ):
                provider_data["credentialState"] = credential_state
                provider_data["credentialCheckedAt"] = now_iso
            if discovered_models is not None:
                provider_data["discoveredModels"] = discovered_models
            if provider_data != current:
                fields.append("provider_specific_data = ?")
                values.append(json.dumps(provider_data))

        # Only a probe verdict that changed stamps last_tested; removing an expired
        # lock, just below, is not a test of anything.
        if fields and not removing and not preserve_gateway and "last_tested" in cols:
            fields.append("last_tested = ?")
            values.append(now_iso)

        if (
            clear_rate_limit
            and "rate_limited_until" in cols
            and row["rate_limited_until"] is not None
            and (read_lock is None or row["rate_limited_until"] == read_lock)
        ):
            fields.append("rate_limited_until = NULL")

        # Single JSON column schema (the format the sibling gateway uses and this one
        # accepts in migrated installs). Without this branch the probe was thrown away
        # entirely on those databases: there is no `test_status` or
        # `provider_specific_data` to receive the fields above, and the function left
        # through `if not fields` as if there were nothing to write.
        if "data" in cols and "test_status" not in cols:
            cursor.execute(f"SELECT data FROM {tbl} WHERE id = ?", (connection_id,))
            row = cursor.fetchone()
            d: Dict[str, Any] = {}
            if row and row["data"]:
                try:
                    loaded = json.loads(row["data"])
                    if isinstance(loaded, dict):
                        d = loaded
                except Exception:
                    # Corrupted column or unexpected format: we go on with the empty dictionary and
                    # rewrite the row with the health fields. Aborting here would let an unreadable
                    # row block the probe from being written forever — precisely on the connection
                    # that most needs diagnosing.
                    pass
            if test_status:
                d["testStatus"] = test_status
            if removing:
                if owned:
                    for key in _REJECTION_FIELDS.values():
                        d.pop(key, None)
                d.pop("credentialState", None)
                d.pop("credentialCheckedAt", None)
            elif credential_state:
                d["credentialState"] = credential_state
                d["credentialCheckedAt"] = now_iso
            if discovered_models is not None:
                d["discoveredModels"] = discovered_models
            if last_error is not None:
                d["lastError"] = last_error or None
            if clear_rate_limit:
                d.pop("rateLimitedUntil", None)
            if not removing and not preserve_gateway:
                d["lastTested"] = now_iso
            elif d == (_decode_json(row["data"]) or {}):
                return False
            fields.append("data = ?")
            values.append(json.dumps(d))

        if not fields:
            return False

        if "updated_at" in cols:
            fields.append("updated_at = ?")
            values.append(now_iso)
        elif "updatedAt" in cols:
            fields.append("updatedAt = ?")
            values.append(now_iso)

        values.append(connection_id)
        cursor.execute(f"UPDATE {tbl} SET {', '.join(fields)} WHERE id = ?", values)
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


# Columns of ``api_keys`` the dashboard is allowed to read.
#
# The list exists to be a list: ``SELECT *`` on this table would bring ``key``
# (the plain secret), ``key_hash`` and ``key_prefix``. The prefix is a secret
# too -- it is a piece of the token itself -- and so it is NOT here. What
# identifies the key on the screen is the ``name``; with no name, the ``id`` (a
# UUID, which opens no door).
SAFE_KEY_COLUMNS = (
    "id",
    "name",
    "created_at",
    "expires_at",
    "revoked_at",
    "last_used_at",
    "is_active",
    "is_banned",
    "model_access_mode",
    "allowed_models",
    "allowed_combos",
    "scopes",
    "max_requests_per_day",
    "max_requests_per_minute",
)

# Namespace of ``key_value`` where the gateway stores the synced catalog.
MODELS_NAMESPACE = "syncedAvailableModels"


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    )
    return cursor.fetchone() is not None


def _json_list(value: Any) -> List[Any]:
    """Reads a JSON column that should be an array, tolerating junk and NULL."""
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return []
    return decoded if isinstance(decoded, list) else []


def get_all_api_keys(db_path: str) -> List[Dict[str, Any]]:
    """Virtual keys issued by the gateway (``api_keys`` table).

    Every gateway in the family issues virtual keys -- the token the client
    presents in place of the provider credential -- and the dashboard needs to show
    which ones exist, until when they are valid and whether they are still
    accepted.

    Read-only, and only the columns in SAFE_KEY_COLUMNS: the token material never
    leaves the database.

    An old install without the table returns an empty list, the same way
    ``get_all_combos`` does with ``combos``: the card shows up with the empty state
    instead of bringing down the whole page.
    """
    conn = get_db_connection(db_path)
    try:
        if not _table_exists(conn, "api_keys"):
            return []

        # Only asks for what the install really has: the gateway schema grows between
        # versions, and a missing column would make the whole query fail.
        present = {row[1] for row in conn.execute("PRAGMA table_info(api_keys)")}
        columns = [c for c in SAFE_KEY_COLUMNS if c in present]
        if "id" not in columns:
            return []

        result: List[Dict[str, Any]] = []
        for row in conn.execute(f"SELECT {', '.join(columns)} FROM api_keys"):
            item = dict(row)
            result.append({
                "id": str(item.get("id") or ""),
                "name": item.get("name") or "",
                "createdAt": item.get("created_at"),
                "expiresAt": item.get("expires_at"),
                "revokedAt": item.get("revoked_at"),
                "lastUsedAt": item.get("last_used_at"),
                # Missing columns become the gateway's own default: a key that is active and not
                # banned. Assuming the opposite would paint every key of an old install red.
                "isActive": bool(item["is_active"]) if item.get("is_active") is not None else True,
                "isBanned": bool(item.get("is_banned")),
                "modelAccessMode": item.get("model_access_mode") or "all",
                "allowedModels": _json_list(item.get("allowed_models")),
                "allowedCombos": _json_list(item.get("allowed_combos")),
                "scopes": _json_list(item.get("scopes")),
                "maxRequestsPerDay": item.get("max_requests_per_day"),
                "maxRequestsPerMinute": item.get("max_requests_per_minute"),
            })
        result.sort(key=lambda k: (k["name"] or k["id"]).lower())
        return result
    finally:
        conn.close()


def get_all_registered_models(db_path: str) -> List[Dict[str, Any]]:
    """Models the gateway knows, one per row, with the connection that serves them.

    This gateway does NOT have a models table. The catalog it publishes at
    ``/v1/models`` is built at request time from a static registry plus what each
    connection synced -- and that second half, the only one that describes this
    install, lives in ``key_value``, in the ``syncedAvailableModels`` namespace,
    with the key in the format ``<provider>:<connection id>`` and one JSON array
    per value.

    It is read from there, and not from ``/v1/models``: the HTTP route requires an
    API key of the gateway itself, which the synchronizer does not have and should
    not start having just to draw a table. The database is already open here.
    """
    conn = get_db_connection(db_path)
    try:
        if not _table_exists(conn, "key_value"):
            return []

        result: List[Dict[str, Any]] = []
        for key, value in conn.execute(
            "SELECT key, value FROM key_value WHERE namespace = ?", (MODELS_NAMESPACE,)
        ):
            # ``<provider>:<connection id>`` -- the id is a UUID with hyphens, never with
            # a colon, so the first separator is the only one.
            provider, _, connection_id = str(key).partition(":")
            for entry in _json_list(value):
                if not isinstance(entry, dict):
                    continue
                identifier = entry.get("id")
                if not identifier:
                    continue
                result.append({
                    "id": str(identifier),
                    "name": entry.get("name") or str(identifier),
                    "provider": provider,
                    "connectionId": connection_id,
                    "source": entry.get("source") or "",
                    "description": entry.get("description") or "",
                    "inputTokenLimit": entry.get("inputTokenLimit"),
                    "outputTokenLimit": entry.get("outputTokenLimit"),
                    "supportedEndpoints": [
                        str(e) for e in _json_list(entry.get("supportedEndpoints"))
                    ],
                })

        result.sort(key=lambda m: (m["provider"].lower(), m["id"].lower()))
        return result
    except sqlite3.Error:
        # ``key_value`` exists but is in use or in an unexpected format: the card falls
        # back to the empty state instead of taking the dashboard with it.
        return []
    finally:
        conn.close()


def _step_target(step: Any) -> Optional[str]:
    """A combo step as text, the way the gateway itself names it.

    Follows `getComboStepTarget` (src/lib/combos/steps.ts): the model of a `model`
    step, the combo name of a `combo-ref`, and `provider/pattern` of a
    `provider-wildcard` (pattern `*` when missing). An old step, stored only as
    text, is already the target.
    """
    if isinstance(step, str):
        return step.strip() or None
    if not isinstance(step, dict):
        return None
    for field_name in ("model", "comboName"):
        value = step.get(field_name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    provider = step.get("providerId")
    if isinstance(provider, str) and provider.strip():
        default = step.get("modelPattern")
        default = default.strip() if isinstance(default, str) and default.strip() else "*"
        return f"{provider.strip()}/{default}"
    return None


def get_all_combos(db_path: str) -> List[Dict[str, Any]]:
    """Loads the combos registered in the gateway if the table exists."""
    conn = get_db_connection(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='combos'")
        if not cursor.fetchone():
            return []
        cursor.execute("SELECT * FROM combos")
        rows = cursor.fetchall()
        result = []
        for r in rows:
            item = dict(r)
            if "models" in item:
                models_raw = item.get("models", "[]")
                try:
                    models = json.loads(models_raw) if isinstance(models_raw, str) else models_raw
                except Exception:
                    models = []
                if not isinstance(models, list):
                    # NULL or JSON that is not a list: consumers count and slice it.
                    models = []
            else:
                # This gateway has no `models` column: the steps are in the JSON of the `data`
                # column, one object per step. Reading only the column, every combo showed up
                # with 0 models.
                steps = (_decode_json(item.get("data")) or {}).get("models")
                targets = (_step_target(step) for step in (steps if isinstance(steps, list) else []))
                models = [target for target in targets if target]
            result.append({
                "id": str(item.get("id")),
                "name": item.get("name"),
                "kind": item.get("kind", "llm"),
                "models": models,
            })
        return result
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Discovery of local credentials on the host
# ---------------------------------------------------------------------------

def email_from_id_token(token: Any) -> str:
    """The e-mail claim of an ID token, read without checking the signature.

    It only answers whose login a file of this machine holds.
    """
    if not isinstance(token, str) or token.count(".") != 2:
        return ""
    body = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return str(claims.get("email") or "")
    except (ValueError, TypeError, AttributeError):
        return ""


def same_account(data: Dict[str, Any], email: Any, host: Dict[str, Any]) -> bool:
    """Whether a login found on the host is the account of a connection.

    A file holds ONE login. Written into another account of the same provider it
    destroys that account's refresh token, which only a new sign-in brings back.
    So it counts for a connection that already holds the same refresh token, or
    that names the same account.
    """
    host_refresh = host.get("refreshToken") or host.get("refresh_token")
    if host_refresh and data.get("refreshToken") == host_refresh:
        return True
    specific = data.get("providerSpecificData")
    specific = specific if isinstance(specific, dict) else {}
    row = (email, data.get("email"), specific.get("githubLogin"), specific.get("githubEmail"))
    login = (host.get("email"), host.get("user"),
             email_from_id_token(host.get("idToken") or host.get("id_token")))
    names = {str(value).strip().lower() for value in row if value}
    return any(str(value).strip().lower() in names for value in login if value)


class HostDiscoveryEngine:
    """
    Locates and extracts credentials of tools and CLIs installed on the host.
    Works both running natively on the host and inside the container with the
    directory mounted at HOST_HOME (e.g. /host).
    """

    def __init__(self, host_home: Optional[str] = None, extra_paths: Optional[List[str]] = None):
        self.host_home = self._resolve_host_home(host_home)
        self.extra_paths = extra_paths or []
        # A given folder that does not exist (volume not mounted, mistyped path):
        # nothing is discovered, not even in the fixed paths of the container.
        self.no_host = not os.path.isdir(self.host_home)

    @staticmethod
    def _resolve_host_home(override: Optional[str] = None) -> str:
        # A given HOST_HOME is used as is, whether it exists or not. Silently swapping
        # a nonexistent path for the process HOME read credentials from a folder the
        # operator did not point to.
        provided = override or os.environ.get("HOST_HOME")
        if provided:
            return provided
        if os.path.exists("/root/host") and os.path.isdir("/root/host"):
            return "/root/host"
        if os.path.exists("/host") and os.path.isdir("/host"):
            return "/host"
        return os.path.expanduser("~")

    def _read_json(self, path: str) -> Optional[Dict[str, Any]]:
        if self.no_host or not os.path.exists(path) or not os.path.isfile(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def discover_google(self, provider: str = "") -> Optional[Dict[str, Any]]:
        """Discovers Google Antigravity / Gemini CLI tokens.

        A token only works with the OAuth client of the tool that obtained it, so
        ``provider`` narrows the search to the files of that tool.
        """
        antigravity = provider != "gemini-cli"
        gemini_cli = provider != "antigravity"
        # 1. jetski-standalone-oauth-token (token standalone do Antigravity)
        jetski_candidates = ([
            os.path.join(self.host_home, ".gemini", "jetski-standalone-oauth-token"),
            os.path.join(self.host_home, ".config", "antigravity", "jetski-standalone-oauth-token"),
            os.path.join(CONTAINER_GEMINI_DIR, "jetski-standalone-oauth-token"),
        ] if antigravity else []) + self.extra_paths

        for p in jetski_candidates:
            data = self._read_json(p)
            if data:
                tok_dict = data.get("token") if isinstance(data.get("token"), dict) else data
                acc = tok_dict.get("access_token") or tok_dict.get("accessToken")
                ref = tok_dict.get("refresh_token") or tok_dict.get("refreshToken")
                if acc or ref:
                    return {
                        "source_path": p,
                        "accessToken": acc,
                        "refreshToken": ref,
                        "clientId": tok_dict.get("client_id") or data.get("client_id"),
                        "clientSecret": tok_dict.get("client_secret") or data.get("client_secret"),
                        "expiry": tok_dict.get("expiry"),
                        "email": tok_dict.get("email") or data.get("email"),
                        "idToken": tok_dict.get("id_token") or data.get("id_token"),
                    }

        # 2. oauth_creds.json
        creds_candidates = [
            path for path, wanted in (
                (os.path.join(self.host_home, ".gemini", "oauth_creds.json"), gemini_cli),
                (os.path.join(self.host_home, ".config", "antigravity", "oauth_creds.json"), antigravity),
                (os.path.join(CONTAINER_GEMINI_DIR, "oauth_creds.json"), gemini_cli),
            ) if wanted
        ]
        for p in creds_candidates:
            data = self._read_json(p)
            if data and (data.get("access_token") or data.get("refresh_token")):
                return {
                    "source_path": p,
                    "accessToken": data.get("access_token"),
                    "refreshToken": data.get("refresh_token"),
                    "clientId": data.get("client_id") or data.get("clientId"),
                    "clientSecret": data.get("client_secret") or data.get("clientSecret"),
                    "expiry": data.get("expiry_date"),
                    "email": data.get("email"),
                    "idToken": data.get("id_token"),
                }

        return None

    def discover_claude(self) -> Optional[Dict[str, Any]]:
        """Discovers configurations and accounts of the Claude Code CLI and Anthropic."""
        settings_path = os.path.join(self.host_home, ".claude", "settings.json")
        data = self._read_json(settings_path)
        if data and isinstance(data.get("env"), dict):
            env = data["env"]
            api_key = env.get("ANTHROPIC_API_KEY")
            if api_key:
                return {
                    "source_path": settings_path,
                    "apiKey": api_key,
                    "baseUrl": env.get("ANTHROPIC_BASE_URL"),
                }

        claude_json_path = os.path.join(self.host_home, ".claude.json")
        data = self._read_json(claude_json_path)
        if data:
            oauth_acc = data.get("oauthAccount") if isinstance(data.get("oauthAccount"), dict) else None
            return {
                "source_path": claude_json_path,
                "oauthAccount": oauth_acc,
                "has_oauth": bool(oauth_acc),
                "email": oauth_acc.get("emailAddress") if oauth_acc else None,
            }

        cred_paths = [
            os.path.join(self.host_home, ".claude", "credentials.json"),
            os.path.join(self.host_home, ".config", "claude", "credentials.json"),
        ]
        for p in cred_paths:
            data = self._read_json(p)
            if data and (data.get("apiKey") or data.get("token")):
                return {
                    "source_path": p,
                    "apiKey": data.get("apiKey") or data.get("token"),
                }

        return None

    def discover_github(self) -> Optional[Dict[str, Any]]:
        """Discovers GitHub CLI and Copilot credentials."""
        copilot_hosts = os.path.join(self.host_home, ".config", "github-copilot", "hosts.json")
        copilot_data = self._read_json(copilot_hosts)
        if copilot_data:
            for host, info in copilot_data.items():
                if isinstance(info, dict) and info.get("oauth_token"):
                    return {
                        "source_path": copilot_hosts,
                        "provider": "github",
                        "accessToken": info["oauth_token"],
                        "user": info.get("user"),
                    }

        gh_hosts = os.path.join(self.host_home, ".config", "gh", "hosts.yml")
        if os.path.exists(gh_hosts):
            try:
                with open(gh_hosts, "r", encoding="utf-8") as f:
                    content = f.read()
                m_token = re.search(r"oauth_token:\s*([^\s]+)", content)
                m_user = re.search(r"user:\s*([^\s]+)", content)
                if m_token:
                    return {
                        "source_path": gh_hosts,
                        "provider": "github",
                        "accessToken": m_token.group(1),
                        "user": m_user.group(1) if m_user else None,
                    }
            except Exception:
                pass

        return None

    def discover_codex_openai(self) -> Optional[Dict[str, Any]]:
        """Discovers OpenAI and Codex credentials."""
        codex_auth = os.path.join(self.host_home, ".codex", "auth.json")
        data = self._read_json(codex_auth)
        if data:
            toks = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
            api_key = data.get("OPENAI_API_KEY")
            acc_tok = toks.get("access_token")
            ref_tok = toks.get("refresh_token")
            if api_key or acc_tok:
                return {
                    "source_path": codex_auth,
                    "apiKey": api_key,
                    "accessToken": acc_tok,
                    "refreshToken": ref_tok,
                    "idToken": toks.get("id_token"),
                    "auth_mode": data.get("auth_mode"),
                }

        candidates = [
            os.path.join(self.host_home, ".codex", "config.json"),
            os.path.join(self.host_home, ".openai", "credentials"),
            os.path.join(self.host_home, ".config", "openai", "credentials"),
        ]
        for p in candidates:
            data = self._read_json(p)
            if data:
                return {
                    "source_path": p,
                    "apiKey": data.get("api_key") or data.get("apiKey") or data.get("token"),
                    "accessToken": data.get("access_token"),
                    "refreshToken": data.get("refresh_token"),
                }
        return None

    def discover_kiro(self) -> Optional[Dict[str, Any]]:
        """Discovers AWS Kiro credentials."""
        candidates = [
            os.path.join(self.host_home, ".kiro", "credentials"),
            os.path.join(self.host_home, ".kiro", "settings", "auth.json"),
        ]
        for p in candidates:
            data = self._read_json(p)
            if data:
                return {
                    "source_path": p,
                    "accessToken": data.get("accessToken") or data.get("token"),
                    "refreshToken": data.get("refreshToken"),
                    "email": data.get("email"),
                }
        return None

    def discover_codeium(self) -> Optional[Dict[str, Any]]:
        """Discovers Codeium / Windsurf configurations and keys."""
        candidates = [
            os.path.join(self.host_home, ".codeium", "config.json"),
            os.path.join(self.host_home, ".windsurf", "auth.json"),
        ]
        for p in candidates:
            data = self._read_json(p)
            if data:
                return {
                    "source_path": p,
                    "apiKey": data.get("apiKey") or data.get("token"),
                }
        return None

    def discover_all(self) -> Dict[str, Any]:
        """Sweeps all supported providers on the host."""
        return {
            "google": self.discover_google(),
            "claude": self.discover_claude(),
            "github": self.discover_github(),
            "codex": self.discover_codex_openai(),
            "kiro": self.discover_kiro(),
            "codeium": self.discover_codeium(),
        }

    def get_credential_for_provider(self, provider: str) -> Optional[Dict[str, Any]]:
        """Fetches the credential matching a gateway provider."""
        p_lower = provider.lower()
        if p_lower in ("antigravity", "gemini-cli", "google"):
            return self.discover_google(p_lower)
        if p_lower in ("claude", "anthropic"):
            return self.discover_claude()
        if p_lower in ("github", "copilot"):
            return self.discover_github()
        if p_lower in ("codex", "openai"):
            return self.discover_codex_openai()
        if p_lower in ("kiro", "aws-kiro"):
            return self.discover_kiro()
        if p_lower in ("codeium", "windsurf"):
            return self.discover_codeium()
        return None


# ---------------------------------------------------------------------------
# Providers: refresh, probing and cleanup per connection type
# ---------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The 3xx comes back as an error: a token returned by another address is never written."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def open_without_redirect(req: urllib.request.Request, timeout: float) -> Any:
    """The `urlopen` of the refreshes, without following redirects."""
    return _OPENER.open(req, timeout=timeout)


class GoogleProvider:
    """OAuth refresher for Google accounts (Antigravity / Gemini CLI) in the gateway."""

    OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"

    def __init__(self, credential_paths: Optional[List[str]] = None, discovery: Optional[Any] = None):
        self.credential_paths = credential_paths or []
        self.discovery = discovery

    def find_local_credential_file(self, provider: str = "") -> Optional[str]:
        if self.discovery:
            disc = self.discovery.discover_google(provider)
            if disc and disc.get("source_path"):
                return disc["source_path"]
        for p in self.credential_paths:
            if p and os.path.exists(p) and os.path.isfile(p):
                return p
        return None

    def read_local_credential(self, provider: str = "") -> Optional[Dict[str, Any]]:
        if self.discovery:
            disc = self.discovery.discover_google(provider)
            if disc and disc.get("accessToken"):
                return {
                    "access_token": disc.get("accessToken"),
                    "refresh_token": disc.get("refreshToken"),
                    "client_id": disc.get("clientId"),
                    "client_secret": disc.get("clientSecret"),
                    "expiry": disc.get("expiry"),
                    "email": disc.get("email"),
                    "id_token": disc.get("idToken"),
                }
        path = self.find_local_credential_file(provider)
        if not path:
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            tok = data.get("access_token") or data.get("accessToken") or data.get("token")
            if tok and "access_token" not in data:
                data["access_token"] = tok
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def refresh(
        self, refresh_token: str, client_id: str, client_secret: str
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        if not client_id or not client_secret:
            return False, None, "client_id or client_secret neither configured in the environment nor found in shared.js"
        payload = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        }).encode("utf-8")

        req = urllib.request.Request(
            self.OAUTH_TOKEN_URL,
            data=payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": f"{PRODUCT_NAME}/1.0",
            },
            method="POST",
        )

        try:
            with open_without_redirect(req, timeout=20.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return True, data, "OK"
        except urllib.error.HTTPError as e:
            try:
                err_body = e.read().decode("utf-8", errors="replace")[:300]
            finally:
                close_http_error(e)
            return False, None, f"HTTP {e.code}: {err_body}"
        except Exception as e:
            return False, None, str(e)


class GenericOAuthProvider:
    """Generic OAuth monitor and synchronizer of the gateway (Claude, GitHub, Codex, Kiro)."""

    KNOWN_TOKEN_URLS = {
        "claude": "https://api.anthropic.com/v1/oauth/token",
        "github": "https://github.com/login/oauth/access_token",
        "kiro": "https://prod.us-east-1.auth.desktop.kiro.dev/refreshToken",
        "codex": "https://auth.openai.com/oauth/token",
        "kimi": "https://api.moonshot.cn/v1/oauth/token",
    }

    def __init__(self, discovery: Optional[Any] = None):
        self.discovery = discovery

    def can_handle(self, conn: Dict[str, Any]) -> bool:
        provider = conn.get("provider", "").lower()
        return bool(conn.get("isOAuth")) and provider not in ("antigravity", "gemini-cli")

    def check_and_refresh(
        self, conn: Dict[str, Any], margin_seconds: int = 900
    ) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
        messages = []
        now_ms = int(time.time() * 1000)
        provider = conn.get("provider", "")

        # 1. Checks whether there is a local credential discovered on the host
        if self.discovery:
            local = self.discovery.get_credential_for_provider(provider)
            if local and local.get("accessToken") and not same_account(conn, conn.get("email"), local):
                messages.append("The login found on this host is not this account's: not applied")
                local = None
            if local and local.get("accessToken") and local.get("accessToken") != conn.get("accessToken"):
                exp_ms = now_ms + (3599 * 1000)
                res = {
                    "accessToken": local["accessToken"],
                    "refreshToken": local.get("refreshToken") or conn.get("refreshToken"),
                    "expiresAt": exp_ms,
                }
                src = local.get("source_path", "host")
                # Only the finding: the engine is what writes, and only it knows whether it did.
                messages.append(f"Host token differs from the one stored in the gateway ({src})")
                return True, res, messages

        # 2. Expiry evaluation
        from .normalizer import parse_expiry_to_ms
        exp_ms = parse_expiry_to_ms(conn.get("expiresAt"))
        if not exp_ms:
            messages.append("OAuth connection with no recorded expiry time")
            return False, None, messages

        rem = int((exp_ms - now_ms) / 1000)
        if rem > margin_seconds:
            messages.append(f"Token valid for {rem // 60} more min ({rem}s)")
            return False, None, messages

        # 3. Refresh attempt
        refresh_token = conn.get("refreshToken")
        token_url = self.KNOWN_TOKEN_URLS.get(provider.lower())
        client_id = os.environ.get(f"{provider.upper()}_CLIENT_ID")
        client_secret = os.environ.get(f"{provider.upper()}_CLIENT_SECRET")

        if is_encrypted(refresh_token):
            # Still encrypted means the key in use did not decrypt it. Sending that text to
            # the provider would only yield a refusal, and would hand a third party material
            # that is not the credential.
            messages.append(
                "Encrypted refresh token (enc:v1) that the key in use cannot decrypt: nothing was sent to the provider"
            )
        elif token_url and refresh_token and client_id:
            try:
                body = {
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                }
                if client_secret:
                    body["client_secret"] = client_secret
                payload = urllib.parse.urlencode(body).encode("utf-8")
                req = urllib.request.Request(
                    token_url,
                    data=payload,
                    headers={
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                        "User-Agent": f"{PRODUCT_NAME}/1.0",
                    },
                    method="POST",
                )
                with open_without_redirect(req, timeout=15.0) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    new_tok = data.get("access_token") or data.get("accessToken")
                    if isinstance(new_tok, str) and new_tok.strip():
                        exp_in = ttl_seconds(data.get("expires_in"), 3600)
                        res = {
                            "accessToken": new_tok,
                            # Null or empty in the response does not erase what is in use.
                            "refreshToken": data.get("refresh_token") or refresh_token,
                            "expiresAt": now_ms + (exp_in * 1000),
                        }
                        messages.append(f"OAuth token refreshed successfully ({exp_in}s)")
                        return True, res, messages
            except Exception as e:
                if isinstance(e, urllib.error.HTTPError):
                    close_http_error(e)
                messages.append(f"Remote refresh returned: {e}")

        messages.append(f"Token close to expiry ({rem}s left)")
        return False, None, messages


class ApiKeyProvider:
    """Manager and sanitizer for API Key connections in the gateway."""

    def __init__(
        self,
        discovery: Optional[Any] = None,
        validate_credentials: bool = False,
        validation_timeout: float = DEFAULT_TIMEOUT_SECONDS,
        opener: Optional[Any] = None,
    ):
        self.discovery = discovery
        # Off by default: building the provider must not generate outbound traffic.
        self.validate_credentials = validate_credentials
        self.validation_timeout = validation_timeout
        self.opener = opener

    def can_handle(self, conn: Dict[str, Any]) -> bool:
        # A local instance carries a facade key, so `hasApiKey` alone would match it
        # too. Since the engine consults this provider before LocalProvider, the local
        # catalog would never be discovered -- which is why local Ollama showed up with
        # no model at all on the dashboard.
        return bool(conn.get("hasApiKey")) and not LocalProvider.is_local_connection(conn)

    def check_and_refresh(self, conn: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
        messages = []
        # `modified` decides whether it is worth writing; `renewed` decides whether it
        # counts as a refresh in the cycle summary. Stamping the time of a check changes
        # the row, but refreshed no credential -- and counting that inflated the cron's
        # "N refreshed".
        modified = False
        renewed = False
        res = dict(conn)
        provider = conn.get("provider", "")

        # 1. Checks whether there is a newer API key on the host
        if self.discovery:
            local = self.discovery.get_credential_for_provider(provider)
            if (
                local
                and local.get("apiKey")
                and local.get("apiKey") != conn.get("apiKey")
                # A stored key that cannot be decrypted cannot be compared:
                # "different" would always be true.
                and not is_encrypted(conn.get("apiKey"))
            ):
                # The host key does NOT go into `res`: it is not written, and the probe just
                # below has to test the key the gateway uses. Probing the host one wrote its
                # verdict on the gateway row and sent it to the address (baseUrl) of a
                # connection that was never its own.
                modified = True
                renewed = True
                src = local.get("source_path", "host")
                messages.append(f"Host API key differs from the one stored in the gateway ({src})")

        # 2. Asks the provider whether the key is still accepted. Before this the
        # connection was declared "operational and active" without any check.
        if self.validate_credentials:
            record = ConnectionRecord.from_row(res)
            result = check_connection(
                record, timeout=self.validation_timeout, opener=self.opener
            )
            res.update(result.to_dict())
            modified = True

            if result.state == STATE_VALID:
                res["testStatus"] = "active"
                # A 4xx that is not 401/403 still proves that authentication passed -- the
                # probe sends an empty body on purpose, and the provider only gets to
                # complain about the body after accepting the key. Saying just "accepted
                # (HTTP 400)" made the screen look wrong; the sentence now explains what
                # the number means.
                messages.append(
                    f"Authentication accepted by the provider ({result.detail})"
                    if result.detail and "200" in str(result.detail)
                    else f"Authentication accepted by the provider; the probe itself was refused ({result.detail})"
                )
            elif result.state == STATE_INVALID:
                # The gateway's own words for a refused key.
                res["testStatus"] = "error"
                res["lastError"] = _REJECTION_MESSAGE.format(result.detail)
                res["lastErrorType"] = "upstream_auth_error"
                messages.append(f"Key REFUSED by the provider ({result.detail})")
            elif result.state == STATE_RATE_LIMITED:
                messages.append(f"Provider rate limited the validation ({result.detail})")
            elif result.state == STATE_UNREACHABLE:
                messages.append(f"Key not checked: {result.detail}")
            else:
                messages.append(result.detail or "Credential cannot be checked")
        elif conn.get("credentialState"):
            # The check is off: the old verdict would stay on screen for ever.
            res = {"credentialState": ""}
            modified = True

        if not messages:
            messages.append("API key unchanged")

        return renewed, res if modified else None, messages


# Catalog endpoints, in attempt order: Ollama-native and the OpenAI standard.
MODEL_CATALOG_PATHS = ("/api/tags", "/v1/models", "/models")
# A busy Ollama takes seconds to list its models; a short wait paints a healthy one down.
PROBE_TIMEOUT_SECONDS = 10.0

# Added to the error of a path that answered after a redirect, when the
# connection has a key: the key goes to the stored address only.
KEY_NOT_SENT_AFTER_REDIRECT = (
    " (after a redirect: the key is not sent to the address the instance pointed at; "
    "store the final address in baseUrl)"
)

LOCAL_PROVIDER_MARKERS = ("ollama", "vllm", "lmstudio", "llamacpp", "localai", "openai-compatible")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "host.docker.internal")


class LocalProvider:
    """Health monitor for local OpenAI-compatible instances (Ollama, vLLM, LM Studio)."""

    @staticmethod
    def _base_url(conn: Dict[str, Any]) -> str:
        provider_data = conn.get("providerSpecificData") or {}
        return str(
            conn.get("baseUrl")
            or provider_data.get("baseUrl")
            or provider_data.get("baseURL")
            or ""
        )

    @classmethod
    def is_local_connection(cls, conn: Dict[str, Any]) -> bool:
        """Shared classification of "local", so the providers do not fight over it."""
        provider = str(conn.get("provider", "")).lower()
        address = cls._base_url(conn)
        if address:
            # A declared address decides on its own. The "ollama" marker also matches the
            # hosted account at https://ollama.com/v1, and treating it as local would send
            # the synchronizer to probe a catalog that does not exist there, besides taking
            # the connection off the key validation path.
            return any(host in address for host in LOCAL_HOSTS)
        # The hosted service, whatever the marker below says: with no address it
        # is the account, not an instance of this machine.
        if provider in ("ollama-cloud", "ollamacloud"):
            return False
        if any(marker in provider for marker in LOCAL_PROVIDER_MARKERS):
            return True
        return False

    def can_handle(self, conn: Dict[str, Any]) -> bool:
        if self.is_local_connection(conn):
            return True
        # With no token and no key there is nothing another provider can do with the connection.
        return not (conn.get("isOAuth") or conn.get("hasApiKey"))

    def discover_models(self, base_url: str, api_key: str = "") -> Tuple[List[str], str]:
        """Query the local instance catalog. Returns (models, error)."""
        if not base_url:
            return [], "baseUrl not declared on the connection"

        root = base_url.rstrip("/")
        # An OpenAI-shaped baseUrl already ends in /v1; the root serves /api/tags.
        origin = root[: -len("/v1")] if root.endswith("/v1") else root
        last_error = ""
        answered = False
        if api_key and ("\n" in api_key or "\r" in api_key):
            # The HTTP client refuses such a header and quotes the whole value
            # in its error, which would land in the log and on the page.
            return [], "the stored key holds a line break: it was not sent"

        for path in MODEL_CATALOG_PATHS:
            target = f"{origin}{path}" if path.startswith("/api") else f"{root}{path}"
            try:
                req = urllib.request.Request(
                    target, headers={"User-Agent": f"{PRODUCT_NAME}-LocalProbe/1.0"}
                )
                if api_key:
                    # Unredirected: urllib repeats every other header at the
                    # target of a 3xx, and the key is for this address only.
                    req.add_unredirected_header("Authorization", f"Bearer {api_key}")
                with urllib.request.urlopen(req, timeout=PROBE_TIMEOUT_SECONDS) as resp:
                    body = resp.read()
            except urllib.error.HTTPError as e:
                # The host answered, this path just is not the right one — keep trying.
                last_error = str(e)
                close_http_error(e)
                if api_key and getattr(req, "redirect_dict", None):
                    # urllib followed a 3xx, and the key stayed behind.
                    last_error += KEY_NOT_SENT_AFTER_REDIRECT
                continue
            except (urllib.error.URLError, OSError) as e:
                # Nothing is listening: trying the remaining paths only multiplies the
                # timeout (3 endpoints x 3s) on every sweep. Give up now.
                return [], str(e)
            except (ValueError, http.client.InvalidURL) as e:
                # Raised while the request was being put together. The text
                # quotes the address or a character of the key: only the kind.
                return [], f"the request could not be built ({type(e).__name__})"
            except http.client.HTTPException as e:
                # Something answered and did not speak HTTP, or cut the answer
                # short. Only the kind: the text is what the other side sent.
                last_error = f"the answer is not HTTP ({type(e).__name__})"
                continue
            try:
                payload = json.loads(body.decode("utf-8"))
            except ValueError as e:
                last_error = str(e)
                continue

            # Getting here means a valid HTTP response and parseable JSON: the service is
            # up, with or without a model.
            answered = True
            models = self._extract_model_names(payload)
            if models:
                return models, ""

        if answered:
            return [], ""
        return [], last_error or "no model returned by the local instance"

    @staticmethod
    def _extract_model_names(payload: Any) -> List[str]:
        """Extract model names from the Ollama (/api/tags) and OpenAI (/v1/models) shapes."""
        if not isinstance(payload, dict):
            return []
        entries = payload.get("models") or payload.get("data") or []
        names = []
        for entry in entries:
            if isinstance(entry, str):
                names.append(entry)
            elif isinstance(entry, dict):
                name = entry.get("name") or entry.get("id") or entry.get("model")
                if name:
                    names.append(str(name))
        return names

    def check_and_refresh(self, conn: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
        """Probes the local instance.

        The first element is the refresh count of the cycle: a probe never refreshes a
        credential, so it is always False. The returned dictionary is what has to be
        written.
        """
        if is_encrypted(conn.get("apiKey")):
            # The probe sends the key in the Authorization header. Ciphertext is not the
            # key: it does not leave this place, and without the key the probe proves nothing.
            return (
                False,
                None,
                ["API key is encrypted (enc:v1) and the key in use cannot decrypt it: local instance not probed"],
            )

        base_url = self._base_url(conn)
        if not base_url:
            # Nothing was asked of anyone, so no verdict is written: a row with no
            # credential and no address may be served by the gateway's own settings.
            return False, None, ["No address stored for this connection: not checked"]

        models, probe_error = self.discover_models(base_url, conn.get("apiKey") or "")
        # A recovery also retires the unreachable verdict an earlier probe wrote.
        recovered = {"credentialState": "valid"} if conn.get("credentialState") == "unreachable" else {}

        if models:
            return (
                False,
                {"discoveredModels": models, "testStatus": "active", **recovered},
                [f"Local instance answered with {len(models)} model(s): {', '.join(models[:5])}"],
            )

        # An empty error means the instance answered with an empty catalog -- a new
        # install, with no model downloaded. It is up.
        if not probe_error:
            return (
                False,
                {"discoveredModels": [], "testStatus": "active", **recovered},
                ["Local instance answered with an empty model catalog"],
            )

        # With no catalog response the connection is not assumed healthy: this is
        # exactly the "the local Ollama went down and nobody noticed" case.
        # "unreachable" is not a word of the gateway: it gets "error" and the kind
        # of error, and the dashboard reads the probe's own verdict.
        return (
            False,
            {"testStatus": "error", "lastError": probe_error, "lastErrorType": "network_error",
             "credentialState": "unreachable"},
            [f"Local instance did not answer the model catalog: {probe_error}"],
        )


# Short on purpose: the page is built on the server, and the operator waits for it.
PROBE_TIMEOUT = 3.0


def probe_models(router_url: str) -> Dict[str, Any]:
    """Whether the gateway answers, with which status and how fast. Not cached: web.py does that."""
    if not router_url:
        return {"url": router_url, "online": True, "statusCode": 200, "latencyMs": 0}
    started_at = time.time()
    try:
        request = urllib.request.Request(
            router_url, headers={"User-Agent": f"{PRODUCT_NAME}-Healthcheck/1.0"}
        )
        with urllib.request.urlopen(request, timeout=PROBE_TIMEOUT) as response:
            code = response.status
    except urllib.error.HTTPError as error:
        code = error.code
        close_http_error(error)
    except Exception:
        code = 0
    return {
        "url": router_url,
        "online": 0 < code < 500,
        "statusCode": code,
        "latencyMs": int((time.time() - started_at) * 1000),
    }
