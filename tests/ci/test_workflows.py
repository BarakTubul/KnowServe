"""Pins the CI properties that merge and deploy safety rely on (text checks, no YAML library)."""

from __future__ import annotations

from pathlib import Path

WORKFLOWS = Path(__file__).parents[2] / ".github" / "workflows"


def _text(name: str) -> str:
    return (WORKFLOWS / name).read_text("utf-8")


def test_a_later_merge_cannot_cancel_the_ci_run_of_an_earlier_main_commit() -> None:
    ci = _text("ci.yml")
    assert "${{ github.event.pull_request.number || github.sha }}" in ci
    assert "cancel-in-progress: ${{ github.event_name == 'pull_request' }}" in ci


def test_ci_checks_the_terraform_files_for_secret_values() -> None:
    assert "run: python3 check_no_secrets.py" in _text("ci.yml")


def test_the_deploy_gate_requires_ci_required_on_the_exact_deployed_commit() -> None:
    deploy = _text("deploy.yml")
    assert "SHA: ${{ github.sha }}" in deploy
    assert "repos/$REPO/commits/$SHA/check-runs?check_name=ci-required" in deploy
    assert "completed:success) exit 0" in deploy
    assert "IMAGE_TAG: ${{ github.sha }}" in deploy
    assert "needs: gate" in deploy
