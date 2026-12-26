"""M4 chat contract (M4-01): states, statuses, error codes, the SSE wire schemas and the gate rule.

Owner-written. The slices of M4 implement behind these names (docs/milestones/M4/plan.md section
7). Changing a name, a code or a schema here needs the Owner's approval (WF-03).

Nothing here talks to a database, a provider or the network.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .identity import IdentityKind
from .web import AppError

# --- Admin availability setting (Q7, ADR 0016) ---------------------------------------------------

AiChatState = Literal["disabled", "admin_only", "enabled"]
AI_CHAT_STATES: tuple[AiChatState, ...] = ("disabled", "admin_only", "enabled")
AI_CHAT_STATE_KEY = "ai_chat_state"
# What a missing, unreadable or unknown value means. The gate fails closed (SEC-13).
AI_CHAT_STATE_DEFAULT: AiChatState = "disabled"


def parse_ai_chat_state(value: object) -> AiChatState:
    """The stored value as a state, or ``disabled`` for anything that is not exactly one of the
    three names (no case folding, no trimming)."""
    if value == "enabled":
        return "enabled"
    if value == "admin_only":
        return "admin_only"
    return "disabled"


# --- Chat mode (M6, decisions 2 and 11; CHAT-20) ----------------------------------------------
# How chat answers, next to the state that says who may chat. ``pipeline`` is the M4 design (one
# search per message on the message text). ``conversational_admins`` gives Admins the model-driven
# design with the ``search_documents`` tool and everyone else the pipeline; ``conversational_all``
# gives it to everyone. Stored in ``operational_settings`` under ``ai_chat_mode``.
AiChatMode = Literal["pipeline", "conversational_admins", "conversational_all"]
AI_CHAT_MODES: tuple[AiChatMode, ...] = ("pipeline", "conversational_admins", "conversational_all")
AI_CHAT_MODE_KEY = "ai_chat_mode"
# A missing, unreadable or unknown value means the design every test of M4 and M5 covers.
AI_CHAT_MODE_DEFAULT: AiChatMode = "pipeline"
EffectiveChatMode = Literal["pipeline", "conversational"]


def parse_ai_chat_mode(value: object) -> AiChatMode:
    """The stored value as a mode, or ``pipeline`` for anything that is not exactly one of the
    three names (no case folding, no trimming)."""
    if value == "conversational_admins":
        return "conversational_admins"
    if value == "conversational_all":
        return "conversational_all"
    return "pipeline"


def effective_chat_mode(mode: object, *, identity_kind: IdentityKind) -> EffectiveChatMode:
    """Which design answers this identity's next message (M6-AC01, M6-AC02). No I/O."""
    parsed = parse_ai_chat_mode(mode)
    if parsed == "conversational_all":
        return "conversational"
    if parsed == "conversational_admins" and identity_kind == "admin":
        return "conversational"
    return "pipeline"


# --- The search tool (M6 plan 7.2; CHAT-02, CHAT-04, CHAT-06 revised) --------------------------
# The one tool the model may call. It takes only a query text: the department, the permissions, the
# threshold and top_k come from the server session and settings, never from the model (CHAT-09).
SEARCH_DOCUMENTS_TOOL = "search_documents"
SEARCH_QUERY_MAX_CHARS = 500
SEARCH_DOCUMENTS_PARAMETERS: dict[str, object] = {
    "type": "object",
    "properties": {
        "query": {
            "type": "string",
            "description": "What to look for in the company documents, as a question or phrase.",
            "minLength": 1,
            "maxLength": SEARCH_QUERY_MAX_CHARS,
        },
        "translated_query": {
            "type": "string",
            "description": (
                "The same query translated into the other document language: Hebrew if query "
                "is in English, English if query is in Hebrew."
            ),
            "maxLength": SEARCH_QUERY_MAX_CHARS,
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}


def parse_search_query(arguments: object) -> str | None:
    """The query from a tool call's JSON arguments, or ``None`` when they are malformed (treated
    as no search, plan section 8). Extra keys are ignored, never used: scope is server-side."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict):
        return None
    query = arguments.get("query")
    if not isinstance(query, str):
        return None
    query = query.strip()
    if not query:
        return None
    return query[:SEARCH_QUERY_MAX_CHARS]


_HEBREW = re.compile("[\u0590-\u05ff]")


def parse_translated_query(arguments: object, query: str) -> str | None:
    """The optional translation of ``query``, or ``None`` when it is absent or unusable: not text,
    empty, or not in the other language (Hebrew letters in exactly one of the two)."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return None
    if not isinstance(arguments, dict):
        return None
    translated = arguments.get("translated_query")
    if not isinstance(translated, str):
        return None
    translated = translated.strip()[:SEARCH_QUERY_MAX_CHARS]
    if not translated or bool(_HEBREW.search(translated)) == bool(_HEBREW.search(query)):
        return None
    return translated


# Why chat is or is not available, as the status route reports it (CHAT-17, CHAT-20).
GateReason = Literal["ok", "ai_disabled", "admin_only", "emergency_override"]
StatusReason = Literal[
    "ok",
    "ai_disabled",
    "admin_only",
    "emergency_override",
    "global_quota",
    "user_quota",
    "budget",
    # The conversational design (M6 decision 9): the caller's daily cost allowance or the daily
    # message cap is used up.
    "user_allowance",
    "message_cap",
]


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    reason: GateReason


def decide_gate(
    state: object, *, override_active: bool, identity_kind: IdentityKind
) -> GateDecision:
    """The one rule of CHAT-20 and M4-AC29, with no I/O.

    The emergency override ``KS_AI_KILL_SWITCH`` outranks every state. Then ``disabled`` refuses
    everyone, the Admin included. ``admin_only`` allows an Admin only. ``enabled`` allows every
    eligible identity. Allowed here never means more than "the gate lets the request on": document
    and department authorization, the quotas and the budget still apply (SEC-17, no bypass).
    """
    if override_active:
        return GateDecision(False, "emergency_override")
    parsed = parse_ai_chat_state(state)
    if parsed == "enabled":
        return GateDecision(True, "ok")
    if parsed == "admin_only":
        if identity_kind == "admin":
            return GateDecision(True, "ok")
        return GateDecision(False, "admin_only")
    return GateDecision(False, "ai_disabled")


# --- Message and usage vocabulary ----------------------------------------------------------------

MessageRole = Literal["user", "assistant"]
MESSAGE_ROLES: tuple[MessageRole, ...] = ("user", "assistant")
MessageStatus = Literal["done", "streaming", "failed", "aborted"]
MESSAGE_STATUSES: tuple[MessageStatus, ...] = ("done", "streaming", "failed", "aborted")
UsageOutcome = Literal["done", "aborted", "failed", "not_found"]
USAGE_OUTCOMES: tuple[UsageOutcome, ...] = ("done", "aborted", "failed", "not_found")
CONVERSATION_TITLE_MAX_CHARS = 120
QUESTION_MAX_CHARS = 2000

# --- Errors --------------------------------------------------------------------------------------

# `AI_UNAVAILABLE` (503), `QUOTA_EXCEEDED` (429) and `ACTIVE_DEPARTMENT_REQUIRED` (409) already
# exist. These two are new in M4.
CHAT_BUSY = "CHAT_BUSY"
CONVERSATION_NOT_FOUND = "CONVERSATION_NOT_FOUND"


def chat_busy() -> AppError:
    """One active stream per user and `KS_CHAT_MAX_IN_FLIGHT_GLOBAL` globally (ADR 0015)."""
    return AppError(429, CHAT_BUSY, "Another answer is being written. Try again in a moment.")


def conversation_not_found() -> AppError:
    """One fixed body for an unknown, malformed, foreign, other-department or Demo-foreign id."""
    return AppError(404, CONVERSATION_NOT_FOUND, "Conversation not found")


def ai_unavailable() -> AppError:
    return AppError(503, "AI_UNAVAILABLE", "AI features are temporarily unavailable")


# --- SSE wire schemas (docs/milestones/M4/plan.md 7.4) -------------------------------------------

SseEventName = Literal["searching", "generating", "delta", "done", "error"]
SSE_EVENT_NAMES: tuple[SseEventName, ...] = ("searching", "generating", "delta", "done", "error")
TERMINAL_EVENTS: tuple[SseEventName, ...] = ("done", "error")
StreamErrorCode = Literal[
    "GENERATION_FAILED",
    "ANSWER_TIMEOUT",
    "SOURCE_ACCESS_CHANGED",
    "AI_UNAVAILABLE",
    "RETRIEVAL_FAILED",
    "ANSWER_TRUNCATED",
]
# A keepalive is a comment line, never a named event (the proxy and browsers ignore it).
SSE_KEEPALIVE = ": keepalive\n\n"


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchingEvent(_Event):
    """First event. A new conversation learns its id here."""

    conversation_id: uuid.UUID
    message_id: uuid.UUID


class GeneratingEvent(_Event):
    # 0 is allowed since M6 (OPEN-36 point 6): a conversational answer may use no search.
    # The pipeline still always reports at least 1, because it only generates with sources.
    sources: int = Field(ge=0)


class DeltaEvent(_Event):
    text: str


class DoneCitation(_Event):
    label: str = Field(pattern=r"^S[1-9][0-9]*$")
    document_id: uuid.UUID
    page: int = Field(ge=1)
    title: str


class DoneEvent(_Event):
    """The only terminal success event. ``text`` is the stored, citation-cleaned answer."""

    message_id: uuid.UUID
    text: str
    citations: list[DoneCitation]
    usage_available: bool


class ErrorEvent(_Event):
    """The only terminal failure event once the stream is open."""

    code: StreamErrorCode
    message: str


SSE_EVENT_MODELS: dict[SseEventName, type[_Event]] = {
    "searching": SearchingEvent,
    "generating": GeneratingEvent,
    "delta": DeltaEvent,
    "done": DoneEvent,
    "error": ErrorEvent,
}


def format_sse_event(name: SseEventName, event: _Event) -> str:
    """One named event as wire text. The payload is validated by its model and written as one
    ``data`` line of compact JSON, so a newline inside answer text can never split an event."""
    expected = SSE_EVENT_MODELS[name]
    if not isinstance(event, expected):
        raise TypeError(f"event {name!r} needs {expected.__name__}, got {type(event).__name__}")
    payload = json.dumps(event.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=False)
    return f"event: {name}\ndata: {payload}\n\n"
