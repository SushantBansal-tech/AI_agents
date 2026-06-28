"""
The single shared state object every LangGraph node reads/writes.

Kept as a TypedDict (not a Pydantic model) because that's what LangGraph's
StateGraph expects natively for partial-update merging between nodes.
Validation happens at the *boundary* (webhooks.py) using Pydantic, not here.
"""
from typing import Any, Dict, List, Literal, Optional, TypedDict

Channel = Literal["whatsapp", "website", "email", "linkedin", "ads", "call"]
Label = Literal["hot", "warm", "cold", "unscored"]
DealStage = Literal[
    "NEW", "CONTACTED", "QUALIFIED", "PROPOSAL_SENT", "NEGOTIATION", "WON", "LOST"
]


class QualificationAnswers(TypedDict, total=False):
    budget_band: Optional[str]
    decision_maker: Optional[bool]
    pain_point: Optional[str]
    urgency: Optional[str]  # "this_month" | "this_quarter" | "exploring"


class LeadState(TypedDict, total=False):
    # --- identity / ingestion ---
    lead_id: str
    source: Channel
    name: Optional[str]
    phone: Optional[str]
    email: Optional[str]
    company: Optional[str]
    raw_message: str
    consent_given: bool
    opted_out: bool

    # --- long-term memory (loaded at the start of every run) ---
    history_summary: str
    prior_score: int
    interaction_count: int

    # --- this-turn processing ---
    qualification: QualificationAnswers
    score: int
    label: Label
    deal_stage: DealStage
    deal_value: Optional[float]

    # --- outputs ---
    reply_draft: Optional[str]
    next_action: Optional[str]
    crm_synced: bool

    # --- error / observability ---
    error: Optional[str]
    trace: List[Dict[str, Any]]
