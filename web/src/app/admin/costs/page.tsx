"use client";

import { useEffect, useState } from "react";

import { BarChart, ErrorBox, Table, errMsg, num, usd } from "@/components/admin";
import { api, type AdminCostGroup, type AdminCostRow } from "@/lib/api";

const GROUPS: AdminCostGroup[] = ["day", "provider", "model", "kind", "tenant"];

export default function AdminCosts() {
  const [group, setGroup] = useState<AdminCostGroup>("day");
  const [rows, setRows] = useState<AdminCostRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setRows(null);
    api.adminCosts(group).then(setRows).catch((e) => setError(errMsg(e)));
  }, [group]);

  return (
    <div className="space-y-4">
      <p className="text-xs text-[#6B7280]">Costs are estimates from the price table in the backend; verify against provider invoices.</p>
      <div className="flex gap-1">
        {GROUPS.map((g) => (
          <button
            key={g}
            type="button"
            onClick={() => setGroup(g)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-medium capitalize ${group === g ? "bg-[#1B4332] text-white" : "bg-[#ECE6DC] text-[#5C554D]"}`}
          >
            By {g}
          </button>
        ))}
      </div>
      {error ? <ErrorBox message={error} /> : null}
      {group === "day" && rows?.length ? (
        <div className="rounded-lg border border-[#E5E7EB] bg-white p-4"><BarChart data={rows.map((r) => ({ label: r.key, value: r.cost_usd }))} /></div>
      ) : null}
      <Table head={[group, "Cost", "Calls", "Failures", "Prompt tok", "Completion tok"]}>
        {!rows ? (
          <tr><td colSpan={6} className="px-4 py-8 text-center text-xs text-[#6B7280]">Loading…</td></tr>
        ) : rows.length === 0 ? (
          <tr><td colSpan={6} className="px-4 py-8 text-center text-sm text-[#6B7280]">No usage in this period.</td></tr>
        ) : (
          rows.map((r) => (
            <tr key={r.key}>
              <td className="px-4 py-2.5 font-mono text-xs">{r.key}</td>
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
