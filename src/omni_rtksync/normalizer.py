"""Normalização de datas e auto-cura no banco do gateway."""

from datetime import datetime, timezone
from typing import Any, Optional


# O maior prazo aceito ao pé da letra: um ano. Access token dura horas ou dias.
_MAIOR_VALIDADE_SEGUNDOS = 366 * 24 * 60 * 60


def segundos_de_validade(valor: Any, padrao: int) -> int:
    """O `expires_in` que o provedor mandou, número ou texto numérico; sem valor que sirva, o `padrao`.

    Um valor ruim não pode custar os tokens que vieram junto: há provedor que
    troca o refresh token a cada renovação, e o anterior deixa de valer.
    """
    if isinstance(valor, bool):
        return padrao
    try:
        segundos = int(float(valor))
    except (TypeError, ValueError, OverflowError):
        return padrao
    return segundos if 0 < segundos <= _MAIOR_VALIDADE_SEGUNDOS else padrao


def parse_expiry_to_ms(val: Any) -> Optional[int]:
    """Converte valores variados (string ISO, string numérica, int) em epoch milissegundos."""
    if val is None or isinstance(val, bool):
        # True é um int em Python, e não é o segundo 1 de 1970.
        return None
    if isinstance(val, (int, float)):
        try:
            v = float(val)
            if v <= 0:
                return None
            return int(v * 1000) if v < 1e11 else int(v)
        except (OverflowError, ValueError):
            # Inteiro grande demais para um float, infinito ou NaN: não é um instante.
            return None

    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        try:
            num = float(val)
            return int(num * 1000) if num < 1e11 else int(num)
        except (ValueError, OverflowError):
            pass

        iso_clean = val.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(iso_clean)
        except Exception:
            pass
        else:
            # Carimbo SEM fuso e lido como UTC, que e como os gateways gravam --
            # o mesmo criterio de `models.parse_instant`. Deixar o Python assumir
            # o fuso da maquina fazia este modulo e o models discordarem em horas
            # sobre o MESMO campo: um apagava a trava de rate limit por
            # considera-la vencida enquanto o outro ainda a desenhava na tela.
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)
    return None
