"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ErrorBox, Stat, errMsg, num, when } from "@/components/admin";
import { api, type AdminHealth, type AdminHealthRef } from "@/lib/api";

function Group({ title, items, detail }: { title: string; items: AdminHealthRef[]; detail?: (i: AdminHealthRef) => string }) {
  return (
    <section className="rounded-lg border border-[#E5E7EB] bg-white p-4 shadow-2xs">
      <h2 className="text-sm font-semibold text-[#111827]">{title} ({items.length})</h2>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-[#6B7280]">None.</p>
      ) : (
        <ul className="mt-2 divide-y divide-[#F3F4F6] text-sm">
          {items.map((i) => (
            <li key={i.id} className="flex justify-between py-1.5">
              <Link href={`/admin/tenants/${i.id}`} className="hover:underline">{i.business_name}</Link>
              <span className="text-xs text-[#6B7280]">{detail?.(i)}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function AdminHealthPage() {
  const [h, setH] = useState<AdminHealth | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.adminHealth().then(setH).catch((e) => setError(errMsg(e)));
  }, []);
  if (error) return <ErrorBox message={error} />;
  if (!h) return <p className="text-sm text-[#6B7280]">Loading…</p>;
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="LLM calls (24h)" value={num(h.llm_calls_24h)} />
        <Stat label="LLM failures (24h)" value={num(h.llm_failures_24h)} tone={h.llm_failures_24h ? "bad" : undefined} />
        <Stat label="Escalated leads" value={h.escalated_leads} />
        <Stat
          label="Failures by provider"
          value={Object.keys(h.failures_by_provider).length}
          sub={Object.entries(h.failures_by_provider).map(([p, n]) => `${p}: ${n}`).join(", ") || "none"}
        />
      </dl>
      <div className="grid gap-6 md:grid-cols-2">
        <Group title="Near token cap" items={h.near_token_cap} detail={(i) => `${num(i.used ?? 0)} / ${num(i.cap ?? 0)}`} />
        <Group title="Past due" items={h.past_due} />
        <Group title="Trials ending ≤3 days" items={h.trials_ending_soon} detail={(i) => when(i.trial_ends_at ?? null)} />
        <Group title="WhatsApp not connected" items={h.whatsapp_not_connected} />
      </div>
    </div>
  );
}
