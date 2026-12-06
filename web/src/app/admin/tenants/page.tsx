"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { Badge, ErrorBox, Table, errMsg, num, statusTone, usd, when } from "@/components/admin";
import { api, type AdminTenantSummary } from "@/lib/api";

export default function AdminTenants() {
  const [rows, setRows] = useState<AdminTenantSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");

  useEffect(() => {
    api.adminTenants().then(setRows).catch((e) => setError(errMsg(e)));
  }, []);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (rows ?? []).filter(
      (t) => !needle || t.business_name.toLowerCase().includes(needle) || t.owner_email.toLowerCase().includes(needle)
    );
  }, [rows, q]);

  if (error) return <ErrorBox message={error} />;
  return (
    <div className="space-y-4">
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search business or email"
        aria-label="Search businesses"
        className="w-full max-w-sm rounded-md border border-[#E5E7EB] bg-white px-3 py-2 text-sm"
      />
      <Table head={["Business", "Plan", "Tokens", "Cost", "MRR", "Margin", "Last active"]}>
        {!rows ? (
          <tr><td colSpan={7} className="px-4 py-8 text-center text-xs text-[#6B7280]">Loading…</td></tr>
        ) : shown.length === 0 ? (
          <tr><td colSpan={7} className="px-4 py-8 text-center text-sm text-[#6B7280]">No businesses match.</td></tr>
        ) : (
          shown.map((t) => (
            <tr key={t.id} className="hover:bg-[#F9FAFB]">
              <td className="px-4 py-3">
                <Link href={`/admin/tenants/${t.id}`} className="font-medium text-[#111827] hover:underline">{t.business_name}</Link>
                <p className="text-xs text-[#6B7280]">{t.owner_email}</p>
              </td>
              <td className="px-4 py-3">
                <Badge tone={t.is_suspended ? "red" : statusTone(t.plan_status)}>{t.is_suspended ? "suspended" : t.plan_status}</Badge>
                <p className="mt-1 text-xs capitalize text-[#6B7280]">{t.plan_tier}</p>
              </td>
              <td className="px-4 py-3 font-mono text-xs">{num(t.month_tokens)} / {num(t.monthly_token_cap)}</td>
              <td className="px-4 py-3 font-mono text-xs">{usd(t.month_cost_usd, 4)}</td>
              <td className="px-4 py-3 font-mono text-xs">{usd(t.mrr_usd)}</td>
              <td className={`px-4 py-3 font-mono text-xs ${t.margin_usd < 0 ? "text-[#B91C1C]" : ""}`}>{usd(t.margin_usd)}</td>
              <td className="px-4 py-3 text-xs text-[#6B7280]">{when(t.last_activity_at)}</td>
            </tr>
          ))
        )}
      </Table>
    </div>
  );
}
