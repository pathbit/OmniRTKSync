"""Date normalization and auto-healing in the gateway database."""

from datetime import datetime, timezone
from typing import Any, Optional


# The longest deadline taken at face value: one year. Access tokens last hours or days.
_MAX_TTL_SECONDS = 366 * 24 * 60 * 60


def ttl_seconds(value: Any, default: int) -> int:
    """The `expires_in` the provider sent (number or numeric text), or `default` if unusable.

    A bad value must not cost the tokens that came with it: some providers change
    the refresh token on every refresh, and the previous one stops working.
    """
    if isinstance(value, bool):
        return default
    try:
        seconds = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default
    return seconds if 0 < seconds <= _MAX_TTL_SECONDS else default


def parse_expiry_to_ms(val: Any) -> Optional[int]:
    """Converts assorted values (ISO string, numeric string, int) into epoch milliseconds."""
    if val is None or isinstance(val, bool):
        # True is an int in Python, and it is not second 1 of 1970.
        return None
    if isinstance(val, (int, float)):
        try:
            v = float(val)
            if v <= 0:
                return None
            return int(v * 1000) if v < 1e11 else int(v)
        except (OverflowError, ValueError):
            # An integer too large for a float, infinity or NaN: not an instant.
            return None

    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        try:
            number = float(val)
            return int(number * 1000) if number < 1e11 else int(number)
        except (ValueError, OverflowError):
            pass

        iso_clean = val.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(iso_clean)
        except Exception:
            pass
        else:
            # A timestamp with NO time zone is read as UTC, which is how the gateways write
            # it -- the same rule as `models.parse_instant`. Letting Python assume the
            # machine's time zone made this module and models disagree by hours about the
            # SAME field: one erased the rate-limit lock because it considered it expired
            # while the other still drew it on the screen.
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.timestamp() * 1000)
    return None
