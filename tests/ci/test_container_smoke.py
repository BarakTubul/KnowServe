"""M0-10: the CI-built images are started and probed before they can be deployed (TEST-10)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "container_smoke", ROOT / "scripts" / "ci" / "container_smoke.py"
)
assert _SPEC and _SPEC.loader
smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(smoke)


class FakeDocker:
    def __init__(self, fail: str | None = None, running: str = "true") -> None:
        self.fail = fail
        self.running = running
        self.calls: list[list[str]] = []

    def __call__(self, args: list[str], timeout: float = 60) -> subprocess.CompletedProcess[str]:
        self.calls.append(args)
        failed = self.fail is not None and self.fail in " ".join(args)
        out = self.running if args[1] == "inspect" else ""
        return subprocess.CompletedProcess(args, 1 if failed else 0, out, "boom" if failed else "")

    def commands(self, verb: str) -> list[str]:
        return [" ".join(call) for call in self.calls if call[1] == verb]


def _smoke(service: str, docker: FakeDocker):
    return smoke.Smoke(service, f"img-{service}", run=docker, sleep=lambda _: None, attempts=3)


def _assert_all_removed(instance, docker: FakeDocker) -> None:
    removed = " ".join(docker.commands("rm"))
    for name in (instance.app, instance.migrate, instance.db):
        assert name in removed
    assert any(instance.network in c for c in docker.commands("network") if " rm " in c)


@pytest.mark.parametrize("service", ["api", "worker"])
def test_m0_10_both_health_probes_run_against_the_built_image(service: str) -> None:
    docker = FakeDocker()
    instance = _smoke(service, docker)
    instance.execute()
    probes = " ".join(docker.commands("exec"))
    assert "/health/live" in probes and "/health/ready" in probes
    # Migrations are part of the API image only.
    assert any("alembic" in c for c in docker.commands("run")) == (service == "api")
    _assert_all_removed(instance, docker)


def test_m0_10_smoke_is_isolated_and_uses_fake_providers() -> None:
    docker = FakeDocker()
    _smoke("api", docker).execute()
    assert "--internal" in docker.commands("network")[0]
    runs = " ".join(docker.commands("run"))
    assert "KS_LLM_PROVIDER=fake" in runs and "KS_EMBEDDING_PROVIDER=fake" in runs
    assert "API_KEY" not in runs and "TOKEN" not in runs
    assert " -p " not in runs and "--publish" not in runs


@pytest.mark.parametrize(
    ("fail", "running"),
    [("alembic", "true"), ("/health/live", "false"), ("/health/ready", "true")],
)
def test_m0_10_a_failure_is_reported_with_logs_and_cleans_up(fail: str, running: str) -> None:
    docker = FakeDocker(fail=fail, running=running)
    instance = _smoke("api", docker)
    with pytest.raises(smoke.SmokeError):
        instance.execute()
    assert docker.commands("logs")
    _assert_all_removed(instance, docker)


def test_m0_10_bad_arguments_are_refused() -> None:
    assert smoke.main(["frontend", "image"]) == 2
    assert smoke.main(["api"]) == 2


def test_m0_10_ci_runs_the_smoke_on_the_one_built_image_inside_the_required_gate() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    job = ci.split("\n  docker-build:\n")[1].split("\n  terraform-validate:\n")[0]
    assert job.count("docker/build-push-action@") == 1
    assert "load: true" in job
    assert "container_smoke.py ${{ matrix.image }} knowserve-${{ matrix.image }}:ci" in job
    assert "continue-on-error" not in job
    gate = ci.split("\n  ci-required:\n")[1]
    assert "- docker-build\n" in gate
