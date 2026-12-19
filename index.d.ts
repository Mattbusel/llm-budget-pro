export class ProError extends Error { status: number; detail: string; }
export class BudgetExhausted extends ProError { scope: string; bindingScope: string | null; requestedUsd: number; }
export interface Settled { ok: true; lease: string; scope: string; granted_usd: number; spent_usd: number; returned_usd: number; overrun_usd: number; }
export type Tags = Record<string, string>;
export type Period = "hour" | "day" | "week" | "month";
export interface SpendDelta { spent_usd: number; previous_usd: number; delta_usd: number; }
export interface VarianceReport extends SpendDelta {
  month: string; previous_month: string; month_in_progress: boolean;
  ledger_present: { month: boolean; previous_month: boolean };
  scopes: Array<SpendDelta & { scope: string; calls: number; previous_calls: number }>;
  models: Array<SpendDelta & { model: string }>;
  tags: Array<SpendDelta & { tag: string }>;
  note: string;
}
export class Ledger {
  constructor(opts?: { key?: string; url?: string });
  lease(scope: string, usd: number, opts?: { minUsd?: number; ttlSeconds?: number; requireCap?: boolean }): Promise<Lease>;
  reserve(scope: string, usd: number, opts?: { ttlSeconds?: number }): Promise<Lease>;
  check(scope: string): Promise<{ scope: string; remaining_usd: number | null; uncapped: boolean; caps: Array<{ cap: string; scope: string; period: Period; cap_usd: number; spent_usd: number; leased_usd: number; remaining_usd: number }> }>;
  record(scope: string, usd: number, opts?: { model?: string; tags?: Tags }): Promise<{ ok: true; scope: string; booked_usd: number }>;
  setCaps(caps: Record<string, { usd: number; period?: Period; alert_at?: number[] } | null>, webhooks?: string[]): Promise<unknown>;
  usage(month?: string): Promise<unknown>;
  variance(month?: string): Promise<VarianceReport>;
}
export class Lease {
  readonly id: string; readonly scope: string; readonly grantedUsd: number;
  settle(spentUsd: number, opts?: { model?: string; tags?: Tags }): Promise<Settled>;
}
