from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from app.crm import MockCRMAdapter
from app.graph import AgentDeps, build_graph
from app.llm import QualificationExtraction


class FakeLLM:
    """Stands in for GeminiAgent — no network call, deterministic output."""

    def __init__(self, extraction: QualificationExtraction, proposal_text: str = "Here is your proposal."):
        self._extraction = extraction
        self._proposal_text = proposal_text
        self.calls = 0

    def extract_qualification(self, raw_message: str, known_context: str = "") -> QualificationExtraction:
        self.calls += 1
        return self._extraction

    def draft_proposal_copy(self, deal_summary: str) -> str:
        return self._proposal_text


def _build_test_deps(extraction: QualificationExtraction) -> AgentDeps:
    return AgentDeps(
        llm=FakeLLM(extraction),
        crm=MockCRMAdapter(),
        store=InMemoryStore(),
        checkpointer=MemorySaver(),
    )


def test_hot_lead_with_pricing_question_goes_to_proposal():
    extraction = QualificationExtraction(
        budget_band="2l_plus", decision_maker=True, urgency="this_month", sentiment="interested"
    )
    deps = _build_test_deps(extraction)
    graph = build_graph(deps)

    state = {
        "lead_id": "lead-001",
        "source": "ads_referral",
        "name": "Asha",
        "raw_message": "Can you send a quote for this?",
        "consent_given": True,
    }
    result = graph.invoke(state, config={"configurable": {"thread_id": "lead-001"}})

    assert result["label"] == "hot"
    assert result["deal_stage"] == "PROPOSAL_SENT"
    assert "proposal" in result["reply_draft"].lower() or result["reply_draft"] == "Here is your proposal."
    assert result["crm_synced"] is True


def test_cold_lead_without_consent_drafts_no_message():
    extraction = QualificationExtraction(budget_band="unknown", urgency="exploring", sentiment="neutral")
    deps = _build_test_deps(extraction)
    graph = build_graph(deps)

    state = {
        "lead_id": "lead-002",
        "source": "website",
        "raw_message": "just browsing",
        "consent_given": False,
    }
    result = graph.invoke(state, config={"configurable": {"thread_id": "lead-002"}})

    assert result["label"] == "cold"
    assert result["reply_draft"] is None
    assert result["next_action"] == "no_message_no_consent"


def test_long_term_memory_persists_across_separate_invocations():
    """Simulates the SAME lead messaging again days later in a brand-new
    thread/conversation. The second run should know about prior context
    even though it's a different `thread_id` — proving long-term memory
    (the Store) is separate from short-term per-thread checkpointing."""
    extraction = QualificationExtraction(
        budget_band="50k_2l", decision_maker=True, urgency="this_quarter", sentiment="interested"
    )
    deps = _build_test_deps(extraction)
    graph = build_graph(deps)

    first_state = {
        "lead_id": "lead-003",
        "source": "whatsapp",
        "raw_message": "Hi, interested in your service",
        "consent_given": True,
    }
    graph.invoke(first_state, config={"configurable": {"thread_id": "conversation-1"}})

    # New conversation (new thread_id) weeks later, same lead_id
    second_state = {
        "lead_id": "lead-003",
        "source": "whatsapp",
        "raw_message": "Following up on my earlier question",
        "consent_given": True,
    }
    second_result = graph.invoke(second_state, config={"configurable": {"thread_id": "conversation-2"}})

    assert second_result["interaction_count"] == 2  # memory carried the count forward
    assert second_result["history_summary"] != ""  # summary from turn 1 was loaded
