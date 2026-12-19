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
import math
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

__all__ = ["Ledger", "Lease", "BudgetExhausted", "ProError"]
__version__ = "0.2.0"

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
            raise ValueError("Set LLM_BUDGET_PRO_KEY. Independent workers cannot see each other's local reservations; the shared ledger reserves against one configured cap before a provider call. Start free (3 cap rules): https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=pypi&context=scope-capacity ; Pro ($29/month, 25 cap rules): https://budget.tensorust.com/api/checkout?product=budget&plan=pro&channel=pypi&context=scope-capacity")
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

    def lease(self, scope: str, usd: float, min_usd: Optional[float] = None, ttl_seconds: Optional[int] = None, require_cap: bool = False) -> "Lease":
        """Reserves up to ``usd`` for ``scope`` against every cap that governs it."""
        body: Dict[str, Any] = {"scope": scope, "usd": usd}
        if min_usd is not None:
            body["min_usd"] = min_usd
        if ttl_seconds is not None:
            body["ttl_seconds"] = ttl_seconds
        if require_cap:
            body["require_cap"] = True
        status, v = self._call("POST", "/api/budget/lease", body)
        if status == 402 and isinstance(v, dict) and "binding_scope" in v:
            raise BudgetExhausted(scope, v.get("binding_scope"), usd)
        if not 200 <= status < 300:
            raise ProError(status, (v or {}).get("error", "request failed") if isinstance(v, dict) else "request failed")
        return Lease(self, v["lease"], scope, float(v["granted_usd"]), strict=require_cap)

    def reserve(self, scope: str, usd: float, ttl_seconds: Optional[int] = None) -> "Lease":
        """Reserve the whole amount against a configured cap, refusing partial or uncapped requests."""
        if not math.isfinite(usd) or not 0 < usd <= 100000:
            raise ValueError("reserve a positive amount up to $100,000")
        amount = math.ceil(usd * 1e6) / 1e6
        lease = self.lease(scope, amount, min_usd=amount, ttl_seconds=ttl_seconds, require_cap=True)
        if not math.isfinite(lease.granted_usd) or lease.granted_usd < amount:
            raise ProError(0, "ledger returned less than the required reservation; do not spend")
        return lease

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

    def variance(self, month: Optional[str] = None) -> dict:
        """Compare a UTC month (YYYY-MM) with the preceding month on Pro or Team."""
        path = "/api/budget/usage?view=variance"
        if month is not None:
            path += "&month=" + urllib.request.quote(month, safe="")
        return self._ok("GET", path)


class Lease:
    def __init__(self, ledger: Ledger, lease_id: str, scope: str, granted_usd: float, strict: bool = False):
        self.ledger = ledger
        self.id = lease_id
        self.scope = scope
        self.granted_usd = granted_usd
        self._strict = strict
        self._reported = False
        self._spent = 0.0
        self._model: Optional[str] = None
        self._tags: Optional[Dict[str, str]] = None
        self.settled: Optional[dict] = None

    def spent(self, usd: float, model: Optional[str] = None, tags: Optional[Dict[str, str]] = None) -> None:
        """Adds to what this lease has cost so far (booked when the lease is settled)."""
        if self._strict and (not math.isfinite(usd) or usd < 0):
            raise ValueError("actual spend must be finite and non-negative")
        self._spent += max(0.0, float(usd))
        self._reported = True
        self._model = model or self._model
        self._tags = tags or self._tags

    def settle(self, spent_usd: Optional[float] = None, model: Optional[str] = None, tags: Optional[Dict[str, str]] = None) -> dict:
        if self.settled is not None:
            return self.settled
        actual = self._spent if spent_usd is None else spent_usd
        if self._strict and ((spent_usd is None and not self._reported) or not math.isfinite(actual) or actual < 0):
            raise ValueError("report explicit actual spend before settling a strict reservation")
        body: Dict[str, Any] = {"lease": self.id, "spent_usd": actual}
        if model or self._model:
            body["model"] = model or self._model
        if tags or self._tags:
            body["tags"] = tags or self._tags
        self.settled = self.ledger._ok("POST", "/api/budget/settle", body)
        return self.settled

    def __enter__(self) -> "Lease":
        return self

    def __exit__(self, *exc: Any) -> None:
        if self._strict and (exc[0] is not None or not self._reported):
            return
        self.settle()
