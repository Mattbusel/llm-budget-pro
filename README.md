# llm-budget Pro clients

A shared spend cap for your processes and agents, with leases enforced before your provider call. The Rust `llm-budget` library remains free and works locally.

[Start with a free account](https://budget.tensorust.com/api/checkout?product=budget&plan=free&channel=sdk) · [Upgrade to Pro](https://budget.tensorust.com/api/checkout?product=budget&plan=pro&channel=sdk) · [API reference](https://budget.tensorust.com/#api).

Set `LLM_BUDGET_PRO_KEY` to the key shown on your welcome page. Use it server-side only.

```sh
npm install github:Mattbusel/llm-budget-pro
```

```js
import { Ledger } from 'llm-budget-pro';
const ledger = new Ledger();
await ledger.setCaps({ '*': { usd: 20, period: 'month' } });
const lease = await ledger.lease('users/alice', 0.5);
// Make your model call only after the lease succeeds; settle its actual cost.
await lease.settle(0.12);
```

Python: `pip install git+https://github.com/Mattbusel/llm-budget-pro#subdirectory=python` and `from llm_budget_pro import Ledger`.

## Which workers changed the bill?

Start with `ledger.usage()` for the current totals. To explain an increase, [compare two months](https://budget.tensorust.com/#variance) using your Pro or Team key. [Get Pro for $29/month](https://budget.tensorust.com/api/checkout?product=budget&plan=pro&channel=sdk&context=variance) if you need this breakdown.

```js
const report = await ledger.variance(); // or a closed UTC month in YYYY-MM form
if (report.ledger_present.month && report.ledger_present.previous_month) {
  console.log(report.month, report.delta_usd, report.month_in_progress);
  console.table(report.scopes.slice(0, 5));
}
```

In Python use `report = ledger.variance()`. The scope, model and tag lists rank the largest absolute changes first. A positive delta means higher spending. The current month is incomplete and the previous month is a full month. Check ledger availability before treating missing spend as a saving. These breakdowns describe the same spend, so do not add them together.

## Require a configured cap for each worker

Use Python `ledger.reserve(scope, usd)` or JavaScript `await ledger.reserve(scope, usd)` when the worker must obtain the entire estimated amount against a configured cap. These calls refuse uncapped scopes and partial grants. Settle explicitly with the actual provider spend after the call. A strict Python reservation that exits without a known spend is left outstanding and is booked in full at expiry.
