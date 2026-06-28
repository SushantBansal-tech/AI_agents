"""
Deterministic scoring engine.

Deliberately NOT an LLM call. Scoring is the one thing a founder/manager
will audit line by line ("why is this lead hot?") — it needs to be a rule
they can read, not a black box. Keep this file boring and testable.

The rubric is config-driven (see DEFAULT_RUBRIC) so it can be overridden
per-tenant/per-industry without touching code.
"""
from dataclasses import dataclass, field
from typing import Dict

from app.state import Label, QualificationAnswers


@dataclass
class ScoringRubric:
    budget_in_range_points: int = 30
    decision_maker_points: int = 25
    urgency_points: Dict[str, int] = field(
        default_factory=lambda: {"this_month": 25, "this_quarter": 10, "exploring": 0}
    )
    fast_reply_points: int = 10
    high_intent_source_points: int = 10
    no_response_penalty: int = -40

    hot_threshold: int = 70
    warm_threshold: int = 40

    high_intent_sources: tuple = ("ads_referral", "linkedin", "call")


DEFAULT_RUBRIC = ScoringRubric()


def score_lead(
    qualification: QualificationAnswers,
    *,
    source: str,
    replied_within_hour: bool = False,
    consecutive_no_response: int = 0,
    rubric: ScoringRubric = DEFAULT_RUBRIC,
) -> int:
    score = 0

    if qualification.get("budget_band") and qualification.get("budget_band") != "unknown":
        score += rubric.budget_in_range_points

    if qualification.get("decision_maker") is True:
        score += rubric.decision_maker_points

    urgency = qualification.get("urgency") or "exploring"
    score += rubric.urgency_points.get(urgency, 0)

    if replied_within_hour:
        score += rubric.fast_reply_points

    if source in rubric.high_intent_sources:
        score += rubric.high_intent_source_points

    if consecutive_no_response >= 2:
        score += rubric.no_response_penalty

    return max(score, 0)


def label_for_score(score: int, rubric: ScoringRubric = DEFAULT_RUBRIC) -> Label:
    if score >= rubric.hot_threshold:
        return "hot"
    if score >= rubric.warm_threshold:
        return "warm"
    return "cold"
