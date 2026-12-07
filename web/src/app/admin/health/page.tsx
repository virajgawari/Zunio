"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { ErrorBox, Stat, errMsg, num, when } from "@/components/admin";
import { api, type AdminHealth, type AdminHealthRef } from "@/lib/api";

function Group({ title, items, detail }: { title: string; items: AdminHealthRef[]; detail?: (i: AdminHealthRef) => string }) {
  return (
    <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
      <h2 className="text-sm font-semibold text-[#1F1C18]">{title} ({items.length})</h2>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-[#6B645C]">None.</p>
      ) : (
        <ul className="mt-2 divide-y divide-[#EFEAE2] text-sm">
          {items.map((i) => (
            <li key={i.id} className="flex items-center justify-between gap-3">
              <Link href={`/admin/tenants/${i.id}`} className="inline-flex min-h-10 min-w-0 items-center truncate text-[#1F1C18] hover:underline">{i.business_name}</Link>
              <span className="shrink-0 text-xs text-[#6B645C]">{detail?.(i)}</span>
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

  const load = useCallback(async () => {
    setError(null);
    try {
      setH(await api.adminHealth());
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <ErrorBox message={error} onRetry={() => void load()} />;
  if (!h) return <p role="status" className="text-sm text-[#6B645C]">Loading…</p>;
  return (
    <div className="space-y-6">
      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="LLM calls (24h)" value={num(h.llm_calls_24h)} />
        <Stat label="LLM failures (24h)" value={num(h.llm_failures_24h)} tone={h.llm_failures_24h ? "bad" : undefined} />
        <Stat label="Escalated leads" value={num(h.escalated_leads)} />
        <Stat
          label="Failures by provider"
          value={num(Object.values(h.failures_by_provider).reduce((a, b) => a + b, 0))}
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
