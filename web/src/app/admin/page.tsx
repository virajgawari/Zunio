"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { BarChart, ErrorBox, Stat, errMsg, inr, num, usd } from "@/components/admin";
import { api, type AdminCostRow, type AdminHealth, type AdminTenantSummary } from "@/lib/api";

export default function AdminOverview() {
  const [tenants, setTenants] = useState<AdminTenantSummary[] | null>(null);
  const [days, setDays] = useState<AdminCostRow[]>([]);
  const [health, setHealth] = useState<AdminHealth | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [t, c, h] = await Promise.all([api.adminTenants(), api.adminCosts("day"), api.adminHealth()]);
      setTenants(t);
      setDays(c);
      setHealth(h);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorBox message={error} onRetry={() => void load()} />;
  if (!tenants || !health) return <p role="status" className="text-sm text-[#6B645C]">Loading…</p>;

  const mrr = tenants.reduce((a, t) => a + t.mrr_usd, 0);
  const mrrInr = tenants.reduce((a, t) => a + t.mrr_inr, 0);
  const cost = tenants.reduce((a, t) => a + t.month_cost_usd, 0);
  const costInr = tenants.reduce((a, t) => a + t.month_cost_inr, 0);
  const marginInr = mrrInr - costInr;
  const alerts =
    health.near_token_cap.length +
    health.past_due.length +
    health.trials_ending_soon.length +
    health.llm_failures_24h +
    health.escalated_leads;
  const top = [...tenants].sort((a, b) => b.month_cost_usd - a.month_cost_usd).slice(0, 5);

  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="Businesses" value={tenants.length} sub={`${tenants.filter((t) => t.is_suspended).length} suspended`} />
        <Stat label="MRR (est.)" value={usd(mrr)} sub={`${inr(mrrInr)} · active monthly plans`} tone="good" />
        <Stat label="AI cost this month" value={usd(cost, 4)} sub={`${inr(costInr, 2)} · combined provider cost`} />
        <Stat label="Margin" value={usd(mrr - cost)} sub={`${inr(marginInr)} · MRR minus AI cost (MTD)`} tone={mrr - cost < 0 ? "bad" : "good"} />
      </dl>

      <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
        <h2 className="text-sm font-semibold text-[#1F1C18]">Daily AI cost (last 30 days)</h2>
        {days.length ? <BarChart data={days.map((d) => ({ label: d.key, value: d.cost_usd }))} /> : (
          <p className="py-8 text-center text-xs text-[#6B645C]">No usage recorded yet.</p>
        )}
      </section>

      <div className="grid gap-6 md:grid-cols-2">
        <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#1F1C18]">Needs attention ({alerts})</h2>
          <ul className="mt-2 space-y-1 text-sm text-[#5C554D]">
            <li>{health.llm_failures_24h} LLM failures in 24h (of {num(health.llm_calls_24h)} calls)</li>
            <li>{health.near_token_cap.length} near token cap</li>
            <li>{health.past_due.length} past due</li>
            <li>{health.trials_ending_soon.length} trials ending in 3 days</li>
            <li>{health.escalated_leads} escalated leads</li>
          </ul>
          <Link href="/admin/health" className="mt-2 inline-flex min-h-10 items-center text-xs font-medium text-[#1B4332] underline">Open health</Link>
        </section>
        <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#1F1C18]">Costliest businesses</h2>
          {top.length === 0 ? (
            <p className="mt-2 text-xs text-[#6B645C]">No businesses yet.</p>
          ) : (
            <ul className="mt-2 divide-y divide-[#EFEAE2] text-sm">
              {top.map((t) => (
                <li key={t.id} className="flex items-center justify-between gap-3 py-1.5">
                  <Link href={`/admin/tenants/${t.id}`} className="min-w-0 truncate hover:underline">{t.business_name}</Link>
                  <span className="shrink-0 font-mono text-xs">
                    {usd(t.month_cost_usd, 4)} · {inr(t.month_cost_inr, 2)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
