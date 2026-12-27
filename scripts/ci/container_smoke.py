"""Start a CI-built API or Worker image against a throwaway database and probe its health.

Usage: python3 scripts/ci/container_smoke.py {api|worker} IMAGE

Everything runs on a new ``--internal`` Docker network (no route to the internet, no published
ports) under uniquely named containers, all removed at the end. The providers are fakes and the
only credential is the throwaway database's own. The API image also runs the Alembic migrations
first, as a deploy does. Standard library only.
"""

from __future__ import annotations

import subprocess
import sys
import time
import uuid
from collections.abc import Callable

POSTGRES_IMAGE = "pgvector/pgvector:0.8.6-pg18"  # same as the CI service and compose.yaml
SERVICES = ("api", "worker")
PORT = 8080  # not the image default, so this also checks that PORT is honoured (Cloud Run)
HEALTH_PATHS = ("/health/live", "/health/ready")
DB_PASSWORD = "knowserve_local_only"

Runner = Callable[..., "subprocess.CompletedProcess[str]"]


class SmokeError(RuntimeError):
    pass


def _run(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


class Smoke:
    def __init__(
        self,
        service: str,
        image: str,
        run: Runner = _run,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = 60,
    ) -> None:
        if service not in SERVICES:
            raise ValueError(f"unknown service: {service}")
        self.service = service
        self.image = image
        self.run = run
        self.sleep = sleep
        self.attempts = attempts
        prefix = f"ks-smoke-{service}-{uuid.uuid4().hex[:8]}"
        self.network = f"{prefix}-net"
        self.db = f"{prefix}-db"
        self.migrate = f"{prefix}-migrate"
        self.app = f"{prefix}-app"

    def _docker(self, *args: str, timeout: float = 60) -> str:
        result = self.run(["docker", *args], timeout=timeout)
        if result.returncode != 0:
            raise SmokeError(f"docker {args[0]} failed: {result.stdout}{result.stderr}")
        return result.stdout

    def _environment(self) -> list[str]:
        values = {
            "KS_ENV": "ci",
            "KS_DATABASE_URL": (
                f"postgresql+asyncpg://knowserve:{DB_PASSWORD}@{self.db}:5432/knowserve"
            ),
            "KS_LLM_PROVIDER": "fake",
            "KS_EMBEDDING_PROVIDER": "fake",
            "PORT": str(PORT),
        }
        return [part for key, value in values.items() for part in ("-e", f"{key}={value}")]

    def _wait(self, what: str, container: str, command: list[str]) -> None:
        last = ""
        for _ in range(self.attempts):
            result = self.run(["docker", "exec", container, *command], timeout=30)
            if result.returncode == 0:
                return
            last = f"{result.stdout}{result.stderr}".strip()
            state = self._docker("inspect", "-f", "{{.State.Running}}", container).strip()
            if state != "true":
                raise SmokeError(f"{what}: the container exited")
            self.sleep(1)
        raise SmokeError(f"{what}: not healthy after {self.attempts} attempts: {last[-500:]}")

    def _check(self) -> None:
        self._docker("network", "create", "--internal", self.network)
        self._docker(
            "run", "-d", "--name", self.db, "--network", self.network,
            "-e", "POSTGRES_USER=knowserve",
            "-e", f"POSTGRES_PASSWORD={DB_PASSWORD}",
            "-e", "POSTGRES_DB=knowserve",
            POSTGRES_IMAGE,
            timeout=300,
        )  # fmt: skip
        # TCP on purpose: the temporary server of the first-run init listens on the socket only.
        self._wait(
            "database",
            self.db,
            ["pg_isready", "-h", "127.0.0.1", "-U", "knowserve", "-d", "knowserve"],
        )
        if self.service == "api":
            self._docker(
                "run", "--name", self.migrate, "--network", self.network, *self._environment(),
                self.image,
                "alembic", "-c", "packages/backend_core/alembic.ini", "upgrade", "head",
                timeout=180,
            )  # fmt: skip
            print("migrations applied")
        self._docker(
            "run", "-d", "--name", self.app, "--network", self.network, *self._environment(),
            self.image,
        )  # fmt: skip
        for path in HEALTH_PATHS:
            # By container name, not localhost: the server must listen on the network interface.
            url = f"http://{self.app}:{PORT}{path}"
            probe = f"import urllib.request; urllib.request.urlopen('{url}', timeout=5)"
            self._wait(path, self.app, ["python", "-c", probe])
            print(f"{self.service} {path}: ok")

    def _print_logs(self) -> None:
        for container in (self.migrate, self.app, self.db):
            result = self.run(["docker", "logs", "--tail", "100", container], timeout=60)
            if result.returncode == 0:
                print(f"--- logs: {container}\n{result.stdout}{result.stderr}")

    def _cleanup(self) -> None:
        # Best effort: names that were never created just make these commands fail.
        for container in (self.app, self.migrate, self.db):
            self.run(["docker", "rm", "-f", "-v", container], timeout=60)
        self.run(["docker", "network", "rm", self.network], timeout=60)

    def execute(self) -> None:
        try:
            self._check()
        except Exception:
            self._print_logs()
            raise
        finally:
            self._cleanup()


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in SERVICES:
        print("usage: container_smoke.py {api|worker} IMAGE", file=sys.stderr)
        return 2
    try:
        Smoke(argv[0], argv[1]).execute()
    except (SmokeError, subprocess.TimeoutExpired) as exc:
        print(f"::error::container smoke failed for {argv[0]}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
