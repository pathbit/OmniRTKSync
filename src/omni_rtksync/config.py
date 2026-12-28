"""Global settings and loading of this synchronizer's environment variables."""

import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .auth import (
    RECOVERY_FILE_NAME,
    ensure_recovery_hash,
    read_stored_credentials,
    read_db_credentials,
    write_db_credentials,
    validate_password_strength,
    resolve_recovery_hash,
    verify_credentials,
    is_recovery_credential,
)
from .boundary import parse_allowed_hosts, parse_trusted_proxies


# .gemini folder in the HOME of the process inside the container (it runs as
# root): a fixed discovery candidate, next to HOST_HOME. It has a name so that
# the test suite can point it at a temporary folder instead of reading the one
# of whoever runs it.
CONTAINER_GEMINI_DIR = "/root/.gemini"


def load_dotenv(dotenv_path: str = ".env") -> None:
    """Loads variables from a .env file into os.environ if they are not set."""
    if not os.path.isfile(dotenv_path):
        return
    try:
        with open(dotenv_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip()
                if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                    v = v[1:-1]
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


@dataclass
class Settings:
    """Runtime settings of this synchronizer."""
    db_path: str
    host_home: str = ""
    omniroute_url: str = "http://127.0.0.1:20128"
    sync_interval: int = 300
    refresh_margin: int = 900
    enable_web: bool = True
    web_host: str = "0.0.0.0"
    web_port: int = 9090
    credential_paths: List[str] = None
    dashboard_user: str = "admin"
    # No factory password: a static value is, by definition, a public credential.
    # The first access is made with the recovery credential, which is drawn at
    # random on first boot and written with mode 0600.
    dashboard_password: str = ""
    cron_interval: int = 300
    cron_enabled: bool = True
    # Live credential validation: asks the provider whether the key is still
    # accepted, instead of painting the row green just because a key exists.
    validate_credentials: bool = True
    validation_timeout: float = 8.0
    # When DASHBOARD_USER/DASHBOARD_PASSWORD come explicitly from the environment,
    # they become the source of truth and the file saved by the screen is ignored.
    # That is what allows running 100% headless (Docker, Kubernetes, CI) without
    # ever opening the dashboard to configure anything.
    dashboard_auth_from_env: bool = False
    # Reverse proxies whose `X-Forwarded-For` is honored (TRUSTED_PROXIES).
    trusted_proxies: tuple = ()
    # Names, besides the obvious ones, the dashboard answers to (ALLOWED_HOSTS).
    allowed_hosts: tuple = ()

    def get_recovery_file_path(self) -> str:
        """Path of the file that holds the locally generated recovery hash."""
        return os.path.join(os.path.dirname(self.get_auth_file_path()), RECOVERY_FILE_NAME)

    def get_recovery_hash(self) -> str:
        """Recovery hash in force (from the environment or generated on first boot)."""
        return resolve_recovery_hash(self.get_recovery_file_path())

    def ensure_recovery_hash(self) -> Tuple[str, bool]:
        """Ensures the recovery hash exists. Returns (hash, was_generated_now)."""
        return ensure_recovery_hash(self.get_recovery_file_path())

    def get_stored_credentials(self) -> Optional[Tuple[str, str]]:
        """Credentials written by the screen, or None when the environment is authoritative."""
        if self.dashboard_auth_from_env:
            return None
        # The dashboard SQLite is the source of truth; .dashboard_auth.json only exists
        # so that whoever already had a password before this change is not locked out.
        return read_db_credentials(self.get_prefs_path()) or read_stored_credentials(
            self.get_auth_file_path()
        )

    def verify_credentials(self, user: str, password: str) -> bool:
        """Validates a username/password pair, including the recovery credential."""
        return verify_credentials(
            user,
            password,
            stored=self.get_stored_credentials(),
            factory_user=self.dashboard_user,
            factory_password=self.dashboard_password,
            recovery_hash=self.get_recovery_hash(),
        )

    def is_recovery_credential(self, user: str, password: str) -> bool:
        """The recovery credential: `admin` with the value in force."""
        return is_recovery_credential(user, password, self.get_recovery_hash())

    def get_local_user(self) -> str:
        """The local dashboard account name: saved from the screen, else from the environment."""
        stored = self.get_stored_credentials()
        return stored[0] if stored else (self.dashboard_user or "admin")

    def get_prefs_path(self) -> str:
        """The dashboard SQLite database, where preferences and credentials live."""
        from .prefs import resolve_prefs_path

        return resolve_prefs_path(os.path.dirname(self.get_auth_file_path()))

    def has_stored_password(self) -> bool:
        """Whether a user-defined password already exists in the dashboard database."""
        if self.dashboard_auth_from_env:
            return True
        return read_db_credentials(self.get_prefs_path()) is not None

    def get_auth_file_path(self) -> str:
        base_dir = os.environ.get("DATA_DIR", "")
        if not base_dir and self.db_path:
            base_dir = os.path.dirname(self.db_path)
        # The directory is CREATED, not worked around. On first boot it does not exist
        # yet -- the gateway creates it when it starts -- and falling back to $HOME
        # wrote the preferences database, with the dashboard password in it, outside the
        # data volume: the password was lost when the container was recreated, and the
        # dashboard asked for the recovery credential again.
        if base_dir:
            try:
                os.makedirs(base_dir, exist_ok=True)
            except OSError:
                # Read-only or invalid path: only then is there nowhere to write, and $HOME is
                # the only place left.
                base_dir = ""
        if not base_dir or not os.path.isdir(base_dir):
            base_dir = os.path.expanduser("~")
        return os.path.join(base_dir, ".dashboard_auth.json")

    def get_auth_credentials(self) -> tuple[str, str]:
        # An explicit environment beats the file: without this, a single password change
        # on the screen would leave DASHBOARD_USER/DASHBOARD_PASSWORD inert forever.
        if self.dashboard_auth_from_env:
            return self.dashboard_user, self.dashboard_password

        auth_file = self.get_auth_file_path()
        if os.path.exists(auth_file):
            try:
                import json
                with open(auth_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                u = data.get("user") or self.dashboard_user
                p = data.get("password") or self.dashboard_password
                if u and p:
                    return str(u), str(p)
            except Exception:
                pass
        return self.dashboard_user, self.dashboard_password

    def is_default_password(self) -> bool:
        """Whether the dashboard is still running without its own password.

        The security warning depends on this: it goes away as soon as a password is
        saved in SQLite, not by comparison with some fixed text.
        """
        return not self.has_stored_password()

    def check_password_strength(self, new_pass: str) -> list:
        """Translation keys of the password rules the value does not meet."""
        return validate_password_strength(new_pass)

    def update_auth_credentials(self, user: str, new_pass: str) -> bool:
        """Writes the dashboard credentials to SQLite, as a hash.

        A weak password is refused: the strength policy is mandatory. In headless mode
        the environment cannot be changed from the screen, and writing here would
        create ghost state that get_auth_credentials would never read.
        """
        if self.dashboard_auth_from_env:
            return False

        new_pass = (new_pass or "").strip()
        if validate_password_strength(new_pass):
            return False

        final_user = (user or "").strip() or "admin"
        if not write_db_credentials(self.get_prefs_path(), final_user, new_pass):
            return False

        self.dashboard_user = final_user
        self.dashboard_password = new_pass
        # The plain-text file loses its reason to exist as soon as the password lives in
        # the database.
        try:
            os.remove(self.get_auth_file_path())
        except OSError:
            # The file may no longer exist -- and that is the common case, because the
            # password is created straight in the database. Failing here would revert a
            # password change that had already worked.
            pass
        return True

    @classmethod
    def from_env(cls, env_file: str = ".env") -> "Settings":
        load_dotenv(env_file)
        host_home = os.environ.get("HOST_HOME", "")
        if not host_home:
            if os.path.exists("/root/host") and os.path.isdir("/root/host"):
                host_home = "/root/host"
            elif os.path.exists("/host") and os.path.isdir("/host"):
                host_home = "/host"
            else:
                host_home = os.path.expanduser("~")

        default_paths = [
            os.environ.get("ANTIGRAVITY_TOKEN_PATH", ""),
            os.path.join(host_home, ".gemini", "oauth_creds.json"),
            os.path.join(host_home, ".gemini", "jetski-standalone-oauth-token"),
            os.path.join(host_home, ".config", "antigravity", "jetski-standalone-oauth-token"),
            # The fixed path is the HOME of the process inside the container: with a given
            # HOST_HOME that does not exist, it is not read either.
            os.path.join(CONTAINER_GEMINI_DIR, "jetski-standalone-oauth-token")
            if os.path.isdir(host_home)
            else "",
        ]
        valid_paths = [p for p in default_paths if p]

        # Discovery of the gateway SQLite database
        db_path = os.environ.get("DB_PATH", "")
        if not db_path:
            candidate_dbs = [
                "/app/data/storage.sqlite",
                "/app/data/data.sqlite",
                os.path.join(host_home, ".omniroute", "data", "storage.sqlite"),
                os.path.join(host_home, ".omniroute", "storage.sqlite"),
                os.path.join(host_home, ".omniroute", "data.sqlite"),
            ]
            for candidate in candidate_dbs:
                if os.path.exists(candidate):
                    db_path = candidate
                    break
            if not db_path:
                db_path = candidate_dbs[0]

        # What decides the "credential managed by the environment" mode is the PASSWORD,
        # never the username: a name alone is not a credential. With the previous rule,
        # the example docker-compose (DASHBOARD_USER=admin and an empty
        # DASHBOARD_PASSWORD) marked authentication as authoritative from the
        # environment, and the dashboard refused forever to set a password on the
        # screen. The install stayed stuck on the recovery credential and the security
        # warning never went away, because no password was ever saved in SQLite.
        env_user = os.environ.get("DASHBOARD_USER")
        env_pass = os.environ.get("DASHBOARD_PASSWORD")
        d_user = env_user or "admin"
        d_pass = env_pass or ""
        auth_from_env = bool(d_pass)

        sync_int = int(os.environ.get("SYNC_INTERVAL", "300"))
        cron_int = int(os.environ.get("CRON_INTERVAL", str(sync_int)))
        cron_on = os.environ.get("CRON_ENABLED", "1") not in ("0", "false", "no")

        return cls(
            db_path=db_path,
            host_home=host_home,
            omniroute_url=os.environ.get("OMNIROUTE_URL", "http://127.0.0.1:20128"),
            sync_interval=sync_int,
            refresh_margin=int(os.environ.get("REFRESH_MARGIN", "900")),
            enable_web=os.environ.get("ENABLE_WEB_DASHBOARD", "1") not in ("0", "false", "no"),
            web_host=os.environ.get("WEB_HOST", "0.0.0.0"),
            web_port=int(os.environ.get("WEB_PORT", "9090")),
            credential_paths=valid_paths,
            dashboard_user=d_user,
            dashboard_password=d_pass,
            cron_interval=cron_int,
            cron_enabled=cron_on,
            validate_credentials=os.environ.get("CREDENTIAL_CHECK_ENABLED", "1")
            not in ("0", "false", "no"),
            validation_timeout=float(os.environ.get("CREDENTIAL_CHECK_TIMEOUT", "8")),
            dashboard_auth_from_env=auth_from_env,
            trusted_proxies=parse_trusted_proxies(os.environ.get("TRUSTED_PROXIES", "")),
            allowed_hosts=parse_allowed_hosts(os.environ.get("ALLOWED_HOSTS", "")),
        )
