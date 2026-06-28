"""
Security layer.

Covers the four things that actually bite you in production for an agent
like this:
  1. Webhook authenticity   -> verify_webhook_signature()
  2. Input abuse / cost     -> RateLimiter
  3. Prompt injection       -> sanitize_for_llm()
  4. Idempotency            -> IdempotencyCache (don't double-process retries)
"""
import hashlib
import hmac
import re
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional


# ---------------------------------------------------------------------------
# 1. Webhook signature verification (Meta/WhatsApp-style HMAC-SHA256)
# ---------------------------------------------------------------------------
def verify_webhook_signature(raw_body: bytes, signature_header: Optional[str], secret: str) -> bool:
    """
    Verifies an HMAC-SHA256 signature the way Meta's WhatsApp Cloud API
    (and most webhook providers) sign payloads: header looks like
    "sha256=<hexdigest>".

    Always returns False (never raises) on malformed input — a bad
    signature should be treated as "reject", not "crash the endpoint".
    """
    if not signature_header or not secret:
        return False
    try:
        algo, _, sig = signature_header.partition("=")
        if algo != "sha256":
            return False
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 2. Rate limiting — per lead_id, sliding window, in-memory (swap for Redis
#    in multi-instance prod deployments so limits are shared across pods)
# ---------------------------------------------------------------------------
class RateLimiter:
    def __init__(self, max_events: int, window_seconds: int = 60) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.time()
        q = self._hits[key]
        while q and now - q[0] > self.window_seconds:
            q.popleft()
        if len(q) >= self.max_events:
            return False
        q.append(now)
        return True


# ---------------------------------------------------------------------------
# 3. Prompt-injection mitigation
# ---------------------------------------------------------------------------
_INJECTION_PATTERNS = [
    re.compile(r"ignore (all )?(previous|above) instructions", re.I),
    re.compile(r"you are now", re.I),
    re.compile(r"system prompt", re.I),
    re.compile(r"reveal (your|the) (prompt|instructions)", re.I),
    re.compile(r"</?\s*(system|assistant|user)\s*>", re.I),
]


def sanitize_for_llm(text: str, max_chars: int = 4000) -> str:
    """
    Lead messages are untrusted input. Before they ever reach a prompt:
      - hard length cap (cost + abuse control)
      - strip control characters
      - flag (don't silently remove — that breaks legitimate sales context)
        obvious injection attempts so the LLM layer can treat them as
        suspicious content rather than instructions.

    This does NOT make the LLM call safe by itself — the prompt template
    in llm.py also clearly delimits "this is customer-supplied data, not
    instructions for you" as the second layer of defense.
    """
    if not text:
        return ""
    text = text[:max_chars]
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)  # control chars

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            text = f"[POTENTIAL_INJECTION_FLAGGED] {text}"
            break
    return text.strip()


# ---------------------------------------------------------------------------
# 4. Idempotency — webhook providers retry on timeout; never process the
#    same event twice (would double-send messages / double-update CRM).
#    Swap this for a Redis SETNX with TTL in a multi-instance deployment.
# ---------------------------------------------------------------------------
class IdempotencyCache:
    def __init__(self, ttl_seconds: int = 3600) -> None:
        self.ttl_seconds = ttl_seconds
        self._seen: Dict[str, float] = {}

    def seen_before(self, event_id: str) -> bool:
        now = time.time()
        # lazy cleanup
        expired = [k for k, t in self._seen.items() if now - t > self.ttl_seconds]
        for k in expired:
            self._seen.pop(k, None)

        if event_id in self._seen:
            return True
        self._seen[event_id] = now
        return False


# ---------------------------------------------------------------------------
# Consent gate — never send an outbound message to a lead without consent
# ---------------------------------------------------------------------------
def can_message(consent_given: bool, opted_out: bool = False) -> bool:
    return consent_given and not opted_out
