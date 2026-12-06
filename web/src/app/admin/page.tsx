"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { BarChart, ErrorBox, Stat, errMsg, num, usd } from "@/components/admin";
import { api, type AdminCostRow, type AdminHealth, type AdminTenantSummary } from "@/lib/api";

export default function AdminOverview() {
  const [tenants, setTenants] = useState<AdminTenantSummary[] | null>(null);
  const [days, setDays] = useState<AdminCostRow[]>([]);
  const [health, setHealth] = useState<AdminHealth | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.adminTenants(), api.adminCosts("day"), api.adminHealth()])
      .then(([t, c, h]) => {
        setTenants(t);
        setDays(c);
        setHealth(h);
      })
      .catch((e) => setError(errMsg(e)));
  }, []);

  if (error) return <ErrorBox message={error} />;
  if (!tenants || !health) return <p className="text-sm text-[#6B7280]">Loading…</p>;

  const mrr = tenants.reduce((a, t) => a + t.mrr_usd, 0);
  const cost = tenants.reduce((a, t) => a + t.month_cost_usd, 0);
  const alerts =
    health.near_token_cap.length + health.past_due.length + health.trials_ending_soon.length + health.llm_failures_24h;
  const top = [...tenants].sort((a, b) => b.month_cost_usd - a.month_cost_usd).slice(0, 5);

  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="Businesses" value={tenants.length} sub={`${tenants.filter((t) => t.is_suspended).length} suspended`} />
        <Stat label="MRR (est.)" value={usd(mrr)} tone="good" />
        <Stat label="AI cost this month" value={usd(cost)} sub="estimated from provider prices" />
        <Stat label="Margin" value={usd(mrr - cost)} tone={mrr - cost < 0 ? "bad" : "good"} />
      </dl>

      <section className="rounded-lg border border-[#E5E7EB] bg-white p-4 shadow-2xs">
        <h2 className="text-sm font-semibold text-[#111827]">Daily AI cost (last 30 days)</h2>
        {days.length ? <BarChart data={days.map((d) => ({ label: d.key, value: d.cost_usd }))} /> : (
          <p className="py-8 text-center text-xs text-[#6B7280]">No usage recorded yet.</p>
        )}
      </section>

      <div className="grid gap-6 md:grid-cols-2">
        <section className="rounded-lg border border-[#E5E7EB] bg-white p-4 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#111827]">Needs attention ({alerts})</h2>
          <ul className="mt-2 space-y-1 text-sm text-[#4B5563]">
            <li>{health.llm_failures_24h} LLM failures in 24h (of {num(health.llm_calls_24h)} calls)</li>
            <li>{health.near_token_cap.length} near token cap</li>
            <li>{health.past_due.length} past due</li>
            <li>{health.trials_ending_soon.length} trials ending in 3 days</li>
            <li>{health.escalated_leads} escalated leads</li>
          </ul>
          <Link href="/admin/health" className="mt-3 inline-block text-xs font-medium text-[#1B4332] underline">Open health</Link>
        </section>
        <section className="rounded-lg border border-[#E5E7EB] bg-white p-4 shadow-2xs">
          <h2 className="text-sm font-semibold text-[#111827]">Costliest businesses</h2>
          <ul className="mt-2 divide-y divide-[#F3F4F6] text-sm">
            {top.map((t) => (
              <li key={t.id} className="flex justify-between py-1.5">
                <Link href={`/admin/tenants/${t.id}`} className="hover:underline">{t.business_name}</Link>
                <span className="font-mono text-xs">{usd(t.month_cost_usd, 4)}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  );
}
