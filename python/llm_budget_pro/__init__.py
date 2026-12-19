"""Client for llm-budget Pro (https://budget.tensorust.com): one LLM spend cap shared by
every process, machine and team, enforced before the call, with no proxy.

    from llm_budget_pro import Ledger, BudgetExhausted

    ledger = Ledger()                                  # reads LLM_BUDGET_PRO_KEY
    try:
        with ledger.lease("users/alice", 0.50) as lease:   # reserve up to $0.50 against every cap
            reply = client.chat.completions.create(...)    # your call, straight to the provider
            lease.spent(cost_of(reply), model="gpt-4.1", tags={"feature": "chat"})
    except BudgetExhausted as e:
        print("over budget at", e.binding_scope)

Leaving the ``with`` block settles the lease: what you reported with ``spent()`` is booked and
the rest goes back to the caps. A lease that is never settled is booked in full when it
expires. Keys and plans (including a free plan): https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=pypi
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

__all__ = ["Ledger", "Lease", "BudgetExhausted", "ProError"]
__version__ = "0.1.0"

DEFAULT_URL = "https://budget.tensorust.com"


class ProError(Exception):
    """The service refused the request or could not be reached."""

    def __init__(self, status: int, message: str):
        super().__init__(f"llm-budget Pro: HTTP {status}: {message}")
        self.status = status
        self.message = message


class BudgetExhausted(ProError):
    """A cap has nothing (or less than min_usd) left in its window."""

    def __init__(self, scope: str, binding_scope: Optional[str], requested_usd: float):
        super().__init__(402, f"budget exhausted at scope {binding_scope} (requested ${requested_usd:.4f} for {scope})")
        self.scope = scope
        self.binding_scope = binding_scope
        self.requested_usd = requested_usd


class Ledger:
    def __init__(self, key: Optional[str] = None, url: Optional[str] = None, timeout: float = 30.0):
        self.key = (key or os.environ.get("LLM_BUDGET_PRO_KEY", "")).strip()
        if not self.key.startswith("lbp_"):
            raise ValueError("an llm-budget Pro key starts with lbp_live_ (set LLM_BUDGET_PRO_KEY; get one at https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=pypi)")
        self.url = (url or os.environ.get("LLM_BUDGET_PRO_URL") or DEFAULT_URL).rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> tuple:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data=data, method=method, headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", "User-Agent": f"llm-budget-pro-python/{__version__}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, None

    def _ok(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        status, v = self._call(method, path, body)
        if 200 <= status < 300:
            return v
        raise ProError(status, (v or {}).get("error", "request failed") if isinstance(v, dict) else "request failed")

    def lease(self, scope: str, usd: float, min_usd: Optional[float] = None, ttl_seconds: Optional[int] = None) -> "Lease":
        """Reserves up to ``usd`` for ``scope`` against every cap that governs it."""
        body: Dict[str, Any] = {"scope": scope, "usd": usd}
        if min_usd is not None:
            body["min_usd"] = min_usd
        if ttl_seconds is not None:
            body["ttl_seconds"] = ttl_seconds
        status, v = self._call("POST", "/api/budget/lease", body)
        if status == 402 and isinstance(v, dict) and "binding_scope" in v:
            raise BudgetExhausted(scope, v.get("binding_scope"), usd)
        if not 200 <= status < 300:
            raise ProError(status, (v or {}).get("error", "request failed") if isinstance(v, dict) else "request failed")
        return Lease(self, v["lease"], scope, float(v["granted_usd"]))

    def check(self, scope: str) -> dict:
        """Remaining dollars in every cap that governs ``scope`` (reserves nothing)."""
        return self._ok("GET", "/api/budget/check?scope=" + urllib.request.quote(scope, safe="*/"))

    def record(self, scope: str, usd: float, model: Optional[str] = None, tags: Optional[Dict[str, str]] = None) -> dict:
        """Books spend that had no lease."""
        body: Dict[str, Any] = {"scope": scope, "usd": usd}
        if model:
            body["model"] = model
        if tags:
            body["tags"] = tags
        return self._ok("POST", "/api/budget/record", body)

    def set_caps(self, caps: Dict[str, Any], webhooks: Optional[list] = None) -> dict:
        """``{"*": {"usd": 2000, "period": "month"}, "users/*": {"usd": 5, "period": "day"}}``; None removes a cap."""
        body: Dict[str, Any] = {"caps": caps}
        if webhooks is not None:
            body["webhooks"] = webhooks
        return self._ok("PUT", "/api/budget/config", body)

    def usage(self, month: Optional[str] = None) -> dict:
        return self._ok("GET", "/api/budget/usage" + (f"?month={month}" if month else ""))


class Lease:
    def __init__(self, ledger: Ledger, lease_id: str, scope: str, granted_usd: float):
        self.ledger = ledger
        self.id = lease_id
        self.scope = scope
        self.granted_usd = granted_usd
        self._spent = 0.0
        self._model: Optional[str] = None
        self._tags: Optional[Dict[str, str]] = None
        self.settled: Optional[dict] = None

    def spent(self, usd: float, model: Optional[str] = None, tags: Optional[Dict[str, str]] = None) -> None:
        """Adds to what this lease has cost so far (booked when the lease is settled)."""
        self._spent += max(0.0, float(usd))
        self._model = model or self._model
        self._tags = tags or self._tags

    def settle(self, spent_usd: Optional[float] = None, model: Optional[str] = None, tags: Optional[Dict[str, str]] = None) -> dict:
        if self.settled is not None:
            return self.settled
        body: Dict[str, Any] = {"lease": self.id, "spent_usd": self._spent if spent_usd is None else spent_usd}
        if model or self._model:
            body["model"] = model or self._model
        if tags or self._tags:
            body["tags"] = tags or self._tags
        self.settled = self.ledger._ok("POST", "/api/budget/settle", body)
        return self.settled

    def __enter__(self) -> "Lease":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.settle()
