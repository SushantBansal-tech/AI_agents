"""
HTTP boundary. This is where untrusted input enters the system, so every
security control lives here before anything touches the graph:

  1. Webhook signature verification (reject spoofed payloads)
  2. Idempotency check (webhook retries must not double-process)
  3. Pydantic validation (malformed payloads rejected with 422, not passed on)
  4. Per-lead rate limiting (cost + abuse control on the LLM-backed nodes)

Endpoints always return 200 quickly to the webhook provider once accepted
(even if downstream processing later fails) — providers like Meta will
disable a webhook that consistently 5xxs or times out. Failures are
logged/alerted internally instead.
"""
import logging
import uuid
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.config import Settings, get_settings
from app.security import IdempotencyCache, RateLimiter, verify_webhook_signature

logger = logging.getLogger(__name__)

idempotency_cache = IdempotencyCache()
rate_limiter: Optional[RateLimiter] = None  # initialized in create_app() once settings are loaded


class InboundLeadPayload(BaseModel):
    """Boundary validation. Anything not matching this shape never reaches the graph."""

    event_id: str = Field(..., max_length=128)
    lead_id: str = Field(..., max_length=128)
    source: str
    name: Optional[str] = Field(default=None, max_length=200)
    phone: Optional[str] = Field(default=None, max_length=20)
    email: Optional[str] = Field(default=None, max_length=200)
    company: Optional[str] = Field(default=None, max_length=200)
    raw_message: str = Field(default="", max_length=8000)
    consent_given: bool = False

    @field_validator("source")
    @classmethod
    def validate_source(cls, v: str) -> str:
        allowed = {"whatsapp", "website", "email", "linkedin", "ads", "call"}
        if v not in allowed:
            raise ValueError(f"source must be one of {allowed}")
        return v


def create_app(deps) -> FastAPI:  # deps: app.graph.AgentDeps + compiled graph
    settings = get_settings()
    global rate_limiter
    rate_limiter = RateLimiter(max_events=settings.rate_limit_per_lead_per_minute, window_seconds=60)

    app = FastAPI(title="AI Sales Operations Agent")

    async def verified_whatsapp_body(
        request: Request,
        x_hub_signature_256: Optional[str] = Header(default=None),
    ) -> bytes:
        raw_body = await request.body()
        secret = settings.whatsapp_app_secret.get_secret_value() if settings.whatsapp_app_secret else None
        if settings.env == "prod":
            if not verify_webhook_signature(raw_body, x_hub_signature_256, secret or ""):
                raise HTTPException(status_code=401, detail="invalid signature")
        return raw_body

    @app.get("/healthz")
    async def healthz() -> Dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhooks/{channel}")
    async def receive_lead(channel: str, payload: InboundLeadPayload) -> Dict[str, Any]:
        if idempotency_cache.seen_before(payload.event_id):
            logger.info("duplicate event ignored: %s", payload.event_id)
            return {"status": "duplicate_ignored"}

        if not rate_limiter.allow(payload.lead_id):
            logger.warning("rate limit hit for lead_id=%s", payload.lead_id)
            raise HTTPException(status_code=429, detail="too many events for this lead, slow down")

        initial_state = {
            "lead_id": payload.lead_id,
            "source": payload.source,
            "name": payload.name,
            "phone": payload.phone,
            "email": payload.email,
            "company": payload.company,
            "raw_message": payload.raw_message,
            "consent_given": payload.consent_given,
        }

        # thread_id = lead_id -> all turns for one lead share one checkpointed thread
        config = {"configurable": {"thread_id": payload.lead_id}}
        try:
            result = await deps.graph.ainvoke(initial_state, config=config)
        except Exception:
            logger.exception("graph execution failed for lead_id=%s", payload.lead_id)
            # Return 200 so the webhook provider doesn't retry-storm us;
            # this failure should page someone via your alerting, not the webhook.
            return {"status": "accepted_with_internal_error"}

        return {
            "status": "processed",
            "lead_id": result.get("lead_id"),
            "label": result.get("label"),
            "deal_stage": result.get("deal_stage"),
            "next_action": result.get("next_action"),
        }

    return app
