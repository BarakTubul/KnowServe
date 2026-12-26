"""The chat-failure alert also counts the conversational design (OPEN-51).

The log-based metric in ``gcp_monitoring_m4.tf`` matches logger names and one exact message. These
tests tie that filter to what the conversational chat really logs. A scripted provider only.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import pytest
from test_m4_stream import (  # noqa: F401, F811  (make_rig is a fixture)
    FIN,
    Factory,
    MakeUser,
    _events,
    _indexed,
    make_rig,
)
from test_m6_conversational import QueryProvider, _captured, _mode
from test_m6_truncation import _model, _stream

from knowserve_api.chat import conversational, stream

pytestmark = [pytest.mark.m6, pytest.mark.chat, pytest.mark.api, pytest.mark.integration]

ALERT_TF = Path(__file__).parents[3] / "infra" / "terraform" / "gcp_monitoring_m4.tf"
MESSAGE = "chat model failed"


def _alert_loggers() -> set[str]:
    return set(re.findall(r'jsonPayload\.logger=\\"([^"\\]+)\\"', ALERT_TF.read_text("utf-8")))


def test_open51_the_alert_counts_both_chat_loggers_with_the_same_threshold() -> None:
    text = ALERT_TF.read_text("utf-8")
    assert _alert_loggers() == {stream.logger.name, conversational.logger.name}
    assert f'jsonPayload.message=\\"{MESSAGE}\\"' in text
    assert re.search(r"threshold_value\s*=\s*2\b", text)
    assert re.search(r'alignment_period\s*=\s*"900s"', text)


@pytest.mark.parametrize(
    ("finish", "error_class"),
    [("stop", None), ("error", "provider_stream_error"), ("length", "provider_length_limit")],
    ids=["good answer", "provider error", "cut answer"],
)
async def test_open51_a_failed_conversational_answer_logs_one_record_the_alert_counts(
    make_rig: Any,  # noqa: F811
    make_user: MakeUser,
    make_session: Any,
    session_factory: Factory,
    caplog: pytest.LogCaptureFixture,
    finish: str,
    error_class: str | None,
) -> None:
    await _indexed(session_factory, title="Policy")
    model, _ = _model(_stream({"content": "Half an answer"}, finish=finish))
    rig = await make_rig(model=model, provider=QueryProvider())
    await _mode(session_factory, "conversational_all")
    session = await make_session(await make_user("registered"), department_id=FIN)

    with _captured(caplog):
        events = _events((await rig.ask(session, "What is the limit?")).text)

    counted = [
        r for r in caplog.records if r.name in _alert_loggers() and r.getMessage() == MESSAGE
    ]
    assert events[-1][0] == ("done" if error_class is None else "error")
    assert [getattr(r, "error_class", None) for r in counted] == (
        [] if error_class is None else [error_class]
    )
    assert all(r.levelno == logging.WARNING for r in counted)
