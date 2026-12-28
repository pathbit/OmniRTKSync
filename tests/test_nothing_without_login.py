"""Nothing on the dashboard answers without login, except what has to be public.

The dashboard reads the gateway database and shows the health of the
credentials. A route that escapes the session requirement hands that to whoever
arrives — and the way a route escapes is not someone deciding to open it, it is
someone adding a new route and forgetting to protect it. That is why this guard
enumerates the server dispatch and demands the reverse: every route is closed,
except the four that have a declared reason.

The four public ones, and why:

- `/healthz`     the Docker healthcheck runs without any credential;
- `/login`       requiring a session to display the form that creates the session
                 is a closed circle;
- `/robots.txt`  a crawler has no way to authenticate, and the rule is only of
                 use if it can read it;
- `/credentials-updated`  is served the instant after a password change, while
                 the browser still holds the previous one; requiring the new one
                 there would give a raw 401 right after the change had worked.

And the two of federated sign-in, added when SSO came in:

- `/sso/oidc/start`     the trip to the identity provider happens without a
                 session — the session is what it exists to create. Requiring one
                 here would be the same closed circle as `/login`;
- `/sso/oidc/callback`  the way back from the provider also arrives without a
                 session, and comes from another site by definition. What proves
                 identity on it is not a session cookie but, in this order: the
                 signed state cookie (with `state`, `nonce` and the PKCE
                 verifier), the `state` checked with `hmac.compare_digest` and
                 single-use, the code exchange over a direct TLS channel with the
                 client authenticated, and the mandatory allowlist. See
                 `tests/test_sso_oidc.py`, which exercises each of those refusals.

Both go through the same `protection.register_attempt` as the form — a new public
route is new brute-force surface — and both only exist when SSO is switched on
and complete: without configuration, `route_exists` returns False and they answer
404 like any route this server does not serve.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SERVER_SOURCE = ROOT / "src" / "omni_rtksync" / "web.py"

PUBLIC_ROUTES = {
    "/healthz", "/login", "/robots.txt", "/credentials-updated",
    "/sso/oidc/start", "/sso/oidc/callback",
    # The two SAML2 ones are public for the SAME reason as the OIDC ones: the trip
    # happens before there is a session, and the way back (`acs`) is a POST from the
    # identity PROVIDER, which carries no cookie of this dashboard. Requiring a
    # session on them would make SSO impossible -- and it would not be safer: whoever
    # signs in this way still goes through SAML's own signature validation.
    "/sso/saml/start", "/sso/saml/acs",
}

# Routes named in the dispatch: `route == "/x"`, `path == "/x"`, startswith("/x")
ROUTE = re.compile(r'(?:route|path|request_path)\s*==\s*"(/[a-z0-9/_-]*)"')
ROUTE_PREFIX = re.compile(r'startswith\(\s*"(/[a-z0-9/_-]+)"')


class NothingAnswersWithoutLogin(unittest.TestCase):
    def setUp(self):
        self.source = SERVER_SOURCE.read_text(encoding="utf-8")

    def test_every_public_route_is_declared_here(self):
        """A new route served before require_auth has to come through here."""
        # The stretch between the start of do_GET and the first session requirement: it
        # is exactly what the server hands out without looking at a credential.
        start = self.source.find("def do_GET")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "the session requirement was not found in do_GET")
        before_login = self.source[start:end]

        served = set(ROUTE.findall(before_login))
        unlisted = served - PUBLIC_ROUTES
        self.assertEqual(
            unlisted,
            set(),
            "these routes are served BEFORE requiring a session and are not on the list "
            f"of public ones: {sorted(unlisted)} -- if the route really has to be "
            "public, add it to the list WITH the reason; if not, move it "
            "after require_auth",
        )

    def test_post_also_requires_a_session(self):
        """POST changes state: escaping the session there is worse than on GET."""
        start = self.source.find("def do_POST")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "do_POST needs to require a session")
        before_check = self.source[start:end]
        served = set(ROUTE.findall(before_check))
        # /login and /logout are POSTs without a session by definition: one creates it,
        # the other destroys it, and requiring a session to sign out is holding on to
        # whoever wants to leave.
        # /sso/saml/acs gets in for the same kind of reason: who posts there is the
        # identity PROVIDER, which has no cookie of this dashboard. Requiring a session
        # would make SSO impossible -- and what authorizes the sign-in that way is not
        # the cookie, it is the signature of the assertion, verified before any session
        # is issued.
        outside = served - {"/login", "/logout", "/sso/saml/acs"}
        self.assertEqual(
            outside,
            set(),
            f"POST without requiring a session: {sorted(outside)}",
        )

    def test_session_is_required_before_the_body_is_read(self):
        """Reading the body before authenticating accepts a payload from someone who has not signed in."""
        start = self.source.find("def do_POST")
        snippet = self.source[start : start + 2000]
        pos_auth = snippet.find("require_auth()")
        body_position = snippet.find("Content-Length")
        if body_position >= 0:
            self.assertLess(
                pos_auth,
                body_position,
                "the POST body is read before the session is required",
            )


if __name__ == "__main__":
    unittest.main()
