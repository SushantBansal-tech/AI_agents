"""
Entrypoint. Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000

Wiring choices are intentionally centralized here (and nowhere else) so
swapping dev -> prod infra is a one-file change:
  - InMemoryStore/MemorySaver (dev)  vs Postgres-backed store/checkpointer (prod)
  - MockCRMAdapter (dev)             vs HubSpot/Zoho adapter (prod)
"""
from dataclasses import dataclass

from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from app.config import get_settings
from app.crm import build_crm_adapter
from app.graph import AgentDeps, build_graph
from app.llm import GeminiAgent
from app.logging_conf import configure_logging
from app.webhooks import create_app

settings = get_settings()
configure_logging(settings.log_level)


def build_checkpointer():
    if settings.use_postgres_memory_store:
        # PRODUCTION: persistent, shared across instances, survives restarts.
        #   from langgraph.checkpoint.postgres import PostgresSaver
        #   saver = PostgresSaver.from_conn_string(settings.database_url)
        #   saver.setup()
        #   return saver
        raise NotImplementedError(
            "Set up langgraph-checkpoint-postgres and uncomment the block above "
            "before enabling USE_POSTGRES_MEMORY_STORE in production."
        )
    return MemorySaver()


def build_store():
    if settings.use_postgres_memory_store:
        # PRODUCTION long-term memory store, same idea:
        #   from langgraph.store.postgres import PostgresStore
        #   store = PostgresStore.from_conn_string(settings.database_url)
        #   store.setup()
        #   return store
        raise NotImplementedError(
            "Set up a Postgres-backed Store before enabling USE_POSTGRES_MEMORY_STORE."
        )
    return InMemoryStore()


@dataclass
class GraphHandle:
    graph: object


def build_app():
    llm_agent = GeminiAgent(settings)
    crm_adapter = build_crm_adapter(settings)
    checkpointer = build_checkpointer()
    store = build_store()

    deps = AgentDeps(llm=llm_agent, crm=crm_adapter, store=store, checkpointer=checkpointer)
    compiled_graph = build_graph(deps)

    return create_app(GraphHandle(graph=compiled_graph))


app = build_app()
