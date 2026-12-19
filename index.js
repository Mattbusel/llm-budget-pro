// Client for llm-budget Pro (https://budget.tensorust.com). No dependencies; needs global fetch (Node 18+, Deno, Bun, browsers).
//
//   import { Ledger, BudgetExhausted } from "llm-budget-pro";
//   const ledger = new Ledger();                         // LLM_BUDGET_PRO_KEY
//   const lease = await ledger.lease("users/alice", 0.5); // throws BudgetExhausted when a cap is used up
//   // ... your call, straight to the provider ...
//   await lease.settle(0.12, { model: "gpt-4.1", tags: { feature: "chat" } });

const DEFAULT_URL = "https://budget.tensorust.com";

export class ProError extends Error {
  constructor(status, message) {
    super(`llm-budget Pro: HTTP ${status}: ${message}`);
    this.status = status;
    this.detail = message;
  }
}

export class BudgetExhausted extends ProError {
  constructor(scope, bindingScope, requestedUsd) {
    super(402, `budget exhausted at scope ${bindingScope} (requested $${requestedUsd} for ${scope})`);
    this.scope = scope;
    this.bindingScope = bindingScope;
    this.requestedUsd = requestedUsd;
  }
}

export class Ledger {
  constructor(opts = {}) {
    const env = typeof process !== "undefined" ? process.env : {};
    this.key = String(opts.key ?? env.LLM_BUDGET_PRO_KEY ?? "").trim();
    if (!this.key.startsWith("lbp_")) throw new Error("Set LLM_BUDGET_PRO_KEY. Independent workers cannot see each other's local reservations; the shared ledger admits all of them against a single cap before calling the provider. Start free (3 cap rules): https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=npm&context=scope-capacity ; Pro ($29/month, 25 cap rules): https://budget.tensorust.com/api/checkout?product=budget&plan=pro&channel=npm&context=scope-capacity");
    this.url = String(opts.url ?? env.LLM_BUDGET_PRO_URL ?? DEFAULT_URL).replace(/\/$/, "");
  }
  async #call(method, path, body) {
    const r = await fetch(this.url + path, { method, headers: { Authorization: `Bearer ${this.key}`, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    let v = null;
    try { v = await r.json(); } catch {}
    return { status: r.status, v };
  }
  async #ok(method, path, body) {
    const { status, v } = await this.#call(method, path, body);
    if (status >= 200 && status < 300) return v;
    throw new ProError(status, v?.error ?? "request failed");
  }
  async lease(scope, usd, opts = {}) {
    const body = { scope, usd, ...(opts.minUsd !== undefined ? { min_usd: opts.minUsd } : {}), ...(opts.ttlSeconds !== undefined ? { ttl_seconds: opts.ttlSeconds } : {}), ...(opts.requireCap ? { require_cap: true } : {}) };
    const { status, v } = await this.#call("POST", "/api/budget/lease", body);
    if (status === 402 && v && "binding_scope" in v) throw new BudgetExhausted(scope, v.binding_scope, usd);
    if (status < 200 || status >= 300) throw new ProError(status, v?.error ?? "request failed");
    return new Lease(this, v.lease, scope, v.granted_usd, opts.requireCap === true);
  }
  /** Reserve the full amount against a configured cap; refuse uncapped or insufficient scopes. */
  async reserve(scope, usd, opts = {}) {
    if (!Number.isFinite(usd) || usd <= 0 || usd > 100000) throw new TypeError("reserve a positive amount up to $100,000");
    const amount = Math.ceil(usd * 1e6) / 1e6;
    const lease = await this.lease(scope, amount, { minUsd: amount, ttlSeconds: opts.ttlSeconds, requireCap: true });
    if (!Number.isFinite(lease.grantedUsd) || lease.grantedUsd < amount) throw new ProError(0, "ledger returned less than the required reservation; do not spend");
    return lease;
  }
  check(scope) { return this.#ok("GET", `/api/budget/check?scope=${encodeURIComponent(scope)}`); }
  record(scope, usd, opts = {}) { return this.#ok("POST", "/api/budget/record", { scope, usd, ...(opts.model ? { model: opts.model } : {}), ...(opts.tags ? { tags: opts.tags } : {}) }); }
  setCaps(caps, webhooks) { return this.#ok("PUT", "/api/budget/config", { caps, ...(webhooks ? { webhooks } : {}) }); }
  usage(month) { return this.#ok("GET", `/api/budget/usage${month ? `?month=${month}` : ""}`); }
  /** Compare a UTC month (YYYY-MM) with the preceding month. Pro and Team only. */
  variance(month) {
    const query = new URLSearchParams({ view: "variance" });
    if (month !== undefined) query.set("month", month);
    return this.#ok("GET", "/api/budget/usage?" + query);
  }
  /** @internal */ _settle(body) { return this.#ok("POST", "/api/budget/settle", body); }
}

export class Lease {
  constructor(ledger, id, scope, grantedUsd, strict = false) {
    this.ledger = ledger;
    this.id = id;
    this.scope = scope;
    this.grantedUsd = grantedUsd;
    this.strict = strict;
  }
  settle(spentUsd, opts = {}) {
    if (this.strict && (!Number.isFinite(spentUsd) || spentUsd < 0)) throw new TypeError("settlement needs explicit, non-negative actual spend");
    return this.ledger._settle({ lease: this.id, spent_usd: Math.max(0, Number(spentUsd) || 0), ...(opts.model ? { model: opts.model } : {}), ...(opts.tags ? { tags: opts.tags } : {}) });
  }
}
