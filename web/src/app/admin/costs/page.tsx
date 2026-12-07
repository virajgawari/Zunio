"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BarChart, ErrorBox, Stat, Table, errMsg, inr, num, usd } from "@/components/admin";
import { api, type AdminCostGroup, type AdminCostRow, type AdminTenantSummary } from "@/lib/api";

const GROUPS: AdminCostGroup[] = ["day", "provider", "model", "kind", "tenant"];
const GROUP_LABELS: Record<AdminCostGroup, string> = {
  day: "Day",
  provider: "Provider",
  model: "Model",
  kind: "Call type",
  tenant: "Business",
};

export default function AdminCosts() {
  const [group, setGroup] = useState<AdminCostGroup>("day");
  const [tenantId, setTenantId] = useState<string>("");
  const [tenants, setTenants] = useState<AdminTenantSummary[]>([]);
  const [rows, setRows] = useState<AdminCostRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reqIdRef = useRef(0);

  useEffect(() => {
    const initialTid = new URLSearchParams(window.location.search).get("tenant_id") ?? "";
    if (initialTid) setTenantId(initialTid);
    void api.adminTenants().then(setTenants).catch(() => {});
  }, []);

  const load = useCallback(async (targetGroup: AdminCostGroup, targetTenantId: string) => {
    const reqId = ++reqIdRef.current;
    setError(null);
    setRows(null);
    try {
      const data = await api.adminCosts(targetGroup, targetTenantId || undefined);
      if (reqId === reqIdRef.current) setRows(data);
    } catch (e) {
      if (reqId === reqIdRef.current) setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load(group, tenantId);
  }, [group, tenantId, load]);

  const selectedTenant = useMemo(
    () => tenants.find((t) => t.id === tenantId) ?? null,
    [tenants, tenantId]
  );

  const totals = useMemo(() => {
    const list = rows ?? [];
    return list.reduce(
      (acc, r) => ({
        costUsd: acc.costUsd + r.cost_usd,
        costInr: acc.costInr + r.cost_inr,
        calls: acc.calls + r.calls,
        failures: acc.failures + r.failures,
        promptTokens: acc.promptTokens + r.prompt_tokens,
        completionTokens: acc.completionTokens + r.completion_tokens,
      }),
      { costUsd: 0, costInr: 0, calls: 0, failures: 0, promptTokens: 0, completionTokens: 0 }
    );
  }, [rows]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[#1F1C18]">
            AI usage &amp; costs (last 30 days)
            {selectedTenant ? ` · ${selectedTenant.business_name}` : " · All businesses"}
          </h2>
          <p className="mt-0.5 text-xs text-[#6B645C]">
            Combined USD &amp; INR estimates (1 USD = ₹84) from backend price tables; verify against provider invoices.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by business"
            value={tenantId}
            onChange={(e) => setTenantId(e.target.value)}
            className="min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
          >
            <option value="">All businesses (Combined)</option>
            {tenants.map((t) => (
              <option key={t.id} value={t.id}>
                {t.business_name} ({t.owner_email})
              </option>
            ))}
          </select>
          {selectedTenant ? (
            <Link
              href={`/admin/tenants/${selectedTenant.id}`}
              className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-3.5 text-xs font-medium text-[#1B4332] hover:bg-[#FBF9F6]"
            >
              Open business details →
            </Link>
          ) : null}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat
          label="Total AI cost"
          value={usd(totals.costUsd, 4)}
          sub={inr(totals.costInr, 2)}
        />
        <Stat
          label="Total tokens"
          value={num(totals.promptTokens + totals.completionTokens)}
          sub={`${num(totals.promptTokens)} in · ${num(totals.completionTokens)} out`}
        />
        <Stat label="API calls" value={num(totals.calls)} />
        <Stat
          label="Failures"
          value={num(totals.failures)}
          tone={totals.failures > 0 ? "bad" : undefined}
        />
      </dl>

      <div className="flex flex-wrap gap-1.5">
        {GROUPS.map((g) => (
          <button
            key={g}
            type="button"
            aria-pressed={group === g}
            onClick={() => setGroup(g)}
            className={`inline-flex min-h-10 items-center rounded-full px-3.5 py-1.5 text-xs font-medium capitalize ${
              group === g ? "bg-[#1B4332] text-white" : "bg-[#ECE6DC] text-[#5C554D] hover:bg-[#E2D9CE]"
            }`}
          >
            By {GROUP_LABELS[g]}
          </button>
        ))}
      </div>

      {error ? <ErrorBox message={error} onRetry={() => void load(group, tenantId)} /> : null}

      {group === "day" && rows?.length ? (
        <div className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
          <BarChart data={rows.map((r) => ({ label: r.key, value: r.cost_usd }))} />
        </div>
      ) : null}

      <Table head={[GROUP_LABELS[group], "Cost (USD)", "Cost (INR)", "Calls", "Failures", "Prompt tok", "Completion tok"]}>
        {!rows ? (
          <tr>
            <td colSpan={7} className="px-4 py-8 text-center text-xs text-[#6B645C]">
              <span role="status">Loading…</span>
            </td>
          </tr>
        ) : rows.length === 0 ? (
          <tr>
            <td colSpan={7} className="px-4 py-8 text-center text-sm text-[#6B645C]">
              No usage recorded in the last 30 days.
            </td>
          </tr>
        ) : (
          rows.map((r) => (
            <tr key={r.key}>
              <td className="px-4 py-2.5 text-xs text-[#1F1C18]">
                {group === "tenant" ? (
                  r.key === "unattributed" ? (
                    <span className="font-mono text-[#6B645C]">Unattributed</span>
                  ) : (
                    <div className="flex flex-wrap items-center gap-2">
                      <Link href={`/admin/tenants/${r.key}`} className="inline-flex min-h-8 items-center font-medium text-[#1B4332] underline">
                        {r.label || r.key}
                      </Link>
                      <button
                        type="button"
                        onClick={() => {
                          setTenantId(r.key);
                          setGroup("day");
                        }}
                        className="rounded-full border border-[#E2D9CE] bg-[#FBF9F6] px-2.5 py-0.5 text-[11px] font-medium text-[#5C554D] hover:bg-[#ECE6DC]"
                      >
                        Drill down
                      </button>
                    </div>
                  )
                ) : (
                  <span className="font-mono">{r.key}</span>
                )}
              </td>
              <td className="px-4 py-2.5 font-mono text-xs">{usd(r.cost_usd, 4)}</td>
              <td className="px-4 py-2.5 font-mono text-xs text-[#5C554D]">{inr(r.cost_inr, 2)}</td>
              <td className="px-4 py-2.5 font-mono text-xs">{num(r.calls)}</td>
              <td className={`px-4 py-2.5 font-mono text-xs ${r.failures ? "text-[#B91C1C]" : ""}`}>{num(r.failures)}</td>
              <td className="px-4 py-2.5 font-mono text-xs">{num(r.prompt_tokens)}</td>
              <td className="px-4 py-2.5 font-mono text-xs">{num(r.completion_tokens)}</td>
            </tr>
          ))
        )}
      </Table>
    </div>
  );
}
