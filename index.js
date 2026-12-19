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
    if (!this.key.startsWith("lbp_")) throw new Error("an llm-budget Pro key starts with lbp_live_ (set LLM_BUDGET_PRO_KEY; get one at https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=npm)");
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
    const body = { scope, usd, ...(opts.minUsd !== undefined ? { min_usd: opts.minUsd } : {}), ...(opts.ttlSeconds !== undefined ? { ttl_seconds: opts.ttlSeconds } : {}) };
    const { status, v } = await this.#call("POST", "/api/budget/lease", body);
    if (status === 402 && v && "binding_scope" in v) throw new BudgetExhausted(scope, v.binding_scope, usd);
    if (status < 200 || status >= 300) throw new ProError(status, v?.error ?? "request failed");
    return new Lease(this, v.lease, scope, v.granted_usd);
  }
  check(scope) { return this.#ok("GET", `/api/budget/check?scope=${encodeURIComponent(scope)}`); }
  record(scope, usd, opts = {}) { return this.#ok("POST", "/api/budget/record", { scope, usd, ...(opts.model ? { model: opts.model } : {}), ...(opts.tags ? { tags: opts.tags } : {}) }); }
  setCaps(caps, webhooks) { return this.#ok("PUT", "/api/budget/config", { caps, ...(webhooks ? { webhooks } : {}) }); }
  usage(month) { return this.#ok("GET", `/api/budget/usage${month ? `?month=${month}` : ""}`); }
  /** @internal */ _settle(body) { return this.#ok("POST", "/api/budget/settle", body); }
}

export class Lease {
  constructor(ledger, id, scope, grantedUsd) {
    this.ledger = ledger;
    this.id = id;
    this.scope = scope;
    this.grantedUsd = grantedUsd;
  }
  settle(spentUsd, opts = {}) {
    return this.ledger._settle({ lease: this.id, spent_usd: Math.max(0, Number(spentUsd) || 0), ...(opts.model ? { model: opts.model } : {}), ...(opts.tags ? { tags: opts.tags } : {}) });
  }
}
