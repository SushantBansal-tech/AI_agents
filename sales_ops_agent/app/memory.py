"""
Long-term memory.

Important distinction production teams get wrong:

  - LangGraph's CHECKPOINTER (see graph.py) gives you SHORT-TERM memory:
    state within one thread/conversation, so a crashed process can resume
    mid-conversation. It is keyed by thread_id and is conversation-scoped.

  - LangGraph's STORE gives you LONG-TERM memory: a persistent, cross-thread
    key-value store keyed by namespace (here: ("leads", lead_id)). This is
    what lets the agent remember "we spoke to this lead 3 weeks ago, they
    were warm, budget was 2-5L, they went quiet" even though that was a
    completely different conversation/thread.

For dev we use InMemoryStore (wiped on restart). For production, swap in
a Postgres-backed store (`langgraph.store.postgres.PostgresStore`) so
memory survives restarts and is shared across multiple app instances —
see config.use_postgres_memory_store and the README for the swap.

We deliberately store a SUMMARY, not the full raw transcript. Raw history
grows unbounded and re-feeding it to the LLM every turn is expensive and
leaks unnecessary PII into every prompt. Summarization keeps memory compact.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from langgraph.store.base import BaseStore

NAMESPACE = "leads"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_lead_memory(store: BaseStore, lead_id: str) -> Dict[str, Any]:
    """Returns the persisted profile for a lead, or a fresh default."""
    item = store.get((NAMESPACE, lead_id), "profile")
    if item is None:
        return {
            "history_summary": "",
            "prior_score": 0,
            "interaction_count": 0,
            "consecutive_no_response": 0,
            "last_seen_at": None,
            "qualification": {},
        }
    return item.value


def save_lead_memory(store: BaseStore, lead_id: str, profile: Dict[str, Any]) -> None:
    profile["last_seen_at"] = _now()
    store.put((NAMESPACE, lead_id), "profile", profile)


def merge_qualification(existing: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """
    Later answers fill gaps, never silently overwrite a real answer with
    a null/unknown one — a lead saying "not sure on budget yet" in turn 3
    shouldn't erase a clear budget figure they gave in turn 1.
    """
    merged = dict(existing)
    for key, value in new.items():
        if value not in (None, "", "unknown"):
            merged[key] = value
    return merged


def summarize_for_storage(
    previous_summary: str,
    latest_message: str,
    qualification: Dict[str, Any],
    max_chars: int = 800,
) -> str:
    """
    Cheap, deterministic rolling summary (no LLM call needed for this part —
    it's just bookkeeping). If you want richer summarization, route this
    through llm.summarize_conversation() instead; kept simple here so
    memory updates never depend on an external API being up.
    """
    fragments = []
    if previous_summary:
        fragments.append(previous_summary)
    if qualification:
        bits = ", ".join(f"{k}={v}" for k, v in qualification.items() if v)
        if bits:
            fragments.append(f"Known: {bits}.")
    if latest_message:
        trimmed = latest_message.strip().replace("\n", " ")[:160]
        fragments.append(f"Last said: \"{trimmed}\"")
    combined = " | ".join(fragments)
    return combined[-max_chars:]  # keep most recent context if it grows long
