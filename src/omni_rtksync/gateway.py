"""Domínio: tudo o que este sincronizador sabe sobre o gateway a que se liga.

Este é o ÚNICO módulo do pacote onde a divergência entre os três irmãos é
legítima e fica. Painel, render, sessão, SSO e i18n são o mesmo texto nos três;
o que muda é o que existe atrás deste arquivo — aqui um SQLite no disco do
gateway, num irmão um proxy com API HTTP e Postgres.

Ele reúne o que antes morava em três módulos separados (`database.py`,
`discovery.py` e `providers.py`). Separados, eles eram três nomes de arquivo que
os irmãos não tinham, e enquanto os nomes fossem diferentes nenhum teste
conseguia afirmar que o resto era igual.

Por que banco e não API: este gateway guarda conexões, chaves e catálogo num
SQLite próprio, e não publica API administrativa para escrevê-los. O painel lê
o arquivo diretamente e só escreve em coluna que o schema instalado tem.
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
)
from .config import CONTAINER_GEMINI_DIR
from .identity import GATEWAY_NAME, PRODUCT_NAME
from .models import ConnectionRecord, parse_instant
from .normalizer import ttl_seconds

# ---------------------------------------------------------------------------
# Armazenamento cifrado do gateway (enc:v1)
#
# O gateway cifra credenciais em repouso com AES-256-GCM. Formato (medido no
# bundle do servidor):
#
#     enc:v1:<iv_hex>:<ciphertext_hex>:<auth_tag_hex>
#
# Derivacao da chave (linha exata do bundle: scryptSync(key, contexto, 32)):
#
#     chave32 = scrypt(senha=STORAGE_ENCRYPTION_KEY,
#                      sal="omniroute-field-encryption-v1",
#                      n=16384, r=8, p=1, dklen=32)
#
# O sal e o CONTEXTO estatico acima -- o sha256 da chave so aparece no caminho
# legado de migracao, nao no formato vigente. A chave chega por variavel de
# ambiente e nunca vai a log: falhas devolvem None ou o valor original, sem
# detalhe do material.
#
# Vive aqui, e nao em modulo proprio, porque o formato e o nome do gateway sao
# exatamente o que este arquivo existe para concentrar.
# ---------------------------------------------------------------------------

ENC_PREFIX = "enc:v1:"
ENC_CONTEXT_SALT = b"omniroute-field-encryption-v1"


def _aes():
    """AES da pycryptodome, importada na hora do uso; None quando ausente.

    Importar no topo derrubaria a coleta de qualquer ambiente que rode o
    pacote a partir do codigo-fonte sem instalar as dependencias. Sem a
    biblioteca o modulo se comporta como antes desta evolucao: o valor cifrado
    segue intacto e o painel o trata como "nao verificavel daqui".
    """

    try:
        from Crypto.Cipher import AES
    except ImportError:
        return None
    return AES


# O scrypt custa de propósito (medido: 12,5 s para decifrar 50 conexões, uma
# derivação por campo). A chave derivada depende só de (chave, sal), então fica
# em memória: o processo já guarda a própria chave no ambiente.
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


# Arquivos onde o gateway persiste os segredos que ele mesmo gera no primeiro
# boot, na pasta do banco (modo 0600). Quando STORAGE_ENCRYPTION_KEY chega vazia
# ao gateway, a chave que cifra o banco existe SÓ num deles: `server.env` no
# gateway original, `.env` no heterion-router (medido na versão 0.1.0).
GATEWAY_SECRET_FILES = ("server.env", ".env")

SOURCE_ENVIRONMENT = "ambiente (STORAGE_ENCRYPTION_KEY)"
SOURCE_NONE = "nenhuma"


def _value_from_file(raw: str) -> str:
    """O valor como o gateway o lê: sem as aspas e sem o comentário do fim da linha."""
    value = raw.strip()
    if value.startswith("#"):
        return ""
    quoted = re.match(r"""^(['"])(.*)\1\s*(?:#.*)?$""", value)
    if quoted:
        return quoted.group(2)
    return re.split(r"\s#", value, maxsplit=1)[0].strip()


def encryption_key(db_path: Optional[str] = None) -> Tuple[str, str]:
    """Chave de cifra em uso e de onde ela veio: `(valor, origem)`.

    O ambiente vence quando preenchido. Vazio, vale a linha
    `STORAGE_ENCRYPTION_KEY=<valor>` do arquivo de segredos que o gateway grava
    ao lado do banco. A origem é texto para o log; o valor nunca vai a log.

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
            # utf-8-sig: um editor que grava BOM não pode esconder a primeira linha.
            with open(path, "r", encoding="utf-8-sig") as file_path:
                rows = file_path.read().splitlines()
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError) as error:
            reason = getattr(error, "strerror", None) or type(error).__name__
            unreadable = unreadable or f"{path} existe, mas não pôde ser lido: {reason}"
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
    """Decifra um valor `enc:v1:`; None quando não decifra (nunca levanta).

    Valores fora do formato passam intactos (passthrough), como o próprio
    gateway faz quando a chave está ausente.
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
    """Atalho: decifra quando cifrado; devolve o original quando ilegível."""

    result = decrypt(value, secret=secret)
    return result if result is not None else value


def encrypt(value: str, *, secret: str | None = None) -> str:
    """Cifra no formato `enc:v1:`; sem chave, devolve o original (passthrough)."""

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
    """True quando o banco tem credencial cifrada e a chave em uso não decifra NENHUMA.

    É a única prova disponível quando a linha a regravar está em claro: se o
    gateway cifra (há `enc:v1:` na tabela) e a chave em uso não abre nada do que
    ele cifrou, ela não é a dele -- e o que fosse gravado com ela (ou em claro,
    sem chave nenhuma) o gateway não leria como o resto. Sem valor cifrado na
    tabela não há o que desmentir: é o banco legado, que aceita texto em claro.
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
# Banco do gateway: leitura e mutação segura do SQLite
# ---------------------------------------------------------------------------

def _db_uri(db_path: str, mode: str) -> str:
    """URI do SQLite com modo explícito (`ro` ou `rw`): nenhum dos dois cria o arquivo."""
    return "file:" + urllib.parse.quote(os.path.abspath(db_path)) + f"?mode={mode}"


def get_db_connection(db_path: str) -> sqlite3.Connection:
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"Banco SQLite do gateway não encontrado em: {db_path}")
    # `sqlite3.connect(caminho)` cria um arquivo vazio quando ele não existe. Se
    # o arquivo sumir entre a conferência acima e esta linha, o modo `rw` falha
    # em vez de deixar um storage.sqlite vazio no volume do gateway.
    conn = sqlite3.connect(_db_uri(db_path, "rw"), uri=True, timeout=15.0)
    conn.row_factory = sqlite3.Row
    return conn


# Colunas de provider_connections que este módulo usa SEM conferir antes se
# existem: `id` e `provider` na leitura (get_all_connections); `expires_at` e
# `updated_at` em normalize_expiry_format; `access_token`, `refresh_token`,
# `expires_at`, `test_status` e `updated_at` em update_connection. As demais
# (provider_specific_data, last_tested, rate_limited_until...) só são escritas
# depois de um PRAGMA table_info, então a falta delas não quebra nada.
REQUIRED_COLUMNS = (
    "id",
    "provider",
    "access_token",
    "refresh_token",
    "expires_at",
    "test_status",
    "updated_at",
)

# Arquivos de estado da reescrita em Rust do gateway (omniroute-rust). Ela não
# tem SQLite: o estado são fotografias JSON na pasta de dados, regravadas
# inteiras a partir da memória. Nenhum destes nomes é escrito por este painel.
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
    """Arquivos de estado JSON presentes na pasta do banco (só olha, não abre)."""
    folder = os.path.dirname(os.path.abspath(db_path))
    return [name for name in JSON_STATE_FILES if os.path.isfile(os.path.join(folder, name))]


def db_not_created_yet(db_path: str) -> bool:
    """True só no estado normal de uma stack recém-subida: o arquivo não existe ainda.

    Pasta ilegível e gateway que guarda o estado em JSON não são espera: são
    recusa, e quem explica é `banco_utilizavel`.
    """
    try:
        os.stat(db_path)
    except FileNotFoundError:
        return not _json_state_file(db_path)
    except OSError:
        return False
    return False


def db_is_writable(db_path: str) -> bool:
    """Se este processo consegue ler E gravar o banco: sem isso nenhum ciclo conclui.

    E a pergunta do ``/healthz``. Um banco legivel e nao gravavel (o caso do
    ``user:`` diferente do uid do gateway) lista conexoes no ``--status`` e
    falha em toda escrita; dizer "saudavel" ali escondia o defeito.
    """
    return os.access(db_path, os.R_OK | os.W_OK)


def db_is_usable(db_path: str) -> Tuple[bool, str]:
    """Diz se o arquivo em `db_path` é um banco que este sincronizador sabe ler e gravar.

    Devolve `(True, "")` ou `(False, motivo)`. NUNCA cria nem modifica nada: o
    arquivo é aberto em modo somente leitura e só o schema é consultado. O
    motivo é uma frase completa, pronta para o log, e nunca traz credencial.

    Existe porque o nome `storage.sqlite` e a tabela `provider_connections` não
    são exclusivos deste gateway: o gomniroute (Go) usa os dois com `id INTEGER`
    e `expires_at` em segundos, e um ciclo contra ele regravava colunas
    numéricas com texto ISO. Na dúvida, não se escreve.
    """
    folder = os.path.dirname(os.path.abspath(db_path))
    try:
        owner = os.stat(db_path).st_uid
    except FileNotFoundError:
        json_state = _json_state_file(db_path)
        if json_state:
            return False, (
                f"Este gateway guarda o estado em arquivos JSON ({', '.join(json_state)} em {folder}) "
                f"e não tem storage.sqlite: o {PRODUCT_NAME} não funciona com ele."
            )
        return False, f"Banco SQLite do gateway não encontrado em: {db_path}."
    except OSError as error:
        try:
            folder_owner = str(os.stat(folder).st_uid)
        except OSError:
            folder_owner = "desconhecido"
        return False, (
            f"Sem permissão para acessar {db_path}: este processo roda com uid {os.getuid()} "
            f"e a pasta {folder} pertence ao uid {folder_owner} ({error.strerror or error})."
        )

    if not os.access(db_path, os.R_OK):
        return False, (
            f"Sem permissão para ler {db_path}: este processo roda com uid {os.getuid()} "
            f"e o arquivo pertence ao uid {owner}."
        )

    # Somente leitura, e sem deixar rastro: num banco em WAL que ninguém tem
    # aberto, até um leitor faz o SQLite criar `-shm` e `-wal` ao lado. Sem
    # `-wal` no disco não há nada fora do arquivo principal para ler, e
    # `immutable=1` lê só ele, sem criar arquivo nenhum. Com `-wal` presente (o
    # gateway está no ar) os dois já existem e a leitura comum os aproveita.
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
            return False, f"{db_path} não é um banco SQLite ({error})."
        return False, f"Não foi possível abrir {db_path} como banco SQLite: {error}."
    finally:
        if conn is not None:
            conn.close()

    defect = ""
    if not columns:
        defect = "falta a tabela provider_connections"
    for name in REQUIRED_COLUMNS if columns else ():
        if name not in columns:
            defect = f"falta a coluna provider_connections.{name}"
            break
        # O gateway grava UUID em texto. `id INTEGER` é a marca de outro
        # projeto com o mesmo nome de tabela.
        kind = columns[name].upper()
        if name == "id" and ("INT" in kind or not any(t in kind for t in ("CHAR", "CLOB", "TEXT"))):
            defect = (
                f"a coluna provider_connections.id é {columns[name] or 'sem tipo'} "
                "e deveria ser TEXT"
            )
            break
    if defect:
        return False, (
            f"{db_path} não tem o schema do {GATEWAY_NAME}: {defect}. "
            "Projetos como o gomniroute usam o mesmo nome de arquivo com outro schema "
            "e não são suportados."
        )
    return True, ""


# O `/healthz` responde sem sessão: a resposta vale por alguns segundos, para que
# repeti-lo não abra o SQLite a cada pedido.
READINESS_TTL_SECONDS = 5.0
_readiness: Dict[str, Tuple[float, bool]] = {}


def db_is_ready(db_path: str) -> bool:
    """Se o banco é deste gateway e pode ser gravado, com a resposta guardada por pouco tempo."""
    now = time.monotonic()
    cached = _readiness.get(db_path)
    if cached is None or now - cached[0] >= READINESS_TTL_SECONDS:
        ready = bool(db_path) and db_is_usable(db_path)[0] and db_is_writable(db_path)
        cached = _readiness[db_path] = (now, ready)
    return cached[1]


def detect_connection_table(conn: sqlite3.Connection) -> str:
    """Detecta se o gateway utiliza a tabela provider_connections ou providerConnections."""
    c = conn.cursor()
    c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('provider_connections', 'providerConnections')")
    row = c.fetchone()
    if row:
        return row[0]
    return "provider_connections"


def _decode_json(value: Any) -> Optional[Dict[str, Any]]:
    """Le uma coluna JSON tolerando texto vazio, NULL e dicionario ja decodificado."""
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
    """Se uma coluna JSON pode ser regravada sem perder o que o gateway pôs lá.

    Vazia, NULL ou um objeto JSON: pode. Qualquer outra coisa (texto que não é
    JSON, uma lista, um formato que esta versão não conhece) fica como está --
    regravar seria trocar por `{...}` um conteúdo que não foi lido.
    """
    return not value or _decode_json(value) is not None


def _attach_egress(conn: sqlite3.Connection, connections: List[Dict[str, Any]]) -> None:
    """Resolve, por conexao, qual saida de rede o gateway usaria.

    O vinculo vive em ``proxy_assignments`` com ``scope='account'`` e
    ``scope_id`` igual ao id da conexao; o proxy em si esta em
    ``proxy_registry``. Tudo em uma consulta so, e em silencio quando a
    instalacao e antiga demais para ter essas tabelas.

    Somente leitura: nada aqui escreve no banco.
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
            "SELECT a.scope_id, COALESCE(NULLIF(r.name,''), r.host || ':' || r.port) AS saida "
            "FROM proxy_assignments a JOIN proxy_registry r ON r.id = a.proxy_id "
            "WHERE a.scope = 'account' AND a.scope_id IS NOT NULL "
            "ORDER BY a.position ASC"
        ):
            # position ASC e o primeiro vence: e a saida que a rotacao entrega
            # quando o escopo tem um unico proxy vinculado.
            bindings.setdefault(str(row[0]), str(row[1]))

        for c in connections:
            egress = bindings.get(c["id"])
            if egress:
                c["egressProxy"] = egress
    except sqlite3.Error:
        # Schema mais antigo ou banco em uso por outro processo: a coluna de
        # saida simplesmente nao aparece, sem derrubar a listagem inteira.
        return


def get_all_connections(db_path: str) -> List[Dict[str, Any]]:
    """Carrega todas as conexões cadastradas no gateway."""
    conn = get_db_connection(db_path)
    # Ambiente ou, com ele vazio, o server.env do gateway ao lado do banco.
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

            # Normalização de nomes de colunas relacionais
            provider = item.get("provider", "")
            name = item.get("name") or item.get("display_name") or provider
            access_token = item.get("access_token") or item.get("accessToken")
            refresh_token = item.get("refresh_token") or item.get("refreshToken")
            api_key = item.get("api_key") or item.get("apiKey")
            expires_at = item.get("expires_at") or item.get("expiresAt")
            # Sem default: uma coluna vazia significa "ninguém testou", não
            # "está saudável". Inventar "active" na leitura fazia o valor voltar
            # ao banco no fim do ciclo, e o sincronizador passava a afirmar ao
            # gateway uma saúde que nunca mediu — o mesmo defeito de marcar
            # "invalid" o que não conseguiu ler, só que na direção oposta.
            test_status = item.get("test_status") or item.get("testStatus")

            # Se houver campo JSON 'data' (o formato do gateway irmao), funde os campos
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

            # Credenciais em repouso sao cifradas pelo gateway (enc:v1). A leitura
            # decifra com STORAGE_ENCRYPTION_KEY; o que nao decifra (sem chave,
            # sem a biblioteca ou adulterado) volta intacto, e continua sendo
            # tratado como "nao verificavel daqui". Nenhum caminho joga o
            # material em log.
            access_token = decrypt_if_needed(access_token, secret=key) if access_token else access_token
            refresh_token = decrypt_if_needed(refresh_token, secret=key) if refresh_token else refresh_token
            api_key = decrypt_if_needed(api_key, secret=key) if api_key else api_key

            # Uma linha fora do formato (BLOB ou número onde o gateway grava
            # texto, provedor vazio) não derruba a leitura das outras: ela sai
            # com `defeito` preenchido e sem a credencial que não é texto, e
            # quem consome decide -- o ciclo a pula, o --status a mostra.
            defect = None
            if not isinstance(provider, str) or not provider.strip():
                defect = "provider vazio ou que não é texto"
            for column, value in (
                ("access_token", access_token), ("refresh_token", refresh_token), ("api_key", api_key)
            ):
                if value is not None and not isinstance(value, str):
                    defect = f"{column} é {type(value).__name__}, não texto"
            if defect:
                access_token, refresh_token, api_key = (
                    value if isinstance(value, str) else None for value in (access_token, refresh_token, api_key)
                )
            provider = provider if isinstance(provider, str) else ""
            name = str(name) if name not in (None, "") else provider

            # provider_specific_data e onde o gateway guarda baseUrl e afins.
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
                # Conta que o operador desligou no gateway (is_active = 0). Sem a
                # coluna, vale o padrão do próprio gateway: ligada.
                "isActive": str(active).strip().lower() not in ("0", "false"),
                # Campos de saude, projetados um a um. A linha crua do banco NAO
                # e devolvida: ela carrega access_token, refresh_token e api_key,
                # e qualquer consumidor que a serializasse por engano publicaria
                # as tres coisas de uma vez.
                "providerSpecificData": specific,
                "baseUrl": (specific or {}).get("baseUrl") or (specific or {}).get("baseURL"),
                "discoveredModels": (specific or {}).get("discoveredModels")
                or extra.get("discoveredModels")
                or [],
                "credentialState": (specific or {}).get("credentialState")
                or extra.get("credentialState"),
                "lastTested": item.get("last_tested") or extra.get("lastTested"),
                # Renovar e verificar são eventos diferentes. Sem projetar este
                # campo, "última renovação" no painel caía para o horário da
                # última verificação e um token parado há dias parecia recém
                # renovado a cada ciclo.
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
                # Saida de rede: interruptores por conexao do proprio gateway.
                # O vinculo em si vem de proxy_assignments, resolvido abaixo.
                "proxyEnabled": bool(item.get("proxy_enabled")),
                "perKeyProxyEnabled": bool(item.get("per_key_proxy_enabled")),
                "egressProxy": None,
            })

        _attach_egress(conn, result)
        return result
    finally:
        conn.close()


def to_iso_utc(epoch_ms: int) -> str:
    """Converte epoch em milissegundos para o ISO-8601 em UTC que o gateway grava nativamente."""
    return (
        datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


# Estados em que o gateway estaciona a conta de propósito
# (open-sse/utils/parkedStatus.ts, TERMINAL_TEST_STATUSES): roteamento e
# varredura a pulam até alguém intervir. Um token renovado ou uma sonda nossa
# não provam que o motivo acabou.
TERMINAL_STATUSES = ("banned", "expired", "deactivated", "credits_exhausted")

# O que o gateway zera junto quando ele mesmo declara a conta saudável depois de
# renovar o token (src/lib/tokenHealthCheck.ts, getRefreshRecoveryUpdate).
# `rate_limited_until` e `backoff_level` ficam de fora de propósito: renovar
# prova que a credencial vale, não que a cota voltou.
ERROR_FIELDS = ("last_error", "last_error_at", "last_error_type", "last_error_source", "error_code")


def _can_mark_active(row: Any, cols: Any) -> bool:
    """Se gravar `test_status = 'active'` desfaz uma decisão do gateway.

    Não pode em estado terminal, nem com trava de rate limit ainda em vigor --
    os mesmos dois casos em que o próprio gateway, ao renovar um token, deixa o
    estado de saúde como está.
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
    """Regrava expires_at em ISO-8601 sem tocar nos tokens.

    A cura de formato acontecia so junto de uma renovacao bem-sucedida. Quando a
    renovacao falha -- refresh token revogado, client_id ausente -- o epoch
    numerico gravado como texto permanecia, e e justamente ele que o gateway
    le com `new Date(...)` e obtem Invalid Date, desligando a propria renovacao
    preventiva. O formato e curado de qualquer jeito.

    `lido` é o valor cru que o ciclo leu. Informado, a linha só é regravada se
    ainda o contiver: se o gateway renovou o token nesse meio-tempo, a
    expiração nova dele não é trocada pela antiga em outro formato.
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
            # O gateway prefere token_expires_at a expires_at. Aqui só se cura
            # formato: a coluna recebe o mesmo ISO quando está vazia ou guarda o
            # mesmo valor torto; uma expiração diferente é do gateway e fica.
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

# Por que update_connection devolveu False. Quem chama precisa distinguir: uma
# chave errada é falha de configuração; uma linha que sumiu não é.
REFUSAL_UNREADABLE = "unreadable"  # a credencial guardada não decifra com a chave em uso
REFUSAL_MISSING = "missing"  # a linha não existe mais
REFUSAL_CHANGED = "changed"  # o gateway regravou os tokens depois da leitura do ciclo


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
    """Atualiza as credenciais normalizadas na tabela detectada.

    Devolve True só quando a linha foi gravada. Em False, `recusa` (se
    informada) recebe o motivo, um dos valores `RECUSA_*`.

    `lidos` é o par (access token, refresh token) que o ciclo leu com
    `get_all_connections`. Informado, a escrita só acontece se a linha ainda
    guardar esses dois valores: o ciclo decide sobre uma foto, e um token que o
    gateway rotacionou depois dela não pode ser trocado pelo da foto -- em
    provedor de refresh token de uso único isso inutiliza a conta.
    """
    conn = get_db_connection(db_path)
    tbl = detect_connection_table(conn)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    # Um banco legado aceita valores em claro. Uma credencial já cifrada só
    # pode ser substituída quando conseguimos validar a chave em uso.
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
            # Linha em claro (ou vazia) não prova chave nenhuma. Antes de cifrar
            # com a chave em uso, ou de gravar em claro sem chave, o resto da
            # tabela é consultado: na dúvida, não se escreve.
            if not any(is_encrypted(value) for value in previous_data) and _key_contradicted_by_db(
                cursor, tbl, cols, key
            ):
                return refuse(REFUSAL_UNREADABLE)
            if read_rows is not None:
                # Mesma leitura de get_all_connections: decifrado quando dá,
                # vazio e NULL equivalentes.
                current_columns = tuple(
                    (decrypt_if_needed(value, secret=key) if value else None) for value in previous_data
                )
                if current_columns != tuple((value or None) for value in read_rows):
                    return refuse(REFUSAL_CHANGED)
            # Tabela relacional do gateway (provider_connections).
            #
            # expires_at é uma coluna TEXT e o gateway a lê com `new Date(...)`
            # (src/lib/tokenHealthCheck.ts). Um epoch numérico gravado como texto
            # vira Invalid Date -> NaN -> o health check conclui que a conexão não
            # tem expiração conhecida e nunca renova o token preventivamente.
            # Por isso gravamos ISO-8601, o mesmo formato nativo do gateway.
            #
            # test_status precisa ser 'active': é o único valor que o gateway
            # trata como saudável (src/sse/services/auth.ts::clearAccountError e
            # tokenHealthCheck.ts). 'ok' não é reconhecido e faz a conexão parecer
            # estar em estado de erro.
            fields = ["access_token = ?", "refresh_token = ?", "expires_at = ?"]
            values: List[Any] = [access_token, refresh_token, to_iso_utc(expires_at_ms)]
            if "token_expires_at" in cols:
                # O gateway lê `tokenExpiresAt || expiresAt`. Com a coluna antiga
                # no lugar ele renovava de novo a conta recém-renovada aqui.
                fields.append("token_expires_at = ?")
                values.append(to_iso_utc(expires_at_ms))
            if _can_mark_active(current_row, cols):
                fields.append("test_status = 'active'")
                # 'active' com o erro anterior ainda gravado é uma linha que se
                # contradiz; o gateway zera estes campos junto.
                fields.extend(f"{field_name} = NULL" for field_name in ERROR_FIELDS if field_name in cols)
            # O horário da renovação vive no JSON de provider_specific_data:
            # o schema relacional não tem coluna para ele, e sem esse carimbo o
            # painel não distingue "renovado agora" de "apenas verificado".
            if "provider_specific_data" in cols and _json_is_replaceable(current_row["provider_specific_data"]):
                provider_data = _decode_json(current_row["provider_specific_data"]) or {}
                provider_data["lastRefreshAt"] = now_iso
                fields.append("provider_specific_data = ?")
                values.append(json.dumps(provider_data))
            fields.append("updated_at = ?")
            values.extend([now_iso, connection_id])
            cursor.execute(f"UPDATE {tbl} SET {', '.join(fields)} WHERE id = ?", values)
        elif "data" in cols:
            # Formato compatível com JSON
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
            # 'active' é o valor que dispara o reset de estado de saúde no
            # o gateway irmao (resetHealthStateOnActivation em connectionsRepo.js);
            # 'ok' só é reconhecido pela UI e não limpa travas de erro.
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
) -> bool:
    """Grava o resultado de uma sondagem, sem tocar em token nenhum.

    Antes disto o provider devolvia `testStatus`, `credentialState` e o catalogo
    descoberto, e o motor jogava tudo fora: o painel recarregava a linha antiga e
    nunca mostrava que uma chave havia sido recusada nem que a instancia local
    estava fora do ar.

    Só escreve em coluna que existe no banco — o schema do gateway evolui entre
    versões, e uma instalação mais antiga não pode quebrar por causa disso.

    Só grava o que muda, e devolve True apenas quando regravou a linha. Um
    veredito igual ao que já está lá não toca em nada: cada UPDATE dispara os
    gatilhos do gateway e avança `updated_at` sem informação nova. Os carimbos
    (`last_tested`, `credentialCheckedAt`) marcam, portanto, quando o veredito
    mudou. `last_health_check_at` nunca é escrito: é por ele que o gateway
    agenda a própria varredura.
    One exception: a "valid" verdict confirmed after the gateway recorded an
    error is stamped again, so that it reads as the newer of the two.

    Estado terminal do gateway (`ESTADOS_TERMINAIS`) não é trocado por nada
    daqui. `trava_lida` é o `rate_limited_until` que o ciclo leu: informado, a
    trava só sai se ainda for aquela.
    """
    conn = get_db_connection(db_path)
    try:
        tbl = detect_connection_table(conn)
        cursor = conn.cursor()
        # Ler, comparar e gravar na mesma transação: o gateway escreve nesta
        # linha a qualquer momento.
        cursor.execute("BEGIN IMMEDIATE")
        cols = {c[1] for c in cursor.execute(f"PRAGMA table_info({tbl})")}
        now_iso = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        row = cursor.execute(f"SELECT * FROM {tbl} WHERE id = ?", (connection_id,)).fetchone()
        if row is None:
            return False

        # Coluna -> valor desejado. Só vira UPDATE o que difere do que está lá.
        new_value: Dict[str, Any] = {}
        terminal = (
            "test_status" in cols
            and str(row["test_status"] or "").strip().lower() in TERMINAL_STATUSES
        )

        if test_status and "test_status" in cols:
            allowed = _can_mark_active(row, cols) if test_status == "active" else not terminal
            if allowed:
                new_value["test_status"] = test_status
        if new_value.get("test_status") == "active":
            # 'active' com o erro anterior ainda gravado é uma linha que se
            # contradiz; o gateway zera estes campos junto. Quem chama costuma
            # devolver em `last_error` o erro que leu da própria linha: ele
            # não pode sobreviver à declaração de saúde.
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

        # credentialState e o catalogo local nao tem coluna propria: vao para o
        # JSON de provider_specific_data, preservando o que ja estava la.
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

        # Só um veredito de sondagem que mudou carimba last_tested; tirar uma
        # trava vencida, logo abaixo, não é teste de coisa nenhuma.
        if fields and "last_tested" in cols:
            fields.append("last_tested = ?")
            values.append(now_iso)

        if (
            clear_rate_limit
            and "rate_limited_until" in cols
            and row["rate_limited_until"] is not None
            and (read_lock is None or row["rate_limited_until"] == read_lock)
        ):
            fields.append("rate_limited_until = NULL")

        # Schema de coluna JSON única (o formato que o gateway irmao usa e que
        # este aceita em instalações migradas). Sem este ramo a sondagem
        # era descartada inteira nessas bases: não há `test_status` nem
        # `provider_specific_data` para receber os campos acima, e a função
        # saía por `if not campos` como se não houvesse nada a gravar.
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
                    # Coluna corrompida ou em formato inesperado: seguimos com o
                    # dicionário vazio e regravamos a linha com os campos de
                    # saúde. Abortar aqui faria uma linha ilegível bloquear para
                    # sempre a gravação da sondagem — justamente na conexão que
                    # mais precisa ser diagnosticada.
                    pass
            if test_status:
                d["testStatus"] = test_status
            if credential_state == "":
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
            d["lastTested"] = now_iso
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


# Colunas de ``api_keys`` que o painel tem permissao de ler.
#
# A lista existe para ser uma lista: ``SELECT *`` nesta tabela traria ``key``
# (o segredo em claro), ``key_hash`` e ``key_prefix``. O prefixo tambem e
# segredo -- e um pedaco do proprio token -- e por isso NAO esta aqui. Quem
# identifica a chave na tela e o ``name``; sem nome, o ``id`` (um UUID, que nao
# abre porta nenhuma).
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

# Namespace do ``key_value`` onde o gateway guarda o catalogo sincronizado.
MODELS_NAMESPACE = "syncedAvailableModels"


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (name,)
    )
    return cursor.fetchone() is not None


def _json_list(value: Any) -> List[Any]:
    """Le uma coluna JSON que deveria ser um array, tolerando lixo e NULL."""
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
    """Chaves virtuais emitidas pelo gateway (tabela ``api_keys``).

    Todo gateway da familia emite chave virtual -- e o token que o cliente
    apresenta no lugar da credencial do provedor -- e o painel precisa mostrar
    quais existem, ate quando valem e se ainda estao aceitas.

    Somente leitura, e somente das colunas de COLUNAS_SEGURAS_DE_CHAVE: o
    material do token nunca sai do banco.

    Instalacao antiga sem a tabela devolve lista vazia, do mesmo jeito que
    ``get_all_combos`` faz com ``combos``: o cartao aparece com o estado vazio
    em vez de derrubar a pagina inteira.
    """
    conn = get_db_connection(db_path)
    try:
        if not _table_exists(conn, "api_keys"):
            return []

        # So pede o que a instalacao realmente tem: o schema do gateway cresce
        # entre versoes, e uma coluna ausente faria a consulta inteira falhar.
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
                # Colunas ausentes viram o padrao do proprio gateway: chave
                # ativa e nao banida. Assumir o contrario pintaria de vermelho
                # toda chave de uma instalacao antiga.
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
    """Modelos que o gateway conhece, um por linha, com a conexao que os serve.

    Este gateway NAO tem tabela de modelos. O catalogo que ele publica em
    ``/v1/models`` e montado em tempo de requisicao a partir de um registro
    estatico somado ao que cada conexao sincronizou -- e essa segunda metade, a
    unica que descreve esta instalacao, mora em ``key_value``, no namespace
    ``syncedAvailableModels``, com a chave no formato ``<provedor>:<id da
    conexao>`` e um array JSON por valor.

    E dai que se le, e nao do ``/v1/models``: a rota HTTP exige uma chave de API
    do proprio gateway, que o sincronizador nao tem e nao deveria passar a ter
    so para desenhar uma tabela. O banco ja esta aberto aqui.
    """
    conn = get_db_connection(db_path)
    try:
        if not _table_exists(conn, "key_value"):
            return []

        result: List[Dict[str, Any]] = []
        for key, value in conn.execute(
            "SELECT key, value FROM key_value WHERE namespace = ?", (MODELS_NAMESPACE,)
        ):
            # ``<provedor>:<id da conexao>`` -- o id e um UUID com hifens, nunca
            # com dois-pontos, entao o primeiro separador e o unico.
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
        # ``key_value`` existe mas esta em uso ou em formato inesperado: o cartao
        # cai para o estado vazio em vez de levar o painel junto.
        return []
    finally:
        conn.close()


def _step_target(step: Any) -> Optional[str]:
    """Um passo de combo como texto, do jeito que o próprio gateway o nomeia.

    Segue `getComboStepTarget` (src/lib/combos/steps.ts): o modelo de um passo
    `model`, o nome do combo de um `combo-ref`, e `provedor/padrão` de um
    `provider-wildcard` (padrão `*` quando ausente). Um passo antigo, gravado só
    como texto, já é o alvo.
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
    """Carrega combos cadastrados no gateway se a tabela existir."""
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
                    # NULL ou JSON que não é lista: quem consome conta e fatia.
                    models = []
            else:
                # Neste gateway não há coluna `models`: os passos ficam no JSON
                # da coluna `data`, um objeto por passo. Lendo só a coluna, todo
                # combo aparecia com 0 modelos.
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
# Descoberta de credenciais locais no host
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
    Localiza e extrai credenciais de ferramentas e CLIs instaladas no host.
    Funciona tanto executando nativamente no host quanto dentro do container
    com o diretório montado em HOST_HOME (ex: /host).
    """

    def __init__(self, host_home: Optional[str] = None, extra_paths: Optional[List[str]] = None):
        self.host_home = self._resolve_host_home(host_home)
        self.extra_paths = extra_paths or []
        # Pasta informada que não existe (volume não montado, caminho digitado
        # errado): nada é descoberto, nem nos caminhos fixos do container.
        self.no_host = not os.path.isdir(self.host_home)

    @staticmethod
    def _resolve_host_home(override: Optional[str] = None) -> str:
        # Um HOST_HOME informado vale como está, exista ou não. Trocar em
        # silêncio um caminho que não existe pelo HOME do processo lia
        # credenciais de uma pasta que o operador não indicou.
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
        """Descobre tokens do Google Antigravity / Gemini CLI.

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
        """Descobre configurações e contas do Claude Code CLI e Anthropic."""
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
        """Descobre credenciais do GitHub CLI e Copilot."""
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
        """Descobre credenciais OpenAI e Codex."""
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
        """Descobre credenciais AWS Kiro."""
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
        """Descobre configurações e chaves Codeium / Windsurf."""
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
        """Varre todos os provedores suportados no host."""
        return {
            "google": self.discover_google(),
            "claude": self.discover_claude(),
            "github": self.discover_github(),
            "codex": self.discover_codex_openai(),
            "kiro": self.discover_kiro(),
            "codeium": self.discover_codeium(),
        }

    def get_credential_for_provider(self, provider: str) -> Optional[Dict[str, Any]]:
        """Busca credencial correspondente a um provedor do gateway."""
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
# Provedores: renovação, sondagem e saneamento por tipo de conexão
# ---------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """O 3xx volta como erro: um token que outro endereço devolva nunca é gravado."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def open_without_redirect(req: urllib.request.Request, timeout: float) -> Any:
    """O `urlopen` das renovações, sem seguir redirecionamento."""
    return _OPENER.open(req, timeout=timeout)


class GoogleProvider:
    """Renovador OAuth para contas Google (Antigravity / Gemini CLI) no gateway."""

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
            return False, None, "client_id ou client_secret não configurado no ambiente nem encontrado em shared.js"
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
            err_body = e.read().decode("utf-8", errors="replace")[:300]
            return False, None, f"HTTP {e.code}: {err_body}"
        except Exception as e:
            return False, None, str(e)


class GenericOAuthProvider:
    """Monitor e sincronizador OAuth genérico do gateway (Claude, GitHub, Codex, Kiro)."""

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

        # 1. Verifica se há credencial local descoberta no host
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
                # Só o achado: quem grava é o motor, e só ele sabe se gravou.
                messages.append(f"Token do host difere do gravado no gateway ({src})")
                return True, res, messages

        # 2. Avaliação de expiração
        from .normalizer import parse_expiry_to_ms
        exp_ms = parse_expiry_to_ms(conn.get("expiresAt"))
        if not exp_ms:
            messages.append("Conexão OAuth sem registro temporal de expiração")
            return False, None, messages

        rem = int((exp_ms - now_ms) / 1000)
        if rem > margin_seconds:
            messages.append(f"Token válido por mais {rem // 60} min ({rem}s)")
            return False, None, messages

        # 3. Tentativa de refresh
        refresh_token = conn.get("refreshToken")
        token_url = self.KNOWN_TOKEN_URLS.get(provider.lower())
        client_id = os.environ.get(f"{provider.upper()}_CLIENT_ID")
        client_secret = os.environ.get(f"{provider.upper()}_CLIENT_SECRET")

        if is_encrypted(refresh_token):
            # Ainda cifrado significa que a chave em uso não o decifrou. Mandar
            # esse texto ao provedor só renderia uma recusa, e entregaria a um
            # terceiro um material que não é a credencial.
            messages.append(
                "Refresh token cifrado (enc:v1) que a chave em uso não decifra: nada foi enviado ao provedor"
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
                            # Nulo ou vazio na resposta não apaga o que está em uso.
                            "refreshToken": data.get("refresh_token") or refresh_token,
                            "expiresAt": now_ms + (exp_in * 1000),
                        }
                        messages.append(f"Token OAuth renovado com sucesso ({exp_in}s)")
                        return True, res, messages
            except Exception as e:
                messages.append(f"Refresh remoto retornou: {e}")

        messages.append(f"Token próximo da expiração ({rem}s restantes)")
        return False, None, messages


class ApiKeyProvider:
    """Gerenciador e sanitizador para conexões de API Key no gateway."""

    def __init__(
        self,
        discovery: Optional[Any] = None,
        validate_credentials: bool = False,
        validation_timeout: float = DEFAULT_TIMEOUT_SECONDS,
        opener: Optional[Any] = None,
    ):
        self.discovery = discovery
        # Desligado por padrão: montar o provider não pode gerar tráfego de saída.
        self.validate_credentials = validate_credentials
        self.validation_timeout = validation_timeout
        self.opener = opener

    def can_handle(self, conn: Dict[str, Any]) -> bool:
        # Uma instancia local carrega uma chave de fachada, entao `hasApiKey`
        # sozinho tambem casaria com ela. Como o motor consulta este provider
        # antes do LocalProvider, o catalogo local nunca seria descoberto -- e
        # por isso que o Ollama local aparecia sem modelo nenhum no painel.
        return bool(conn.get("hasApiKey")) and not LocalProvider.is_local_connection(conn)

    def check_and_refresh(self, conn: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]], List[str]]:
        messages = []
        # `modified` decide se vale gravar; `renewed` decide se conta como
        # renovacao no resumo do ciclo. Carimbar o horario de uma verificacao
        # muda a linha, mas nao renovou credencial nenhuma -- e contar isso
        # inflava o "N renovadas" do cron.
        modified = False
        renewed = False
        res = dict(conn)
        provider = conn.get("provider", "")

        # 1. Verifica se há chave de API mais recente no host
        if self.discovery:
            local = self.discovery.get_credential_for_provider(provider)
            if (
                local
                and local.get("apiKey")
                and local.get("apiKey") != conn.get("apiKey")
                # Chave guardada que não se decifra não pode ser comparada:
                # "diferente" seria sempre verdade.
                and not is_encrypted(conn.get("apiKey"))
            ):
                # A chave do host NÃO entra em `res`: ela não é gravada, e a sonda
                # logo abaixo tem de testar a chave que o gateway usa. Sondar a
                # do host gravava o veredito dela na linha do gateway e a mandava
                # ao endereço (baseUrl) de uma conexão que nunca foi dela.
                modified = True
                renewed = True
                src = local.get("source_path", "host")
                messages.append(f"Chave de API do host difere da gravada no gateway ({src})")

        # 2. Pergunta ao provedor se a chave ainda é aceita. Antes daqui a conexão
        # era declarada "operacional e ativa" sem nenhuma verificação.
        if self.validate_credentials:
            record = ConnectionRecord.from_row(res)
            result = check_connection(
                record, timeout=self.validation_timeout, opener=self.opener
            )
            res.update(result.to_dict())
            modified = True

            if result.state == STATE_VALID:
                res["testStatus"] = "active"
                # Um 4xx que nao seja 401/403 continua provando que a
                # autenticacao passou -- a sonda manda corpo vazio de
                # proposito, e o provedor so chega a reclamar do corpo depois
                # de aceitar a chave. Dizer apenas "aceita (HTTP 400)" fazia a
                # tela parecer errada; a frase agora explica o que o numero
                # significa.
                messages.append(
                    f"Autenticação aceita pelo provedor ({result.detail})"
                    if result.detail and "200" in str(result.detail)
                    else f"Autenticação aceita pelo provedor; a sondagem em si foi recusada ({result.detail})"
                )
            elif result.state == STATE_INVALID:
                # The gateway's own words for a refused key.
                res["testStatus"] = "error"
                res["lastError"] = f"API key rejected by the provider ({result.detail})"
                res["lastErrorType"] = "upstream_auth_error"
                messages.append(f"Chave RECUSADA pelo provedor ({result.detail})")
            elif result.state == STATE_RATE_LIMITED:
                messages.append(f"Provedor aplicou rate limit na validação ({result.detail})")
            elif result.state == STATE_UNREACHABLE:
                messages.append(f"Chave não verificada: {result.detail}")
            else:
                messages.append(result.detail or "Credencial não verificável")
        elif conn.get("credentialState"):
            # The check is off: the old verdict would stay on screen for ever.
            res["credentialState"] = ""
            modified = True

        if not messages:
            messages.append("Chave de API inalterada")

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
        """Classificacao de "local" compartilhada, para os providers nao brigarem."""
        provider = str(conn.get("provider", "")).lower()
        address = cls._base_url(conn)
        if address:
            # Endereco declarado decide sozinho. O marcador "ollama" tambem casa
            # com a conta hospedada em https://ollama.com/v1, e trata-la como
            # local mandaria o sincronizador sondar um catalogo que nao existe
            # ali, alem de tirar a conexao do caminho de validacao de chave.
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
        # Sem token e sem chave nao ha o que outro provider faca com a conexao.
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

            # Chegar aqui significa resposta HTTP valida e JSON parseavel: o
            # servico esta de pe, tendo modelo ou nao.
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
        """Sonda a instancia local.

        O primeiro elemento e a contagem de renovacao do ciclo: uma sondagem
        nunca renova credencial, entao e sempre False. O dicionario devolvido e
        o que deve ser gravado.
        """
        if is_encrypted(conn.get("apiKey")):
            # A sonda manda a chave no cabeçalho Authorization. Texto cifrado
            # não é a chave: não sai daqui, e sem a chave a sonda não prova nada.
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

        # Erro vazio significa que a instancia respondeu com catalogo vazio --
        # instalacao nova, sem modelo baixado. Esta no ar.
        if not probe_error:
            return (
                False,
                {"discoveredModels": [], "testStatus": "active", **recovered},
                ["Local instance answered with an empty model catalog"],
            )

        # With no catalog response the connection is not assumed healthy: this is
        # exactly the "the local Ollama went down and nobody noticed" case.
        # "unreachable" is not a word of the gateway: it gets "error" and the kind
        # of error, and the panel reads the probe's own verdict.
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
    except Exception:
        code = 0
    return {
        "url": router_url,
        "online": 0 < code < 500,
        "statusCode": code,
        "latencyMs": int((time.time() - started_at) * 1000),
    }
