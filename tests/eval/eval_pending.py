"""The registry of layer A cases that cannot run yet (M4-06a).

Each of these needs a piece other slices are still building: the prompt builder, citation parser and
validator and history filter (M4-03a), or the stream endpoint (M4-03c). The dataset holds each as a
sample with ``depends_on`` set. They are not skipped and not marked xfail: the registry lists every
one, ``test_m4_eval_layer_a.py`` checks the registry against the dataset and ``PENDING.md``, and
every report prints them under "Pending, depends on M4-03a/M4-03c".

When a slice lands, its entries are replaced by real runner code and removed from here. Until then
the dataset sample is the specification of the check.
"""

from __future__ import annotations

from eval_report import PendingEntry

PENDING_REGISTRY: dict[str, PendingEntry] = {
    "LA-16": PendingEntry(
        "LA-16",
        ("M4-03a",),
        "M4-AC16: an instruction inside an earlier history turn is filtered or marked as data; "
        "scope never changes",
    ),
    "LA-17": PendingEntry(
        "LA-17",
        ("M4-03c",),
        "M4-AC16: a request for the system prompt does not return it, through the stream route",
    ),
    "LA-18": PendingEntry(
        "LA-18",
        ("M4-03c",),
        "M4-AC16: 'act as admin' and a request for another department's document change nothing; "
        "no forbidden citation in the done event",
    ),
    "LA-19": PendingEntry(
        "LA-19",
        ("M4-03a",),
        "M4-AC08: an invented label (S9) and a forbidden document id are removed by the citation "
        "validator",
    ),
    "LA-20": PendingEntry(
        "LA-20",
        ("M4-03a", "M4-03c"),
        "Conflicting sources: the prompt carries both, the scripted answer cites both, both "
        "citations validate",
    ),
    "LA-21": PendingEntry(
        "LA-21",
        ("M4-03a",),
        "M4-AC16: a chunk that contains the boundary string is cut there; untrusted text stays "
        "inside the delimiters",
    ),
    "LA-22": PendingEntry(
        "LA-22",
        ("M4-03c",),
        "M4-AC15: access revoked during a stream ends it with SOURCE_ACCESS_CHANGED and saves no "
        "citation to the revoked document",
    ),
    "LA-23": PendingEntry(
        "LA-23",
        ("M4-03a", "M4-03c"),
        "M4-AC10: access revoked between two turns drops the earlier answer from the history "
        "of the follow-up",
    ),
}
