"""
The actual agent graph.

Flow:

  START -> ingest -> load_memory -> qualify (LLM) -> score (rules)
        -> crm_sync -> [route] -> follow_up        -> save_memory -> END
                               -> proposal          -> save_memory -> END

Two kinds of persistence are wired in at compile time:
  - `checkpointer`: short-term, per-thread (per-conversation) state so a
    crashed process can resume a multi-turn exchange. Keyed by thread_id.
  - `store`: long-term, cross-thread memory per lead (see app/memory.py).
    Keyed by lead_id, survives across completely separate conversations.

Both are injected via AgentDeps so this module has zero global state and
is trivially testable with mocks.
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore

from app.crm import CRMAdapter
from app.llm import GeminiAgent
from app.memory import load_lead_memory, merge_qualification, save_lead_memory, summarize_for_storage
from app.scoring import label_for_score, score_lead
from app.security import can_message
from app.state import LeadState

logger = logging.getLogger(__name__)


@dataclass
class AgentDeps:
    llm: GeminiAgent
    crm: CRMAdapter
    store: BaseStore
    checkpointer: BaseCheckpointSaver


def _trace(state: LeadState, node: str, **extra) -> dict:
    entry = {"node": node, "ts": datetime.now(timezone.utc).isoformat(), **extra}
    return {"trace": state.get("trace", []) + [entry]}


def build_graph(deps: AgentDeps):
    # ---- nodes -------------------------------------------------------
    def ingest_node(state: LeadState) -> dict:
        updates = {
            "deal_stage": state.get("deal_stage") or "NEW",
            "consent_given": bool(state.get("consent_given", False)),
            "opted_out": bool(state.get("opted_out", False)),
        }
        updates.update(_trace(state, "ingest"))
        return updates

    def load_memory_node(state: LeadState) -> dict:
        profile = load_lead_memory(deps.store, state["lead_id"])
        updates = {
            "history_summary": profile.get("history_summary", ""),
            "prior_score": profile.get("prior_score", 0),
            "interaction_count": profile.get("interaction_count", 0) + 1,
        }
        updates.update(_trace(state, "load_memory", interaction_count=updates["interaction_count"]))
        return updates

    def qualify_node(state: LeadState) -> dict:
        if not state.get("raw_message"):
            return _trace(state, "qualify_skipped")

        extraction = deps.llm.extract_qualification(
            raw_message=state["raw_message"],
            known_context=state.get("history_summary", ""),
        )
        prior_qual = state.get("qualification", {})
        merged = merge_qualification(prior_qual, extraction.model_dump())

        updates: dict = {"qualification": merged}
        # A clear soft-rejection should short-circuit to LOST regardless of score
        if extraction.sentiment == "not_interested":
            updates["deal_stage"] = "LOST"
        updates.update(_trace(state, "qualify", sentiment=extraction.sentiment))
        return updates

    def score_node(state: LeadState) -> dict:
        qualification = state.get("qualification", {})
        profile_no_response = 0  # wired to memory in a fuller implementation
        new_score = score_lead(
            qualification,
            source=state.get("source", "website"),
            consecutive_no_response=profile_no_response,
        )
        label = label_for_score(new_score)

        updates = {"score": new_score, "label": label}
        if state.get("deal_stage") not in ("LOST", "WON"):
            updates["deal_stage"] = "QUALIFIED" if label in ("hot", "warm") else "CONTACTED"
        updates.update(_trace(state, "score", score=new_score, label=label))
        return updates

    def crm_sync_node(state: LeadState) -> dict:
        deps.crm.upsert_lead(
            {
                "lead_id": state["lead_id"],
                "name": state.get("name"),
                "source": state.get("source"),
                "score": state.get("score"),
                "label": state.get("label"),
            }
        )
        deps.crm.update_deal_stage(state["lead_id"], state.get("deal_stage", "NEW"), state.get("deal_value"))
        updates = {"crm_synced": True}
        updates.update(_trace(state, "crm_sync"))
        return updates

    def follow_up_node(state: LeadState) -> dict:
        if not can_message(state.get("consent_given", False), state.get("opted_out", False)):
            updates = {"reply_draft": None, "next_action": "no_message_no_consent"}
            updates.update(_trace(state, "follow_up_blocked_no_consent"))
            return updates

        label = state.get("label", "cold")
        name = state.get("name") or "there"
        templates = {
            "hot": f"Hi {name}, thanks for the details — this looks like a great fit. "
                   f"Can we grab 15 minutes this week to talk specifics?",
            "warm": f"Hi {name}, thanks for sharing that. I'll follow up with some options "
                    f"that match what you're looking for shortly.",
            "cold": f"Hi {name}, thanks for reaching out — happy to help whenever the timing "
                    f"is right on your end.",
        }
        updates = {
            "reply_draft": templates.get(label, templates["cold"]),
            "next_action": "schedule_meeting" if label == "hot" else "nurture_sequence",
        }
        updates.update(_trace(state, "follow_up", label=label))
        return updates

    def proposal_node(state: LeadState) -> dict:
        qualification = state.get("qualification", {})
        deal_summary = (
            f"Company: {state.get('company', 'N/A')}; "
            f"Pain point: {qualification.get('pain_point', 'not specified')}; "
            f"Budget band: {qualification.get('budget_band', 'unknown')}; "
            f"Urgency: {qualification.get('urgency', 'unknown')}"
        )
        proposal_copy = deps.llm.draft_proposal_copy(deal_summary)
        updates = {
            "reply_draft": proposal_copy,
            "deal_stage": "PROPOSAL_SENT",
            "next_action": "send_proposal_pdf",
        }
        updates.update(_trace(state, "proposal"))
        return updates

    def save_memory_node(state: LeadState) -> dict:
        qualification = state.get("qualification", {})
        new_summary = summarize_for_storage(
            previous_summary=state.get("history_summary", ""),
            latest_message=state.get("raw_message", ""),
            qualification=qualification,
        )
        save_lead_memory(
            deps.store,
            state["lead_id"],
            {
                "history_summary": new_summary,
                "prior_score": state.get("score", 0),
                "interaction_count": state.get("interaction_count", 1),
                "qualification": qualification,
            },
        )
        updates = {"history_summary": new_summary}
        updates.update(_trace(state, "save_memory"))
        return updates

    # ---- routing -------------------------------------------------------
    def route_after_score(state: LeadState) -> str:
        if state.get("deal_stage") == "LOST":
            return "follow_up"  # still send a polite closing message via templates
        wants_pricing = "price" in (state.get("raw_message") or "").lower() \
            or "quote" in (state.get("raw_message") or "").lower() \
            or "proposal" in (state.get("raw_message") or "").lower()
        if state.get("label") == "hot" and wants_pricing:
            return "proposal"
        return "follow_up"

    # ---- graph assembly --------------------------------------------------
    graph = StateGraph(LeadState)
    graph.add_node("ingest", ingest_node)
    graph.add_node("load_memory", load_memory_node)
    graph.add_node("qualify", qualify_node)
    graph.add_node("score", score_node)
    graph.add_node("crm_sync", crm_sync_node)
    graph.add_node("follow_up", follow_up_node)
    graph.add_node("proposal", proposal_node)
    graph.add_node("save_memory", save_memory_node)

    graph.add_edge(START, "ingest")
    graph.add_edge("ingest", "load_memory")
    graph.add_edge("load_memory", "qualify")
    graph.add_edge("qualify", "score")
    graph.add_edge("score", "crm_sync")
    graph.add_conditional_edges("crm_sync", route_after_score, {"follow_up": "follow_up", "proposal": "proposal"})
    graph.add_edge("follow_up", "save_memory")
    graph.add_edge("proposal", "save_memory")
    graph.add_edge("save_memory", END)
    

    return graph.compile(checkpointer=deps.checkpointer, store=deps.store)
