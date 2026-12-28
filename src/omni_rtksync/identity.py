"""Identity of this product: the ONLY border between the three sibling dashboards.

9RTKSync, OmniRTKSync and LiteLlmRTKSync are clones in code. What changes
between them is colors, name, logo and whom each one connects to — and nothing
else. This file is where that difference lives. Past it, no other common module
may write a hex color, the product name or the gateway name by hand: whoever
needs one imports it from here.

Hard rule: this module imports NOTHING from inside the package. It is imported
by all the others, and a single internal import here would create a cycle.

The contract is closed: these names and not one more. An extra name is a
component only one dashboard knows how to draw, and the symmetry ends there.
The guard is in tests/test_visual_identity.py.
"""

# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

# Commercial name, as it appears in the browser tab and the dashboard header.
PRODUCT_NAME = "OmniRTKSync"

# Gateway this synchronizer serves.
GATEWAY_NAME = "OmniRoute"

# Lowercase slug of the gateway. The gateway itself issues the virtual key: the
# "Provider" column of the keys table has no other possible value.
GATEWAY_PROVIDER = "omniroute"

# Prefix of the containers of this product's stack.
CONTAINER_PREFIX = "omnirtk-"

# --------------------------------------------------------------------------
# Ports published on the host. The effective value still comes from the
# environment (config.py); only the default is here, to avoid two sources of
# truth.
# --------------------------------------------------------------------------

DASHBOARD_PORT = 8082
METRICS_PORT = 9092

# --------------------------------------------------------------------------
# Brand
# --------------------------------------------------------------------------

# Bootstrap Icons icon that identifies the product in the header.
PRODUCT_ICON = "bi-signpost-split-fill"

# Drawing of the tab icon, in SVG markup. It is here whole because LiteLlm uses
# two <path> and the other two use just one: keeping only the `d` attribute
# would make the favicon template stop being the same text in all three.
FAVICON_GLYPH = (
    "<path d='M7 16h2V6h5a1 1 0 0 0 .8-.4l.975-1.3a.5.5 0 0 0 0-.6L14.8 2.4A1 1 0 0 0 14 2H9v-.586a1 1 0"
    " 0 0-2 0V7H2a1 1 0 0 0-.8.4L.225 8.7a.5.5 0 0 0 0 .6l.975 1.3a1 1 0 0 0 .8.4h5z'/>"
)

# Background of the favicon square, already escaped to fit in a data URI. It is
# the --surface token, not the base color: on --bg the white glyph disappears.
FAVICON_COLOR = "%23310a5c"

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------

# ROLE tokens: they exist in all three dashboards, with different values in
# each. The order is the order in which :root declares them — a different order
# is pure diff. What is NOT here (--text and the twelve --bs-*) is structural:
# same value in all three, and so it lives in render.py.
PALETTE = {
    "--bg": "#240046",          # page background
    "--surface": "#310a5c",     # card
    "--surface-2": "#3d1270",   # card header, chip
    "--line": "#4d1d88",        # border
    "--accent": "#b57bff",      # primary action
    "--accent-2": "#d2aaff",    # secondary action, highlight
    "--brand-a": "#7a2fd6",     # brand, gradient start
    "--brand-b": "#b57bff",     # brand, gradient end
    "--text-dim": "#b9a6d4",    # secondary text
}

# --------------------------------------------------------------------------
# Cookies
# --------------------------------------------------------------------------

# The three dashboards can be opened in the same browser, on the same host, on
# different ports — and cookies are not separated by port. Without the product
# name in the cookie name, signing into one dashboard would drop the session of
# the other two.
SESSION_COOKIE_NAME = "omnirtksync_session"
STATE_COOKIE_NAME = "omnirtksync_sso_state"

# The two translation keys that depend on what THIS gateway does. The catalog
# in `i18n.py` is the same text in all three siblings; these two could not be,
# because 9Router and OmniRoute refresh OAuth credentials and LiteLLM only
# inspects -- there is no OAuth to refresh there. Calling all three a "renewal
# scheduler" would leave one of them lying on the screen.
#
# They stay here, and not in the catalog, because this is the file where what
# changes from product to product lives. `i18n.py` lays these on top of the
# common ones.
PRODUCT_LABELS = {
    "en": {
        "cron.title": "Renewal scheduler",
        "cron.result_line": "{inspected} evaluated · {refreshed} renewed ({duration}ms)",
    },
    "pt": {
        "cron.title": "Agendador de renovação",
        "cron.result_line": "{inspected} avaliadas · {refreshed} renovadas ({duration}ms)",
    },
    "es": {
        "cron.title": "Programador de renovación",
        "cron.result_line": "{inspected} evaluadas · {refreshed} renovadas ({duration}ms)",
    },
}
