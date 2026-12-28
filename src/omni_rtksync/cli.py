"""CLI and orchestrator of this synchronizer."""

import argparse
import os
import signal
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from .config import Settings
from .identity import GATEWAY_NAME, PRODUCT_NAME
from .credential_check import (
    STATE_INVALID,
    STATE_UNSUPPORTED,
    STATE_VALID,
    CheckResult,
    check_oauth_token,
    looks_encrypted,
)
from . import legacy
from .logs import earlier_release_log, get_logger, setup_logging
from .prefs import settle_language
from .models import ConnectionRecord
from .cron import CronScheduler
from .gateway import (
    REFUSAL_CHANGED,
    REFUSAL_UNREADABLE,
    db_not_created_yet,
    db_is_writable,
    db_is_usable,
    encryption_key,
    get_all_combos,
    get_all_connections,
    is_encrypted,
    normalize_expiry_format,
    update_connection,
    update_connection_health,
)
from .gateway import HostDiscoveryEngine
from .normalizer import parse_expiry_to_ms, ttl_seconds
from .gateway import ApiKeyProvider, GenericOAuthProvider, GoogleProvider, LocalProvider, same_account
from .web import start_web_server


# Prefixes that describe a failure. Logging everything at INFO made
# LOG_LEVEL=WARNING hide exactly the events that justified the persistent log:
# whoever raised the level to cut noise lost every failure.
ERROR_PREFIXES = {"FAILURE", "ERROR", *legacy.ERROR_TAGS}
WARNING_PREFIXES = {"WARNING", "WARN", *legacy.WARNING_TAGS}


def log_msg(prefix: str, text: str):
    """Records an event in the persistent log (and on stdout, if LOG_TO_STDOUT allows).

    The level follows the prefix: a failure goes out as ERROR, a warning as
    WARNING, the rest as INFO.
    """
    logger = get_logger()
    target = str(prefix).upper()
    # The logger writes the level itself: a tag that repeats it says nothing.
    message = text if target in ("INFO", "ERROR", "WARNING") else f"[{prefix}] {text}"
    if target in ERROR_PREFIXES:
        logger.error(message)
    elif target in WARNING_PREFIXES:
        logger.warning(message)
    else:
        logger.info(message)


# Every per-key refusal has the same cause and the same fix. The wrong fix
# -- making up a new key on a volume that already has data -- leaves the gateway
# itself unable to read what it wrote, so the sentence forbids it.
KEY_GUIDANCE = (
    "STORAGE_ENCRYPTION_KEY must be the gateway's own key: copy the value from "
    "server.env or .env (in the database folder); never set a new value on a volume that already has data"
)


def explain_refusal(refusal: List[str]) -> Tuple[str, str]:
    """Log prefix and sentence for a write that `update_connection` refused."""
    if REFUSAL_UNREADABLE in refusal:
        return "FAILURE", (
            "Nothing was written: the stored credential could not be decrypted with the key in use. "
            + KEY_GUIDANCE
        )
    if REFUSAL_CHANGED in refusal:
        # Not a failure: the gateway refreshed or replaced the token after this cycle
        # read it, and its value is the newest one.
        return "WARNING", "The gateway changed this connection during the cycle: nothing was written"
    return "WARNING", "Nothing was written: the connection no longer exists in the gateway database"


class OmniSyncEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        # The button on the screen and cron call this same instance, and the web server
        # serves each request on a thread. Without this, two concurrent OAuth refreshes
        # can overwrite a freshly rotated token.
        self._sync_lock = threading.Lock()
        # Last database refusal reason already logged: the scheduler repeats the cycle
        # every few minutes, and the same sentence on every cycle would drown the log
        # without saying anything new.
        self._logged_refusal = ""
        # Encryption key source already announced (None = not announced yet).
        self._key_source = None
        self.discovery = HostDiscoveryEngine(
            host_home=settings.host_home,
            extra_paths=settings.credential_paths,
        )
        if self.discovery.no_host:
            log_msg(
                "WARNING",
                f"HOST_HOME points to {self.discovery.host_home}, which does not exist: "
                "no host credential will be discovered",
            )
        self.google_provider = GoogleProvider(credential_paths=settings.credential_paths, discovery=self.discovery)
        self.oauth_provider = GenericOAuthProvider(discovery=self.discovery)
        self.api_provider = ApiKeyProvider(
            discovery=self.discovery,
            validate_credentials=settings.validate_credentials,
            validation_timeout=settings.validation_timeout,
        )
        self.local_provider = LocalProvider()

    def sync_all(self):
        """Runs one full cycle, serialized.

        A manual run from the screen and a scheduled run can never overlap, or two
        concurrent OAuth refreshes overwrite each other's token.
        """
        with self._sync_lock:
            return self._sync_all_locked()

    def _sync_all_locked(self):
        if db_not_created_yet(self.settings.db_path):
            # The gateway creates the database when it is first used. Until then, the file
            # not existing is the NORMAL state of a freshly started stack -- not a failure.
            # Reporting it as an error painted the dashboard red in the first minute of use
            # and taught the operator to ignore the indicator, which is the opposite of what
            # it is for.
            log_msg("INFO", f"Waiting for the gateway to create the database at: {self.settings.db_path}")
            return {"success": True, "waiting_for_gateway": True,
                    "total_connections": 0, "refreshed": 0, "normalized": 0,
                    "combos_synced": 0, "details": [],
                    "timestamp": datetime.now(timezone.utc).isoformat()}

        # Before reading or writing anything: is the file really this gateway's
        # database? A storage.sqlite from another project has the same table with other
        # types, and a cycle against it rewrites what it does not understand.
        usable, reason = db_is_usable(self.settings.db_path)
        if not usable:
            if reason != self._logged_refusal:
                log_msg("FAILURE", f"{reason} Cycle skipped: nothing was written.")
                self._logged_refusal = reason
            return {"success": False, "error": reason,
                    "total_connections": 0, "total": 0, "refreshed": 0, "normalized": 0,
                    "combos_synced": 0, "details": [], "errors": [reason],
                    "timestamp": datetime.now(timezone.utc).isoformat()}
        self._logged_refusal = ""

        # Where the encryption key came from, once (and again if the source changes:
        # the gateway writes server.env on first boot). The value never goes to a log.
        _, origin = encryption_key(self.settings.db_path)
        if origin != self._key_source:
            log_msg("INFO", f"Storage encryption key (enc:v1): source = {origin}")
            self._key_source = origin

        conns = get_all_connections(self.settings.db_path)
        log_msg("INFO", f"Inspecting {len(conns)} connections in the gateway ({self.settings.db_path})...")

        refreshed = 0
        normalized = 0
        now_ms = int(time.time() * 1000)
        details: List[Dict[str, Any]] = []
        errors: List[str] = []

        for c in conns:
            provider = c["provider"]
            cid = c["id"]
            name = c["name"]
            # The screen history consumes this list. Without it, every successful cycle
            # showed up with an empty log and "no cycle has run yet".
            detail: Dict[str, Any] = {
                "id": cid,
                "provider": provider,
                "name": name,
                "actions": [],
            }
            details.append(detail)

            # An account disabled in the gateway (is_active = 0) is left as it is: no
            # refreshing, probing or healing what the operator took out of use.
            if not c.get("isActive", True):
                log_msg("INFO", f"[{provider} · {name}] Connection disabled in the gateway: not refreshed or probed")
                continue

            # A row outside the gateway's format: the reader already said what is wrong.
            # It is not refreshed, probed or written over.
            if c.get("defect"):
                issue_note = f"Row outside the expected format ({c['defect']}): connection skipped, nothing was written"
                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                detail["actions"].append(issue_note)
                errors.append(f"[{provider} · {name}] {issue_note}")
                continue

            # A connection that cannot be handled must not cost the others their cycle:
            # whatever it raises stays with it, in one log line.
            try:
                # Heals the expiry format for ANY OAuth provider, not only for the Antigravity
                # branch. A numeric epoch stored as text is an Invalid Date to the gateway; if
                # the refresh fails — revoked refresh token, missing client credentials — the
                # unreadable value stayed forever in exactly the case where it matters most.
                raw_expiry = str(c.get("expiresAt") or "")
                if raw_expiry.isdigit():
                    healed_expiry = parse_expiry_to_ms(c.get("expiresAt"))
                    if healed_expiry and normalize_expiry_format(
                        self.settings.db_path, cid, healed_expiry, read_value=raw_expiry
                    ):
                        normalized += 1
                        issue_note = "expires_at normalized to ISO-8601"
                        log_msg("STATUS", f"[{provider} · {name}] {issue_note}")
                        detail["actions"].append(issue_note)

                # An expired rate-limit lock is removed before any branch: the provider window
                # has reopened, and that holds for OAuth, key or local connections. Leaving the
                # cleanup inside a single branch kept the mark stored — and the connection
                # yellow — in all the others.
                disabled_attr = parse_expiry_to_ms(c.get("rateLimitedUntil"))
                if disabled_attr is not None and disabled_attr <= int(time.time() * 1000):
                    # Only the lock that was read is removed: if the gateway wrote another one since
                    # then, it is newer than this cycle's decision.
                    if update_connection_health(
                        self.settings.db_path, cid, clear_rate_limit=True, read_lock=c.get("rateLimitedUntil")
                    ):
                        issue_note = "Expired rate-limit lock removed"
                    else:
                        issue_note = "The gateway changed the rate-limit lock during the cycle: nothing was removed"
                    log_msg("STATUS", f"[{provider} · {name}] {issue_note}")
                    detail["actions"].append(issue_note)

                # 1. Google / Antigravity OAuth
                if provider in ("antigravity", "gemini-cli"):
                    # A login on the host counts for its own account only.
                    found = self.google_provider.read_local_credential(provider)
                    local = found
                    if local and not same_account(c, c.get("email"), local):
                        issue_note = "The login found on this host is not this account's: not applied"
                        log_msg("INFO", f"[{provider} · {name}] {issue_note}")
                        detail["actions"].append(issue_note)
                        local = None
                    ref_tok = c.get("refreshToken")
                    if not ref_tok and local:
                        ref_tok = local.get("refresh_token")

                    exp_ms = parse_expiry_to_ms(c.get("expiresAt"))
                    rem_sec = int((exp_ms - now_ms) / 1000) if exp_ms else 0

                    # Asks Google whether the token is still valid, instead of inferring it from
                    # the stored expiry. A revoked token whose stored expiry was still in the
                    # future kept showing as active — which is exactly the case the dashboard
                    # needs to show.
                    if self.settings.validate_credentials and c.get("accessToken"):
                        # A credential encrypted at rest is not an invalid credential: what we hold is
                        # text we do not know how to open. Probing with it only gets a refusal from the
                        # provider, and writing that refusal marked in red, on the gateway's own
                        # dashboard, an account nobody had even tested.
                        if looks_encrypted(c.get("accessToken")):
                            issue_note = "Token encrypted at rest by the gateway: cannot be checked from here"
                            log_msg("INFO", f"[{provider} · {name}] {issue_note}")
                            detail["actions"].append(issue_note)
                            verdict = CheckResult(
                                state=STATE_UNSUPPORTED,
                                detail="Access token is encrypted at rest by the gateway",
                            )
                        else:
                            verdict = check_oauth_token(
                                str(c.get("accessToken")), timeout=self.settings.validation_timeout
                            )

                        if verdict.state == STATE_INVALID:
                            issue_note = f"Access token REFUSED by Google ({verdict.detail})"
                            log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                            detail["actions"].append(issue_note)
                            update_connection_health(
                                self.settings.db_path,
                                cid,
                                test_status="error",
                                credential_state=verdict.state,
                                last_error=f"Access token rejected by Google ({verdict.detail})",
                                last_error_type="upstream_auth_error",
                            )
                            # Refused is a reason to refresh now, not in a while.
                            rem_sec = 0
                        elif verdict.state == STATE_VALID:
                            # Writing only the probe result left behind the `test_status='invalid'` of an
                            # earlier failure, which does not expire by itself. 'active' is the only value
                            # the gateway treats as healthy (clearAccountError), and it is what the
                            # credential has just proved to be.
                            update_connection_health(
                                self.settings.db_path,
                                cid,
                                test_status="active",
                                credential_state=verdict.state,
                            )

                    if rem_sec <= self.settings.refresh_margin or not c.get("accessToken"):
                        if is_encrypted(ref_tok):
                            # Still encrypted: the key in use did not decrypt it. The ciphertext is not the
                            # refresh token and does not leave this place.
                            issue_note = (
                                "Encrypted refresh token (enc:v1) that the key in use cannot decrypt: "
                                "nothing was sent to the provider. " + KEY_GUIDANCE
                            )
                            log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                            detail["actions"].append(issue_note)
                            errors.append(f"[{provider} · {name}] {issue_note}")
                        elif ref_tok:
                            # Antigravity and Gemini CLI are two OAuth clients.
                            env_prefix = provider.upper().replace("-", "_")
                            client_id = (os.environ.get(f"{env_prefix}_CLIENT_ID")
                                         or os.environ.get("GOOGLE_CLIENT_ID", ""))
                            client_secret = (os.environ.get(f"{env_prefix}_CLIENT_SECRET")
                                             or os.environ.get("GOOGLE_CLIENT_SECRET", ""))
                            # A provider's app can serve several accounts, each with its own token.
                            if found:
                                host_id = found.get("client_id") or found.get("clientId")
                                host_secret = found.get("client_secret") or found.get("clientSecret")
                                own_token = local and ref_tok == local.get("refresh_token")
                                compatible = ((not client_id or client_id == host_id)
                                              and (not client_secret or client_secret == host_secret))
                                if host_id and host_secret and (own_token or compatible):
                                    client_id, client_secret = host_id, host_secret
                            if not client_id or not client_secret:
                                data_dir = os.environ.get("DATA_DIR", "/app/data")
                                candidate_files = [
                                    os.path.join(data_dir, "shared.js"),
                                    "/app/data/shared.js",
                                    "/app/open-sse/providers/shared.js",
                                    f"/app/open-sse/providers/registry/{provider}.js",
                                ]
                                for fpath in candidate_files:
                                    if os.path.exists(fpath):
                                        try:
                                            with open(fpath, "r", encoding="utf-8") as f:
                                                content = f.read()
                                            import re
                                            m_id = re.search(r'clientId:\s*["\']([^"\']+)["\']', content)
                                            m_sec = re.search(r'clientSecret:\s*["\']([^"\']+)["\']', content)
                                            if m_id and not client_id:
                                                client_id = m_id.group(1)
                                            if m_sec and not client_secret:
                                                client_secret = m_sec.group(1)
                                            if client_id and client_secret:
                                                break
                                        except Exception:
                                            # Try the next file if this one cannot be read.
                                            pass

                            ok, resp, err = self.google_provider.refresh(ref_tok, client_id, client_secret)
                            if ok and not (
                                isinstance(resp, dict)
                                and isinstance(resp.get("access_token"), str)
                                and resp["access_token"].strip()
                            ):
                                # A 200 response with no access_token: writing it would erase the stored token
                                # and announce a refresh.
                                ok, err = False, "provider response without access_token"
                            if ok and resp:
                                exp_in = ttl_seconds(resp.get("expires_in"), 3599)
                                new_exp_ms = now_ms + (exp_in * 1000)
                                refusal: List[str] = []
                                # Only counts and announces what was actually written.
                                if update_connection(
                                    self.settings.db_path,
                                    cid,
                                    access_token=resp["access_token"],
                                    # Missing, null or empty in the response: what was already in use stays, never
                                    # an empty value on top of it.
                                    refresh_token=resp.get("refresh_token") or ref_tok,
                                    expires_at_ms=new_exp_ms,
                                    read_rows=(c.get("accessToken"), c.get("refreshToken")),
                                    refusal=refusal,
                                ):
                                    refreshed += 1
                                    detail["actions"].append(f"OAuth refreshed ({exp_in}s)")
                                    log_msg("SUCCESS", f"[{provider} · {name}] OAuth refreshed successfully ({exp_in}s)")
                                else:
                                    prefix, issue_note = explain_refusal(refusal)
                                    log_msg(prefix, f"[{provider} · {name}] {issue_note}")
                                    detail["actions"].append(issue_note)
                                    if prefix == "FAILURE":
                                        errors.append(f"[{provider} · {name}] {issue_note}")
                                continue
                            else:
                                issue_note = f"Error refreshing OAuth: {err}"
                                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                                detail["actions"].append(issue_note)
                                errors.append(f"[{provider} · {name}] {issue_note}")
                    else:
                        log_msg("OK", f"[{provider} · {name}] Token valid for {rem_sec // 60} more min")
                    continue

                # 2. Other OAuth providers (Claude, GitHub, Codex, Kiro)
                if self.oauth_provider.can_handle(c):
                    mod, data, notes = self.oauth_provider.check_and_refresh(c, margin_seconds=self.settings.refresh_margin)
                    for note in notes:
                        log_msg("STATUS", f"[{provider} · {name}] {note}")
                        detail["actions"].append(note)
                    if mod and data:
                        refusal = []
                        # `update_connection` returns False when it does not write. Ignoring the return
                        # value made the log say "updated" and "N refreshed" on every pass, with the
                        # database untouched.
                        if update_connection(
                            self.settings.db_path,
                            cid,
                            access_token=data["accessToken"],
                            refresh_token=data.get("refreshToken", c.get("refreshToken", "")),
                            expires_at_ms=data.get("expiresAt", now_ms + 3600000),
                            read_rows=(c.get("accessToken"), c.get("refreshToken")),
                            refusal=refusal,
                        ):
                            refreshed += 1
                            detail["actions"].append("OAuth credentials updated")
                            log_msg("SUCCESS", f"[{provider} · {name}] OAuth credentials updated in storage.sqlite")
                        else:
                            prefix, issue_note = explain_refusal(refusal)
                            log_msg(prefix, f"[{provider} · {name}] {issue_note}")
                            detail["actions"].append(issue_note)
                            if prefix == "FAILURE":
                                errors.append(f"[{provider} · {name}] {issue_note}")
                    continue

                # 3. API key providers (Groq, Mistral, OpenRouter, Gemini, OpenAI, etc.)
                if self.api_provider.can_handle(c):
                    renewed, data, notes = self.api_provider.check_and_refresh(c)
                    for note in notes:
                        log_msg("STATUS", f"[{provider} · {name}] {note}")
                        detail["actions"].append(note)
                    if data and data.get("credentialState") is not None:
                        # The probe result has to go to the database. Without this the dashboard
                        # reloaded the old row and a refused key stayed green on the screen.
                        update_connection_health(
                            self.settings.db_path,
                            cid,
                            test_status=data.get("testStatus"),
                            credential_state=data.get("credentialState"),
                            read_checked_at=c.get("credentialCheckedAt"),
                            last_error=data.get("lastError"),
                            last_error_type=data.get("lastErrorType"),
                            # The expired lock was already removed at the top of the loop, for any kind of
                            # connection. Repeating the decision here would only duplicate the rule in a
                            # single branch.
                        )
                    if renewed:
                        # This synchronizer does not write API keys to the gateway database. Counting
                        # this as a refresh and saying "synced to storage.sqlite" announced a write
                        # that never happened.
                        issue_note = "The host API key was not written: this synchronizer does not write API keys"
                        log_msg("WARNING", f"[{provider} · {name}] {issue_note}")
                        detail["actions"].append(issue_note)
                    continue

                # 4. Local providers (Ollama, local proxies)
                if self.local_provider.can_handle(c):
                    _, data, notes = self.local_provider.check_and_refresh(c)
                    for note in notes:
                        log_msg("STATUS", f"[{provider} · {name}] {note}")
                        detail["actions"].append(note)
                    if data:
                        update_connection_health(
                            self.settings.db_path,
                            cid,
                            test_status=data.get("testStatus"),
                            credential_state=data.get("credentialState"),
                            discovered_models=data.get("discoveredModels"),
                            last_error=data.get("lastError"),
                            last_error_type=data.get("lastErrorType"),
                        )
                    continue

                log_msg("INFO", f"[{provider} · {name}] Connection preserved, nothing pending")
            except sqlite3.Error:
                # A locked or unreadable database is not a defect of this row: it applies to all
                # of them, and whoever called the cycle knows how to report it.
                raise
            except Exception as error:
                # Only the type: an exception message can quote the value that caused it, and
                # here the values are credentials.
                issue_note = f"Connection skipped in this cycle: unexpected error while handling it ({type(error).__name__})"
                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                detail["actions"].append(issue_note)
                errors.append(f"[{provider} · {name}] {issue_note}")

        return {
            "success": not errors,
            "total": len(conns),
            "refreshed": refreshed,
            "normalized": normalized,
            # The per-run history on the screen reads these two fields.
            "details": details,
            "errors": errors,
        }


# The marker says whether there is something to do: an account nobody has checked
# is not an error, and a refused one is not "ok".
STATUS_MARKERS = {
    "active": "[ok]", "no_expiration": "[ok]",
    "expiring_soon": "[!]", "unknown_expiry": "[!]", "rate_limited": "[!]",
    "not_checked": "[-]", "unknown": "[-]", "disabled": "[-]",
}

def print_status(settings: Settings):
    usable, reason = db_is_usable(settings.db_path)
    if not usable:
        print(f"[ERROR] {reason}", file=sys.stderr)
        sys.exit(1)
    try:
        conns = get_all_connections(settings.db_path)
        combos = get_all_combos(settings.db_path)
    except Exception as e:
        print(f"[ERROR] Error querying the SQLite database ({settings.db_path}): {e}", file=sys.stderr)
        sys.exit(1)

    print("\n" + "=" * 74)
    print("[*] OMNIRTKSYNC · OMNIROUTE CONNECTION STATUS")
    print(f"   Database: {settings.db_path}")
    print("=" * 74)

    print(f"\n[*] Registered connections ({len(conns)}):")
    print(f"  {'PROVIDER':<16} {'NAME':<26} {'TYPE':<10} {'STATUS':<10}")
    print("  " + "-" * 72)

    for c in conns:
        kind = "OAuth 2.0" if c["isOAuth"] else ("API Key" if c["hasApiKey"] else "Other")
        state = ConnectionRecord.from_row(c).health_status
        print(f"  {str(c['provider']):<16} {str(c['name'])[:25]:<26} {kind:<10} "
              f"{STATUS_MARKERS.get(state, '[ERROR]')} {state}")
        if c.get("defect"):
            print(f"      [!] row outside the expected format: {c['defect']}")

    if combos:
        print(f"\n[*] Registered combos ({len(combos)}):")
        for cb in combos:
            print(f"  • {cb['name']} ({len(cb['models'])} models)")

    print("\n" + "=" * 74 + "\n")

    # It listed, but no cycle can write: exiting with 0 hid that from a script.
    if not db_is_writable(settings.db_path):
        print(f"[ERROR] The database can be read but not written by this user: {settings.db_path}. "
              "No cycle completes; set `user:` to the gateway's uid.", file=sys.stderr)
        sys.exit(1)


def run_daemon(settings: Settings):
    engine = OmniSyncEngine(settings)
    running = True

    def handle_signal(sig, frame):
        nonlocal running
        print(f"\n[!] Signal {sig} received. Shutting down {PRODUCT_NAME}...", flush=True)
        running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    print("=" * 74, flush=True)
    print("[*] OMNIRTKSYNC · OMNIROUTE UNIVERSAL TOKEN & CONNECTION SYNCHRONIZER", flush=True)
    print(f"   SQLite database: {settings.db_path}", flush=True)
    print(f"   Gateway URL:  {settings.omniroute_url}", flush=True)
    print(f"   Host Home:    {engine.discovery.host_home}", flush=True)
    print("=" * 74, flush=True)

    # Initial sweep of the credentials available on the host
    discovered = engine.discovery.discover_all()
    found_any = False
    for prov, info in discovered.items():
        if info:
            found_any = True
            log_msg("DISCOVERY", f"Credential detected on the host: [{prov}] -> {info.get('source_path')}")
    if not found_any:
        log_msg("DISCOVERY", f"No pre-existing local credential in {engine.discovery.host_home}")

    cron_scheduler = CronScheduler(
        sync_callback=engine.sync_all,
        interval_seconds=settings.cron_interval,
        name=f"{PRODUCT_NAME}-CronScheduler",
    )

    if settings.enable_web:
        try:
            start_web_server(
                settings.web_host,
                settings.web_port,
                settings.db_path,
                omniroute_url=settings.omniroute_url,
                sync_callback=engine.sync_all,
                settings=settings,
                cron_scheduler=cron_scheduler,
            )
            print(f"[*] Web dashboard running at: http://{settings.web_host}:{settings.web_port}", flush=True)
        except Exception as e:
            print(f"[!] Could not start the web dashboard on port {settings.web_port}: {e}", flush=True)

    if settings.cron_enabled:
        cron_scheduler.start()
    else:
        print("[*] Automatic scheduler disabled (CRON_ENABLED=0); use the manual trigger.", flush=True)

    while running:
        time.sleep(1)

    cron_scheduler.stop()
    print(f"[*] {PRODUCT_NAME} stopped.", flush=True)


def recovery_notice(file_path: str, value: str) -> str:
    """Log template (one %s, the path) saying where to read the generated recovery credential.

    The file is read back before the line goes out: when the folder does not accept
    writes (a uid other than the owner of the gateway volume, a read-only mount) the
    credential exists only in this process, and telling the operator to ``cat`` a
    file that was never created sends them after something that is not there.
    """
    try:
        with open(file_path, encoding="utf-8") as stored:
            saved = stored.read().strip() == value
    except OSError:
        saved = False
    if saved:
        return (
            "[AUTH] Recovery credential generated for user 'admin'. Read it with: "
            "docker exec <container> cat %s  (or set your own with DASHBOARD_RECOVERY_HASH)"
        )
    return (
        "[AUTH] Recovery credential generated for user 'admin', but it could not be "
        "written to %s (this process cannot write there): it is only valid until this "
        "process ends and cannot be read. Point DATA_DIR at a folder this "
        "process can write to, or set your own with DASHBOARD_RECOVERY_HASH"
    )


def main():
    parser = argparse.ArgumentParser(
        prog="omnirtksync",
        description=f"{PRODUCT_NAME} · {GATEWAY_NAME} Universal Token & Connection Sync",
    )
    parser.add_argument("--db-path", dest="db_path", help=f"Path to the {GATEWAY_NAME} storage.sqlite")
    parser.add_argument("--status", action="store_true", help=f"Show the status of the {GATEWAY_NAME} connections and exit")
    parser.add_argument("--once", action="store_true", help="Run a single sync round and exit")
    parser.add_argument("--daemon", action="store_true", help="Run as a perpetual daemon")
    parser.add_argument("--interval", type=int, help="Check interval in seconds (default: 300)")
    parser.add_argument("--margin", type=int, help="Refresh margin in seconds (default: 900)")
    parser.add_argument("--no-web", action="store_true", help="Disable the web dashboard")
    parser.add_argument("--port", type=int, help="Web dashboard port (default: 9090)")
    parser.add_argument("--user", type=str, help="Username for web dashboard authentication (default: admin)")
    # No value is quoted: a --help text is a versioned file, and a factory password
    # announced there becomes the real password of every install that copied and
    # pasted it. Besides, the default is not "pathbit" -- it is empty (config.py),
    # and the dashboard generates a recovery credential on first boot.
    parser.add_argument(
        "--password",
        type=str,
        help="Password for web dashboard authentication (no default: set DASHBOARD_PASSWORD)",
    )

    args = parser.parse_args()
    settings = Settings.from_env()

    if args.db_path:
        settings.db_path = args.db_path

    # File logging has to exist before any event from the sync engine.
    logger = setup_logging(settings.db_path)

    # Before anything writes to the data folder or opens the preference database.
    settle_language(
        settings.get_prefs_path(), settings.get_recovery_file_path(), settings.get_auth_file_path(),
        earlier_release_log(settings.db_path))

    # Emergency credential: generated only once, so that the operator can get back
    # into the dashboard after forgetting a password changed on the screen.
    #
    # The value does NOT go to the log. It is a working credential, and the
    # container stdout tends to be collected, forwarded and read by many people; it
    # stays only in the file with mode 0600, and the log says where to find it.
    recovery_hash, generated_now = settings.ensure_recovery_hash()
    if generated_now and recovery_hash:
        recovery_file = settings.get_recovery_file_path()
        logger.warning(recovery_notice(recovery_file, recovery_hash), recovery_file)

    if args.interval:
        settings.sync_interval = args.interval
        # The scheduler reads cron_interval, already derived from the environment before
        # the options get here: without this line --interval was a no-op in cron.
        settings.cron_interval = args.interval
    if args.margin:
        settings.refresh_margin = args.margin
    if args.no_web:
        settings.enable_web = False
    if args.port:
        settings.web_port = args.port
    if args.user:
        settings.dashboard_user = args.user
    if args.password:
        settings.dashboard_password = args.password

    if args.status:
        print_status(settings)
        return

    if args.once:
        # A single round does not wait for the gateway: a database that is missing,
        # unreadable or from another project ends with exit code 1 and the reason,
        # without opening the file for writing. Waiting for the first boot is only for
        # the daemon.
        usable, reason = db_is_usable(settings.db_path)
        if not usable:
            print(f"[ERROR] Could not read or update the SQLite database: {reason}", file=sys.stderr)
            raise SystemExit(1)
        engine = OmniSyncEngine(settings)
        try:
            res = engine.sync_all()
        except sqlite3.Error as error:
            print(f"[ERROR] Could not read or update the SQLite database: {error}", file=sys.stderr)
            raise SystemExit(1) from None
        if not res["success"]:
            print("[ERROR] One or more connections could not be synchronized. Check the log.", file=sys.stderr)
            raise SystemExit(1)
        if res.get("waiting_for_gateway"):
            print("[*] Waiting for the gateway to create its database.")
            return
        print(f"[*] {GATEWAY_NAME} sync finished: {res.get('total', 0)} connections inspected, {res.get('refreshed', 0)} refreshed.")
        return

    run_daemon(settings)


if __name__ == "__main__":
    main()
