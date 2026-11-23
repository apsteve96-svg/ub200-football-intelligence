"""Conservative quality gates: missing evidence leads to abstention, not invented facts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Iterable

from .domain import Evidence, EvidenceStatus, EvidenceType


class DecisionStatus(StrEnum):
    READY = "ready"
    ABSTAIN = "abstain"


@dataclass(frozen=True, slots=True)
class QualityIssue:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class QualityDecision:
    status: DecisionStatus
    issues: tuple[QualityIssue, ...]
    usable_evidence: tuple[Evidence, ...]

    @property
    def can_publish_analysis(self) -> bool:
        return self.status is DecisionStatus.READY


DEFAULT_MAX_AGE = {
    EvidenceType.INJURY: timedelta(hours=36),
    EvidenceType.SUSPENSION: timedelta(days=7),
    EvidenceType.RETURN: timedelta(hours=36),
    EvidenceType.LINEUP: timedelta(hours=3),
    EvidenceType.TEAM_NEWS: timedelta(hours=48),
    EvidenceType.STANDINGS: timedelta(days=3),
    EvidenceType.ODDS: timedelta(minutes=30),
    EvidenceType.STATISTIC: timedelta(days=14),
}


def assess_evidence(
    evidence: Iterable[Evidence],
    *,
    now: datetime | None = None,
    max_age: dict[EvidenceType, timedelta] | None = None,
    require_confirmed_availability: bool = False,
) -> QualityDecision:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    ages = {**DEFAULT_MAX_AGE, **(max_age or {})}
    usable: list[Evidence] = []
    issues: list[QualityIssue] = []
    seen_ids: set[str] = set()

    for item in evidence:
        if item.evidence_id in seen_ids:
            issues.append(QualityIssue("duplicate_evidence", f"Duplicate evidence: {item.evidence_id}"))
            continue
        seen_ids.add(item.evidence_id)

        if item.status in {EvidenceStatus.DISPUTED, EvidenceStatus.RETRACTED, EvidenceStatus.UNKNOWN}:
            issues.append(QualityIssue("untrusted_status", f"Evidence {item.evidence_id} is {item.status}"))
            continue

        reference_time = item.published_at or item.retrieved_at
        if reference_time > now:
            issues.append(QualityIssue("future_evidence", f"Evidence {item.evidence_id} is future-dated"))
            continue
        if now - reference_time > ages[item.evidence_type]:
            issues.append(QualityIssue("stale_evidence", f"Evidence {item.evidence_id} is stale"))
            continue

        if require_confirmed_availability and item.evidence_type in {
            EvidenceType.INJURY, EvidenceType.SUSPENSION, EvidenceType.RETURN, EvidenceType.LINEUP
        } and item.status is not EvidenceStatus.CONFIRMED:
            issues.append(QualityIssue("not_confirmed", f"Evidence {item.evidence_id} is not confirmed"))
            continue

        usable.append(item)

    status = DecisionStatus.READY if not issues else DecisionStatus.ABSTAIN
    return QualityDecision(status, tuple(issues), tuple(usable))
