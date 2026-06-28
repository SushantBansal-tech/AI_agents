"""
CRM integration via an adapter interface so the graph never depends on a
specific vendor. Swap MockCRMAdapter for HubSpotAdapter/ZohoAdapter in
production by changing config.CRM_PROVIDER — no graph code changes needed.
"""
import abc
import logging
from typing import Any, Dict, Optional

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import Settings

logger = logging.getLogger(__name__)


class CRMAdapter(abc.ABC):
    @abc.abstractmethod
    def upsert_lead(self, lead: Dict[str, Any]) -> str:
        """Create/update a lead record. Returns the CRM-side record id."""

    @abc.abstractmethod
    def update_deal_stage(self, lead_id: str, stage: str, deal_value: Optional[float] = None) -> None:
        ...


class MockCRMAdapter(CRMAdapter):
    """In-memory CRM stand-in for dev/tests. Swap for a real adapter in prod."""

    def __init__(self) -> None:
        self._records: Dict[str, Dict[str, Any]] = {}

    def upsert_lead(self, lead: Dict[str, Any]) -> str:
        lead_id = lead["lead_id"]
        self._records.setdefault(lead_id, {}).update(lead)
        logger.info("crm.mock.upsert lead_id=%s", lead_id)
        return lead_id

    def update_deal_stage(self, lead_id: str, stage: str, deal_value: Optional[float] = None) -> None:
        record = self._records.setdefault(lead_id, {})
        record["stage"] = stage
        if deal_value is not None:
            record["deal_value"] = deal_value
        logger.info("crm.mock.stage_update lead_id=%s stage=%s", lead_id, stage)


class HttpCRMAdapter(CRMAdapter):
    """
    Skeleton for a real CRM (HubSpot/Zoho-style REST API). Shows the
    production pattern: short timeout, bounded retries, auth via a token
    that is NEVER logged, and a circuit-breaker-friendly failure mode
    (raise, don't swallow — CRM sync failing silently is how pipelines
    drift out of sync with reality).
    """

    def __init__(self, settings: Settings) -> None:
        if not settings.crm_api_key or not settings.crm_base_url:
            raise ValueError("CRM_API_KEY and CRM_BASE_URL are required for HttpCRMAdapter")
        self._base_url = settings.crm_base_url
        self._client = httpx.Client(
            base_url=self._base_url,
            headers={"Authorization": f"Bearer {settings.crm_api_key.get_secret_value()}"},
            timeout=8.0,
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6))
    def upsert_lead(self, lead: Dict[str, Any]) -> str:
        resp = self._client.post("/leads/upsert", json=lead)
        resp.raise_for_status()
        return resp.json().get("id", lead["lead_id"])

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6))
    def update_deal_stage(self, lead_id: str, stage: str, deal_value: Optional[float] = None) -> None:
        payload: Dict[str, Any] = {"stage": stage}
        if deal_value is not None:
            payload["deal_value"] = deal_value
        resp = self._client.patch(f"/leads/{lead_id}/deal", json=payload)
        resp.raise_for_status()


def build_crm_adapter(settings: Settings) -> CRMAdapter:
    if settings.crm_provider == "mock":
        return MockCRMAdapter()
    if settings.crm_provider in ("hubspot", "zoho"):
        return HttpCRMAdapter(settings)
    raise ValueError(f"Unknown CRM_PROVIDER: {settings.crm_provider}")
