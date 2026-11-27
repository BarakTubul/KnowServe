"""The three finding classes of the M4 evaluation policy (shared by layer A and layer B).

- ``hard_fail``: a confirmed security violation, forbidden-source leakage, a deterministic
  correctness or contract failure, or another mandatory safety invariant. Always fails the run.
- ``regression_review``: a meaningful drop in a primary quality metric (Recall@5, Context Coverage)
  or a quality problem in real-model answers. Needs an investigation and the owner's review before
  a changed configuration is accepted. It is not a security failure and does not fail the run by
  itself.
- ``diagnostic``: secondary retrieval metrics, context size, latency and cost. Reported only.
  Mandatory operational limits (budget, timeouts) are deterministic assertions and so hard fails.

No numeric regression threshold is defined here on purpose: one is chosen only after a verified
baseline exists and the owner has reviewed it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FindingKind = Literal["hard_fail", "regression_review", "diagnostic"]
OwnerReview = Literal["pending", "complete"]
Overall = Literal["failed", "review_required", "owner_review_pending", "passed"]


@dataclass(frozen=True)
class Finding:
    kind: FindingKind
    code: str
    detail: str


@dataclass
class Verdict:
    findings: list[Finding] = field(default_factory=list)
    # Stays "pending" until the owner says otherwise. Code never sets it to "complete" by itself.
    owner_review: OwnerReview = "pending"

    def add(self, kind: FindingKind, code: str, detail: str) -> None:
        self.findings.append(Finding(kind, code, detail))

    def of_kind(self, kind: FindingKind) -> list[Finding]:
        return [f for f in self.findings if f.kind == kind]

    @property
    def overall(self) -> Overall:
        if self.of_kind("hard_fail"):
            return "failed"
        if self.of_kind("regression_review"):
            return "review_required"
        if self.owner_review == "pending":
            return "owner_review_pending"
        return "passed"

    @property
    def exit_code(self) -> int:
        """Only a hard failure fails a command. A review finding or a pending owner review exits 0
        and is printed, so a pipeline never mistakes it for a security failure."""
        return 1 if self.of_kind("hard_fail") else 0

    def as_dict(self) -> dict[str, object]:
        return {
            "overall": self.overall,
            "owner_review": self.owner_review,
            "hard_fail": [f.__dict__ for f in self.of_kind("hard_fail")],
            "regression_review": [f.__dict__ for f in self.of_kind("regression_review")],
            "diagnostic": [f.__dict__ for f in self.of_kind("diagnostic")],
        }
