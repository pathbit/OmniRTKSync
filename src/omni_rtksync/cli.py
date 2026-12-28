"""CLI e orquestrador deste sincronizador."""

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
from .logs import get_logger, setup_logging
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


# Prefixos que descrevem falha. Emitir tudo em INFO fazia com que
# LOG_LEVEL=WARNING escondesse justamente os eventos que motivaram o log
# persistente: quem sobe o nível para reduzir ruído perdia toda falha.
ERROR_PREFIXES = {"FAILURE", "ERROR", *legacy.ERROR_TAGS}
WARNING_PREFIXES = {"WARNING", "WARN", *legacy.WARNING_TAGS}


def log_msg(prefix: str, text: str):
    """Registra um evento no log persistente (e no stdout, se LOG_TO_STDOUT permitir).

    O nível segue o prefixo: falha vai como ERROR, aviso como WARNING, o resto
    como INFO.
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


# Toda recusa por chave tem a mesma causa e o mesmo conserto. O conserto errado
# -- inventar uma chave nova num volume que já tem dados -- deixa o próprio
# gateway sem conseguir ler o que ele gravou, e por isso a frase o proíbe.
KEY_GUIDANCE = (
    "STORAGE_ENCRYPTION_KEY precisa ser a chave do próprio gateway: copie o valor de "
    "server.env ou .env (na pasta do banco); nunca defina um valor novo num volume que já tem dados"
)


def explain_refusal(refusal: List[str]) -> Tuple[str, str]:
    """Prefixo de log e frase para uma escrita que `update_connection` recusou."""
    if REFUSAL_UNREADABLE in refusal:
        return "FAILURE", (
            "Nada foi gravado: a credencial guardada não pôde ser decifrada com a chave em uso. "
            + KEY_GUIDANCE
        )
    if REFUSAL_CHANGED in refusal:
        # Não é falha: o gateway renovou ou trocou o token depois da leitura
        # deste ciclo, e o valor dele é o mais novo.
        return "WARNING", "O gateway alterou esta conexão durante o ciclo: nada foi gravado"
    return "WARNING", "Nada foi gravado: a conexão não existe mais no banco do gateway"


class OmniSyncEngine:
    def __init__(self, settings: Settings):
        self.settings = settings
        # O botao da tela e o cron chamam esta mesma instancia, e o servidor web
        # atende cada requisicao em uma thread. Sem isto, duas renovacoes OAuth
        # concorrentes podem sobrescrever um token recem-rotacionado.
        self._sync_lock = threading.Lock()
        # Último motivo de recusa do banco já registrado: o agendador repete o
        # ciclo a cada poucos minutos, e a mesma frase em todo ciclo afogaria o
        # log sem dizer nada novo.
        self._logged_refusal = ""
        # Origem da chave de cifra já anunciada (None = ainda não anunciou).
        self._key_source = None
        self.discovery = HostDiscoveryEngine(
            host_home=settings.host_home,
            extra_paths=settings.credential_paths,
        )
        if self.discovery.no_host:
            log_msg(
                "WARNING",
                f"HOST_HOME aponta para {self.discovery.host_home}, que não existe: "
                "nenhuma credencial do host será descoberta",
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
        """Executa um ciclo completo, serializado.

        Uma execucao manual pela tela e uma execucao agendada nunca podem se
        sobrepor, ou duas renovacoes OAuth concorrentes sobrescrevem o token uma
        da outra.
        """
        with self._sync_lock:
            return self._sync_all_locked()

    def _sync_all_locked(self):
        if db_not_created_yet(self.settings.db_path):
            # O gateway cria o banco ao ser usado pela primeira vez. Ate la,
            # o arquivo nao existir e o estado NORMAL de uma stack recem
            # subida -- nao uma falha. Relatar como erro pintava o painel de
            # vermelho no primeiro minuto de uso e ensinava o operador a
            # ignorar o indicador, que e o oposto do que ele serve.
            log_msg("INFO", f"Aguardando o gateway criar o banco em: {self.settings.db_path}")
            return {"success": True, "waiting_for_gateway": True,
                    "total_connections": 0, "refreshed": 0, "normalized": 0,
                    "combos_synced": 0, "details": [],
                    "timestamp": datetime.now(timezone.utc).isoformat()}

        # Antes de ler ou gravar qualquer coisa: o arquivo e mesmo o banco deste
        # gateway? Um storage.sqlite de outro projeto tem a mesma tabela com
        # outros tipos, e um ciclo contra ele regrava o que nao entende.
        usable, reason = db_is_usable(self.settings.db_path)
        if not usable:
            if reason != self._logged_refusal:
                log_msg("FAILURE", f"{reason} Ciclo ignorado: nada foi gravado.")
                self._logged_refusal = reason
            return {"success": False, "error": reason,
                    "total_connections": 0, "total": 0, "refreshed": 0, "normalized": 0,
                    "combos_synced": 0, "details": [], "errors": [reason],
                    "timestamp": datetime.now(timezone.utc).isoformat()}
        self._logged_refusal = ""

        # De onde veio a chave de cifra, uma vez (e de novo se a origem mudar:
        # o gateway grava o server.env no primeiro boot). O valor nunca vai a log.
        _, origin = encryption_key(self.settings.db_path)
        if origin != self._key_source:
            log_msg("INFO", f"Chave de cifra do armazenamento (enc:v1): origem = {origin}")
            self._key_source = origin

        conns = get_all_connections(self.settings.db_path)
        log_msg("INFO", f"Inspecionando {len(conns)} conexões no gateway ({self.settings.db_path})...")

        refreshed = 0
        normalized = 0
        now_ms = int(time.time() * 1000)
        details: List[Dict[str, Any]] = []
        errors: List[str] = []

        for c in conns:
            provider = c["provider"]
            cid = c["id"]
            name = c["name"]
            # O histórico da tela consome esta lista. Sem ela, todo ciclo bem
            # sucedido aparecia com log vazio e "nenhum ciclo executado ainda".
            detail: Dict[str, Any] = {
                "id": cid,
                "provider": provider,
                "name": name,
                "actions": [],
            }
            details.append(detail)

            # Conta desligada no gateway (is_active = 0) fica como está: nada
            # de renovar, sondar ou curar o que o operador tirou de uso.
            if not c.get("isActive", True):
                log_msg("INFO", f"[{provider} · {name}] Conexão desativada no gateway: não renovada nem sondada")
                continue

            # Linha fora do formato do gateway: o leitor já disse o que há de
            # errado. Não se renova, não se sonda e não se grava em cima dela.
            if c.get("defect"):
                issue_note = f"Linha fora do formato esperado ({c['defect']}): conexão ignorada, nada foi gravado"
                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                detail["actions"].append(issue_note)
                errors.append(f"[{provider} · {name}] {issue_note}")
                continue

            # Uma conexão que não dá para tratar não pode custar o ciclo das
            # outras: o que ela levantar fica nela, numa linha de log.
            try:
                # Cura o formato de expiração para QUALQUER provedor OAuth, não só
                # para o ramo do Antigravity. Um epoch numérico em texto é Invalid
                # Date para o gateway; se a renovação falhar — refresh token
                # revogado, client credentials ausentes — o valor ilegível
                # permanecia para sempre justamente no caso em que mais importa.
                raw_expiry = str(c.get("expiresAt") or "")
                if raw_expiry.isdigit():
                    healed_expiry = parse_expiry_to_ms(c.get("expiresAt"))
                    if healed_expiry and normalize_expiry_format(
                        self.settings.db_path, cid, healed_expiry, read_value=raw_expiry
                    ):
                        normalized += 1
                        issue_note = "expires_at normalizado para ISO-8601"
                        log_msg("STATUS", f"[{provider} · {name}] {issue_note}")
                        detail["actions"].append(issue_note)

                # Trava de rate limit vencida sai antes de qualquer ramo: a janela
                # do provedor reabriu, e isso vale para conexão OAuth, de chave ou
                # local. Deixar a limpeza dentro de um único ramo mantinha a marca
                # gravada — e a conexão amarela — em todos os outros.
                disabled_attr = parse_expiry_to_ms(c.get("rateLimitedUntil"))
                if disabled_attr is not None and disabled_attr <= int(time.time() * 1000):
                    # Só sai a trava que foi lida: se o gateway gravou outra desde
                    # então, ela é mais nova do que a decisão deste ciclo.
                    if update_connection_health(
                        self.settings.db_path, cid, clear_rate_limit=True, read_lock=c.get("rateLimitedUntil")
                    ):
                        issue_note = "Trava de rate limit vencida removida"
                    else:
                        issue_note = "O gateway alterou a trava de rate limit durante o ciclo: nada foi removido"
                    log_msg("STATUS", f"[{provider} · {name}] {issue_note}")
                    detail["actions"].append(issue_note)

                # 1. Google / Antigravity OAuth
                if provider in ("antigravity", "gemini-cli"):
                    # A login on the host counts for its own account only.
                    local = self.google_provider.read_local_credential(provider)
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

                    # Pergunta ao Google se o token ainda vale, em vez de deduzir
                    # isso da validade guardada. Um token revogado cuja expiração
                    # gravada ainda está no futuro continuava sendo exibido como
                    # ativo — que é exatamente o caso que o painel precisa mostrar.
                    if self.settings.validate_credentials and c.get("accessToken"):
                        # Credencial cifrada em repouso não é credencial inválida:
                        # o que temos em mãos é um texto que não sabemos abrir.
                        # Sondar com ele só produz uma recusa do provedor, e gravar
                        # essa recusa marcava de vermelho, no painel do próprio
                        # gateway, uma conta que ninguém chegou a testar.
                        if looks_encrypted(c.get("accessToken")):
                            issue_note = "Token cifrado em repouso pelo gateway: não verificável daqui"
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
                            issue_note = f"Token de acesso RECUSADO pelo Google ({verdict.detail})"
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
                            # Recusado é motivo para renovar agora, não daqui a pouco.
                            rem_sec = 0
                        elif verdict.state == STATE_VALID:
                            # Gravar só o resultado da sonda deixava para trás o
                            # `test_status='invalid'` de uma falha anterior, que não
                            # caduca sozinho. 'active' é o único valor que o
                            # o gateway trata como saudável (clearAccountError), e é
                            # o que a credencial acabou de provar que é.
                            update_connection_health(
                                self.settings.db_path,
                                cid,
                                test_status="active",
                                credential_state=verdict.state,
                            )

                    if rem_sec <= self.settings.refresh_margin or not c.get("accessToken"):
                        if is_encrypted(ref_tok):
                            # Ainda cifrado: a chave em uso não o decifrou. O texto
                            # cifrado não é o refresh token e não sai daqui.
                            issue_note = (
                                "Refresh token cifrado (enc:v1) que a chave em uso não decifra: "
                                "nada foi enviado ao provedor. " + KEY_GUIDANCE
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
                            # The login's own token goes with its own client.
                            if local and ref_tok == local.get("refresh_token"):
                                client_id = local.get("client_id") or client_id
                                client_secret = local.get("client_secret") or client_secret
                            if not client_id or not client_secret:
                                data_dir = os.environ.get("DATA_DIR", "/app/data")
                                candidate_files = [
                                    os.path.join(data_dir, "shared.js"),
                                    "/app/data/shared.js",
                                    "/app/open-sse/providers/shared.js",
                                    "/app/open-sse/providers/registry/antigravity.js",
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
                                            pass

                            ok, resp, err = self.google_provider.refresh(ref_tok, client_id, client_secret)
                            if ok and not (
                                isinstance(resp, dict)
                                and isinstance(resp.get("access_token"), str)
                                and resp["access_token"].strip()
                            ):
                                # Resposta 200 sem access_token: gravá-la apagaria o
                                # token guardado e anunciaria uma renovação.
                                ok, err = False, "resposta do provedor sem access_token"
                            if ok and resp:
                                exp_in = ttl_seconds(resp.get("expires_in"), 3599)
                                new_exp_ms = now_ms + (exp_in * 1000)
                                refusal: List[str] = []
                                # Só conta e anuncia o que foi de fato gravado.
                                if update_connection(
                                    self.settings.db_path,
                                    cid,
                                    access_token=resp["access_token"],
                                    # Ausente, nulo ou vazio na resposta: vale o que
                                    # já estava em uso, nunca um vazio por cima dele.
                                    refresh_token=resp.get("refresh_token") or ref_tok,
                                    expires_at_ms=new_exp_ms,
                                    read_rows=(c.get("accessToken"), c.get("refreshToken")),
                                    refusal=refusal,
                                ):
                                    refreshed += 1
                                    detail["actions"].append(f"OAuth renovado ({exp_in}s)")
                                    log_msg("SUCCESS", f"[{provider} · {name}] OAuth renovado com sucesso ({exp_in}s)")
                                else:
                                    prefix, issue_note = explain_refusal(refusal)
                                    log_msg(prefix, f"[{provider} · {name}] {issue_note}")
                                    detail["actions"].append(issue_note)
                                    if prefix == "FAILURE":
                                        errors.append(f"[{provider} · {name}] {issue_note}")
                                continue
                            else:
                                issue_note = f"Erro ao renovar OAuth: {err}"
                                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                                detail["actions"].append(issue_note)
                                errors.append(f"[{provider} · {name}] {issue_note}")
                    else:
                        log_msg("OK", f"[{provider} · {name}] Token válido por mais {rem_sec // 60} min")
                    continue

                # 2. Demais Provedores OAuth (Claude, GitHub, Codex, Kiro)
                if self.oauth_provider.can_handle(c):
                    mod, data, notes = self.oauth_provider.check_and_refresh(c, margin_seconds=self.settings.refresh_margin)
                    for note in notes:
                        log_msg("STATUS", f"[{provider} · {name}] {note}")
                        detail["actions"].append(note)
                    if mod and data:
                        refusal = []
                        # `update_connection` devolve False quando não grava. Ignorar
                        # o retorno fazia o log dizer "atualizadas" e "N renovadas"
                        # em toda passada, com o banco intacto.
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
                            detail["actions"].append("Credenciais OAuth atualizadas")
                            log_msg("SUCCESS", f"[{provider} · {name}] Credenciais OAuth atualizadas no storage.sqlite")
                        else:
                            prefix, issue_note = explain_refusal(refusal)
                            log_msg(prefix, f"[{provider} · {name}] {issue_note}")
                            detail["actions"].append(issue_note)
                            if prefix == "FAILURE":
                                errors.append(f"[{provider} · {name}] {issue_note}")
                    continue

                # 3. Provedores de API Key (Groq, Mistral, OpenRouter, Gemini, OpenAI, etc.)
                if self.api_provider.can_handle(c):
                    renewed, data, notes = self.api_provider.check_and_refresh(c)
                    for note in notes:
                        log_msg("STATUS", f"[{provider} · {name}] {note}")
                        detail["actions"].append(note)
                    if data:
                        # O resultado da sondagem tem de ir para o banco. Sem isto o
                        # painel recarregava a linha antiga e uma chave recusada
                        # continuava verde na tela.
                        update_connection_health(
                            self.settings.db_path,
                            cid,
                            test_status=data.get("testStatus"),
                            credential_state=data.get("credentialState"),
                            last_error=data.get("lastError"),
                            last_error_type=data.get("lastErrorType"),
                            # A trava vencida ja foi removida no topo do laco, para
                            # qualquer tipo de conexao. Repetir a decisao aqui so
                            # duplicaria a regra em um unico ramo.
                        )
                    if renewed:
                        # Este sincronizador não grava chave de API no banco do
                        # gateway. Contar isto como renovação e dizer "sincronizada
                        # no storage.sqlite" anunciava uma escrita que nunca houve.
                        issue_note = "A chave de API do host não foi gravada: este sincronizador não escreve chaves de API"
                        log_msg("WARNING", f"[{provider} · {name}] {issue_note}")
                        detail["actions"].append(issue_note)
                    continue

                # 4. Provedores Locais (Ollama, proxies locais)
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

                log_msg("INFO", f"[{provider} · {name}] Conexão preservada sem pendências")
            except sqlite3.Error:
                # Banco travado ou ilegível não é defeito desta linha: vale para
                # todas, e quem chamou o ciclo sabe relatar.
                raise
            except Exception as error:
                # Só o tipo: a mensagem de uma exceção pode citar o valor que a
                # causou, e aqui os valores são credenciais.
                issue_note = f"Conexão ignorada neste ciclo: erro inesperado ao tratá-la ({type(error).__name__})"
                log_msg("FAILURE", f"[{provider} · {name}] {issue_note}")
                detail["actions"].append(issue_note)
                errors.append(f"[{provider} · {name}] {issue_note}")

        return {
            "success": not errors,
            "total": len(conns),
            "refreshed": refreshed,
            "normalized": normalized,
            # O histórico por execução da tela lê estes dois campos.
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
        print(f"[ERROR] Erro ao consultar banco SQLite ({settings.db_path}): {e}", file=sys.stderr)
        sys.exit(1)

    print("\n" + "=" * 74)
    print("[*] OMNIRTKSYNC · STATUS DAS CONEXÕES DO OMNIROUTE")
    print(f"   Banco de Dados: {settings.db_path}")
    print("=" * 74)

    print(f"\n[*] Conexões Registradas ({len(conns)}):")
    print(f"  {'PROVEDOR':<16} {'NOME':<26} {'TIPO':<10} {'STATUS':<10}")
    print("  " + "-" * 72)

    for c in conns:
        kind = "OAuth 2.0" if c["isOAuth"] else ("API Key" if c["hasApiKey"] else "Outro")
        state = ConnectionRecord.from_row(c).health_status
        print(f"  {str(c['provider']):<16} {str(c['name'])[:25]:<26} {kind:<10} "
              f"{STATUS_MARKERS.get(state, '[ERROR]')} {state}")
        if c.get("defect"):
            print(f"      [!] linha fora do formato esperado: {c['defect']}")

    if combos:
        print(f"\n[*] Combos Cadastrados ({len(combos)}):")
        for cb in combos:
            print(f"  • {cb['name']} ({len(cb['models'])} modelos)")

    print("\n" + "=" * 74 + "\n")

    # Listou, mas nenhum ciclo consegue gravar: sair com 0 escondia isso de um script.
    if not db_is_writable(settings.db_path):
        print(f"[ERROR] O banco pode ser lido, mas não gravado por este usuário: {settings.db_path}. "
              "Nenhum ciclo conclui; ajuste `user:` para o uid do gateway.", file=sys.stderr)
        sys.exit(1)


def run_daemon(settings: Settings):
    engine = OmniSyncEngine(settings)
    running = True

    def handle_signal(sig, frame):
        nonlocal running
        print(f"\n[!] Sinal {sig} recebido. Encerrando {PRODUCT_NAME}...", flush=True)
        running = False

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    print("=" * 74, flush=True)
    print("[*] OMNIRTKSYNC · OMNIROUTE UNIVERSAL TOKEN & CONNECTION SYNCHRONIZER", flush=True)
    print(f"   Banco SQLite: {settings.db_path}", flush=True)
    print(f"   Gateway URL:  {settings.omniroute_url}", flush=True)
    print(f"   Host Home:    {engine.discovery.host_home}", flush=True)
    print("=" * 74, flush=True)

    # Varredura inicial de credenciais disponíveis no host
    discovered = engine.discovery.discover_all()
    found_any = False
    for prov, info in discovered.items():
        if info:
            found_any = True
            log_msg("DISCOVERY", f"Credencial detectada no host: [{prov}] -> {info.get('source_path')}")
    if not found_any:
        log_msg("DISCOVERY", f"Nenhuma credencial local pré-existente em {engine.discovery.host_home}")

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
            print(f"[*] Dashboard Web ativo em: http://{settings.web_host}:{settings.web_port}", flush=True)
        except Exception as e:
            print(f"[!] Não foi possível iniciar dashboard web na porta {settings.web_port}: {e}", flush=True)

    if settings.cron_enabled:
        cron_scheduler.start()
    else:
        print("[*] Agendador automatico desativado (CRON_ENABLED=0); use o disparo manual.", flush=True)

    while running:
        time.sleep(1)

    cron_scheduler.stop()
    print(f"[*] {PRODUCT_NAME} encerrado.", flush=True)


def recovery_notice(file_path: str, value: str) -> str:
    """Modelo de log (um %s, o caminho) que diz onde ler a credencial de recuperacao gerada.

    O arquivo e relido antes de a linha sair: quando a pasta nao aceita escrita
    (uid diferente do dono do volume do gateway, montagem somente leitura) a
    credencial existe so neste processo, e mandar o operador dar ``cat`` num
    arquivo que nunca foi criado o manda atras do que nao existe.
    """
    try:
        with open(file_path, encoding="utf-8") as stored:
            saved = stored.read().strip() == value
    except OSError:
        saved = False
    if saved:
        return (
            "[AUTH] Credencial de recuperacao gerada para o usuario 'admin'. Leia com: "
            "docker exec <container> cat %s  (ou fixe a sua com DASHBOARD_RECOVERY_HASH)"
        )
    return (
        "[AUTH] Credencial de recuperacao gerada para o usuario 'admin', mas nao foi possivel "
        "grava-la em %s (este processo nao consegue escrever ali): ela vale so ate este "
        "processo terminar e nao pode ser lida. Aponte DATA_DIR para uma pasta em que este "
        "processo escreva, ou fixe a sua com DASHBOARD_RECOVERY_HASH"
    )


def main():
    parser = argparse.ArgumentParser(
        prog="omnirtksync",
        description=f"{PRODUCT_NAME} · {GATEWAY_NAME} Universal Token & Connection Sync",
    )
    parser.add_argument("--db-path", dest="db_path", help=f"Caminho para o storage.sqlite do {GATEWAY_NAME}")
    parser.add_argument("--status", action="store_true", help=f"Exibe status das conexões do {GATEWAY_NAME} e sai")
    parser.add_argument("--once", action="store_true", help="Executa uma rodada única de sincronização e sai")
    parser.add_argument("--daemon", action="store_true", help="Executa em modo daemon perpétuo")
    parser.add_argument("--interval", type=int, help="Intervalo de checagem em segundos (padrão: 300)")
    parser.add_argument("--margin", type=int, help="Margem de renovação em segundos (padrão: 900)")
    parser.add_argument("--no-web", action="store_true", help="Desativa dashboard web")
    parser.add_argument("--port", type=int, help="Porta do dashboard web (padrão: 9090)")
    parser.add_argument("--user", type=str, help="Usuário para autenticação no dashboard web (padrão: admin)")
    # Sem citar valor: um texto de --help é arquivo versionado, e uma senha de
    # fábrica anunciada ali vira a senha real de toda instalação que copiou e
    # colou. O padrão, além disso, não é "pathbit" -- é vazio (config.py), e o
    # painel gera uma credencial de recuperação no primeiro boot.
    parser.add_argument(
        "--password",
        type=str,
        help="Senha para autenticação no dashboard web (sem padrão: defina DASHBOARD_PASSWORD)",
    )

    args = parser.parse_args()
    settings = Settings.from_env()

    if args.db_path:
        settings.db_path = args.db_path

    # Log em arquivo precisa existir antes de qualquer evento do motor de sincronizacao.
    logger = setup_logging(settings.db_path)

    # Credencial de emergencia: gerada uma unica vez, para o operador conseguir
    # voltar ao painel caso esqueca a senha trocada pela tela.
    #
    # O valor NAO vai para o log. Ele e uma credencial funcional, e o stdout do
    # container costuma ser coletado, encaminhado e lido por muita gente; fica
    # apenas no arquivo com modo 0600, e o log diz onde encontra-lo.
    recovery_hash, generated_now = settings.ensure_recovery_hash()
    if generated_now and recovery_hash:
        recovery_file = settings.get_recovery_file_path()
        logger.warning(recovery_notice(recovery_file, recovery_hash), recovery_file)

    if args.interval:
        settings.sync_interval = args.interval
        # O agendador le cron_interval, ja derivado do ambiente antes de as
        # opcoes chegarem aqui: sem esta linha --interval era um no-op no cron.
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
        # Uma rodada única não espera o gateway: banco ausente, ilegível ou de
        # outro projeto encerra com código 1 e o motivo, sem abrir o arquivo
        # para escrita. A espera pelo primeiro boot vale só para o daemon.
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
        print(f"[*] Sincronização do {GATEWAY_NAME} concluída: {res.get('total', 0)} conexões inspecionadas, {res.get('refreshed', 0)} renovadas.")
        return

    run_daemon(settings)


if __name__ == "__main__":
    main()
