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
