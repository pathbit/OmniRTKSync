"""Toda variável que um compose exige precisa existir no .env.example.

O fluxo documentado é `cp .env.example .env`, preencher e subir. Se o compose
usa uma variável que o exemplo não menciona, esse fluxo produz um `.env`
incompleto: ou a stack recusa subir com `variable is not set`, ou — pior — sobe
com um default silencioso que ninguém escolheu.

Foi exatamente o que aconteceu com o painel: o compose de teste não passava
`DASHBOARD_PASSWORD`, e não havia como definir a senha pelo `.env`.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ${VAR}, ${VAR:-default}, ${VAR:?mensagem}
RX_USAGE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)[:}?-]")
RX_DECLARATION = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=", re.M)


def composes():
    for name in os.listdir(ROOT):
        if name.startswith("docker-compose") and name.endswith((".yml", ".yaml")):
            yield os.path.join(ROOT, name)


def declared_in_example():
    path = os.path.join(ROOT, ".env.example")
    with open(path, encoding="utf-8") as f:
        return set(RX_DECLARATION.findall(f.read()))


class TestEnvExampleCoversComposes(unittest.TestCase):
    def test_every_variable_a_compose_needs_exists_in_the_example(self):
        declared_vars = declared_in_example()
        missing_vars = {}
        for c in composes():
            with open(c, encoding="utf-8") as f:
                used = set(RX_USAGE.findall(f.read()))
            absent = sorted(used - declared_vars - {"HOME", "PWD", "USER"})
            if absent:
                missing_vars[os.path.basename(c)] = absent
        self.assertEqual(
            missing_vars,
            {},
            "variáveis exigidas por um compose e ausentes do .env.example: " + str(missing_vars),
        )

    def test_the_panel_credentials_are_offered_by_the_example(self):
        # O caminho de entrada no painel tem de estar no exemplo, senão quem
        # copia o arquivo não descobre que essas variáveis existem.
        declared_vars = declared_in_example()
        for v in ("DASHBOARD_USER", "DASHBOARD_PASSWORD"):
            self.assertIn(v, declared_vars, f"{v} precisa aparecer no .env.example")


class TestWhatTheExamplePassesThrough(unittest.TestCase):
    def test_the_synchronizer_receives_what_it_reads(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            text = f.read()
        for v in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "ANTIGRAVITY_TOKEN_PATH",
                  "DASHBOARD_RECOVERY_HASH"):
            self.assertIn(f"- {v}=${{{v}:-}}", text)

    def test_the_composes_use_the_tested_gateway_image(self):
        for c in composes():
            with open(c, encoding="utf-8") as f:
                images = re.findall(r"^\s*image: (\S*omniroute\S*)", f.read(), re.M)
            for image in images:
                self.assertEqual(image, "cheaperinference/omniroute:3.8.56", os.path.basename(c))


class TestGatewayApiKey(unittest.TestCase):
    def test_the_example_requires_a_key(self):
        # No OmniRoute 3.8.56, "false" atende chat sem chave a quem alcancar o gateway.
        for name in ("docker-compose.example.yml", "docker-compose.test.yml"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                self.assertRegex(f.read(), r"(?m)^\s*- REQUIRE_API_KEY=true$", name)

    def test_the_test_sidecar_runs_as_the_gateway_user(self):
        with open(os.path.join(ROOT, "docker-compose.test.yml"), encoding="utf-8") as f:
            sidecar = f.read().split("\n  omnirtk-test-sync:\n", 1)[1]
        self.assertIn('\n    user: "1000:1000"\n', sidecar)

    def test_no_compose_sets_the_variable_that_does_nothing(self):
        for c in composes():
            with open(c, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"(?m)^\s*- REQUIRE_LOGIN=", os.path.basename(c))


class TestRemoteAccessProfiles(unittest.TestCase):
    def _texts(self):
        for c in composes():
            with open(c, encoding="utf-8") as f:
                yield os.path.basename(c), f.read()

    def test_the_tunnel_token_is_not_on_the_command_line(self):
        for name, text in self._texts():
            self.assertNotIn("--token", text, name)
            if "cloudflare/cloudflared" in text:
                self.assertIn("- TUNNEL_TOKEN=${TUNNEL_TOKEN:-}", text, name)

    def test_a_tailnet_serve_config_comes_with_its_file(self):
        # O containerboot encerra se a pasta do TS_SERVE_CONFIG nao existir.
        for name, text in self._texts():
            if re.search(r"(?m)^\s*- TS_SERVE_CONFIG=", text):
                self.assertRegex(text, r"(?m)^\s*- [^#\n]*:/config(/|:|$)", name)


class TestHeadroomProfile(unittest.TestCase):
    """Medido no headroom v0.46.0: a imagem ignora UPSTREAM_URL e PORT."""

    def test_the_service_gets_the_variables_the_image_reads(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            text = f.read()
        service = re.search(r"(?ms)^  [\w-]*-headroom:\n(.*?)(?=^\S|^  [\w-]+:\n|\Z)", text).group(1)
        for line in (
            # Sem isto a imagem só escuta no próprio loopback; a escuta aberta é
            # aceitável porque o host a publica só em 127.0.0.1.
            "- HEADROOM_HOST=0.0.0.0",
            "- HEADROOM_ALLOW_UNAUTHENTICATED_BIND=1",
            '- "127.0.0.1:8787:8787"',
            # Sem estas o tráfego vai direto aos fornecedores.
            "- OPENAI_TARGET_API_URL=http://omnirtk-router:20128",
            "- ANTHROPIC_TARGET_API_URL=http://omnirtk-router:20128",
            "- HEADROOM_BEACON=off",
        ):
            self.assertIn(line, service)
        self.assertNotIn("UPSTREAM_URL", service)


class TestGoogleClients(unittest.TestCase):
    def test_both_composes_hand_the_sidecar_the_clients_env_offers(self):
        for name in ("docker-compose.example.yml", "docker-compose.test.yml"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                text = f.read()
            for variable in ("GOOGLE_CLIENT_ID", "ANTIGRAVITY_CLIENT_SECRET", "GEMINI_CLI_CLIENT_ID"):
                self.assertIn(f"- {variable}=${{{variable}:-}}", text, name)


class TestHeadroomImage(unittest.TestCase):
    def test_the_example_pins_the_measured_headroom_release(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertIn("image: ghcr.io/headroomlabs-ai/headroom:0.46.0", f.read())


if __name__ == "__main__":
    unittest.main()
