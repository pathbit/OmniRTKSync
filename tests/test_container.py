"""Docker image validation for OmniRTKSync using Testcontainers.

Makes sure the built Docker image:
1. Starts without failures with the default configuration.
2. Exposes the web dashboard on port 9090.
3. Answers HTTP requests on /login with status 200 and a valid HTML page.
4. Answers on the /healthz endpoint with the documented header and body.
5. Runs the CLI (omnirtksync --help) successfully inside the container.
"""

from contextlib import closing
import os
import sys
import time
import unittest
from unittest.mock import Mock, patch
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOCKER_IMAGE = "omnirtksync:test"


def get_or_build_image(client, image_name: str) -> str:
    images = client.images.list(name=image_name)
    if images:
        return image_name

    # Builds locally if there is no prebuilt image
    dockerfile = os.path.join(ROOT, "Dockerfile")
    if os.path.exists(dockerfile):
        image, _ = client.images.build(path=ROOT, tag=image_name, rm=True)
        return image_name

    raise RuntimeError(f"Imagem {image_name} não encontrada e Dockerfile não localizado em {ROOT}")


class TestOmniRTKSyncContainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        requested_image = os.environ.get("TEST_DOCKER_IMAGE")
        try:
            import testcontainers
            import docker
            with closing(docker.from_env()) as client:
                client.ping()
                if requested_image is None:
                    cls.image = get_or_build_image(client, DEFAULT_DOCKER_IMAGE)
                else:
                    if not requested_image.strip():
                        raise ValueError("TEST_DOCKER_IMAGE must name a locally built image")
                    client.images.get(requested_image)
                    cls.image = requested_image
        except Exception as error:
            if requested_image is not None:
                raise RuntimeError(f"Could not validate requested Docker image {requested_image!r}: {error}") from error
            raise unittest.SkipTest(f"Optional Docker validation is unavailable: {error}") from error

    def test_container_web_dashboard_and_cli(self):
        from testcontainers.core.container import DockerContainer

        with DockerContainer(self.image).with_exposed_ports(9090) as container:
            host = container.get_container_host_ip()
            port = container.get_exposed_port(9090)
            url_login = f"http://{host}:{port}/login"
            url_healthz = f"http://{host}:{port}/healthz"

            # 1. Waits for the web server to accept connections (up to 15s)
            connected = False
            last_error = None
            for _ in range(15):
                time.sleep(1)
                try:
                    with urllib.request.urlopen(url_login, timeout=2) as resp:
                        if resp.status == 200:
                            connected = True
                            break
                except Exception as e:
                    last_error = e

            self.assertTrue(connected, f"Não foi possível conectar ao dashboard web na porta {port}: {last_error}")

            # 2. Checks the response of the /login endpoint
            with urllib.request.urlopen(url_login, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                headers = dict(resp.getheaders())
                self.assertIn("text/html", headers.get("Content-Type", ""))
                body = resp.read().decode("utf-8")
                self.assertIn("OmniRTKSync", body)
                self.assertIn("<!DOCTYPE html>", body)

            # 3. Checks the response of the /healthz endpoint
            try:
                with urllib.request.urlopen(url_healthz, timeout=5) as resp:
                    status_healthz = resp.status
                    healthz_body = resp.read().decode("utf-8")
                    server_header = resp.headers.get("Server", "")
            except urllib.error.HTTPError as e:
                with e:
                    status_healthz = e.code
                    healthz_body = e.read().decode("utf-8")
                    server_header = e.headers.get("Server", "")

            # No database mounted and no external gateway: healthz should be 503 DATABASE_NOT_READY
            self.assertIn(status_healthz, (200, 503))
            self.assertEqual(server_header, "OmniRTKSync")
            self.assertTrue(
                "OK" in healthz_body or "DATABASE_NOT_READY" in healthz_body or "GATEWAY_SERVICE_UNREACHABLE" in healthz_body,
                f"Corpo inesperado do healthz: {healthz_body}",
            )

            # 4. Checks that the CLI runs inside the container
            exit_code, output = container.exec(["omnirtksync", "--help"])
            self.assertEqual(exit_code, 0, f"Comando omnirtksync --help falhou com código {exit_code}: {output}")
            output_text = output.decode("utf-8")
            self.assertIn("omnirtksync", output_text.lower())
            self.assertIn("--daemon", output_text)


class TestContainerPrerequisites(unittest.TestCase):
    def test_optional_run_can_skip_missing_dependencies(self):
        with patch.dict(os.environ, clear=True), patch.dict(sys.modules, {"testcontainers": None}):
            with self.assertRaises(unittest.SkipTest):
                TestOmniRTKSyncContainer.setUpClass()

    def test_requested_image_cannot_skip_missing_dependencies(self):
        with patch.dict(os.environ, {"TEST_DOCKER_IMAGE": "requested-image:test"}), patch.dict(
            sys.modules, {"testcontainers": None}
        ):
            with self.assertRaisesRegex(RuntimeError, "requested-image:test"):
                TestOmniRTKSyncContainer.setUpClass()

    def test_requested_image_must_already_exist_locally(self):
        docker = Mock()
        client = docker.from_env.return_value
        client.images.get.side_effect = LookupError("missing local image")
        with patch.dict(os.environ, {"TEST_DOCKER_IMAGE": "requested-image:test"}), patch.dict(
            sys.modules, {"docker": docker, "testcontainers": Mock()}
        ):
            with self.assertRaisesRegex(RuntimeError, "missing local image"):
                TestOmniRTKSyncContainer.setUpClass()
        client.images.get.assert_called_once_with("requested-image:test")
        client.images.build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
