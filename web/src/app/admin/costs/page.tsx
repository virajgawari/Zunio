"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { BarChart, ErrorBox, Table, errMsg, num, usd } from "@/components/admin";
import { api, type AdminCostGroup, type AdminCostRow } from "@/lib/api";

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
  const [rows, setRows] = useState<AdminCostRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reqIdRef = useRef(0);

  const load = useCallback(async (targetGroup: AdminCostGroup) => {
    const reqId = ++reqIdRef.current;
    setError(null);
    setRows(null);
    try {
      const data = await api.adminCosts(targetGroup);
      if (reqId === reqIdRef.current) setRows(data);
    } catch (e) {
      if (reqId === reqIdRef.current) setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load(group);
  }, [group, load]);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-base font-semibold text-[#1F1C18]">AI costs (last 30 days)</h2>
        <p className="mt-0.5 text-xs text-[#6B645C]">Costs are estimates from the price table in the backend; verify against provider invoices.</p>
      </div>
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
            By {g}
          </button>
        ))}
      </div>
      {error ? <ErrorBox message={error} onRetry={() => void load(group)} /> : null}
      {group === "day" && rows?.length ? (
        <div className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
          <BarChart data={rows.map((r) => ({ label: r.key, value: r.cost_usd }))} />
        </div>
      ) : null}
      <Table head={[GROUP_LABELS[group], "Cost", "Calls", "Failures", "Prompt tok", "Completion tok"]}>
        {!rows ? (
          <tr>
            <td colSpan={6} className="px-4 py-8 text-center text-xs text-[#6B645C]">
              <span role="status">Loading…</span>
            </td>
          </tr>
        ) : rows.length === 0 ? (
          <tr>
            <td colSpan={6} className="px-4 py-8 text-center text-sm text-[#6B645C]">
              No usage recorded in the last 30 days.
            </td>
          </tr>
        ) : (
          rows.map((r) => (
            <tr key={r.key}>
              <td className="px-4 py-2.5 font-mono text-xs text-[#1F1C18]">
                {group === "tenant" ? (
                  <Link href={`/admin/tenants/${r.key}`} className="inline-flex min-h-9 items-center text-[#1B4332] underline">
                    {r.key}
                  </Link>
                ) : (
                  r.key
                )}
              </td>
              <td className="px-4 py-2.5 font-mono text-xs">{usd(r.cost_usd, 4)}</td>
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
