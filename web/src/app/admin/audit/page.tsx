"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { ErrorBox, Table, errMsg, formatAuditAction, num, when } from "@/components/admin";
import { api, type AdminAuditRow } from "@/lib/api";

const PAGE_SIZE = 25;

function formatDetails(details: Record<string, unknown>): string {
  const entries = Object.entries(details);
  if (entries.length === 0) return "—";
  return entries
    .map(([k, v]) => {
      const val = v === null || v === undefined ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v);
      return `${k.replace(/_/g, " ")}: ${val}`;
    })
    .join(" · ");
}

export default function AdminAudit() {
  const [rows, setRows] = useState<AdminAuditRow[] | null>(null);
  const [tenantNames, setTenantNames] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [actionFilter, setActionFilter] = useState("all");
  const [page, setPage] = useState(1);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [auditRows, tenants] = await Promise.all([
        api.adminAudit(),
        api.adminTenants().catch(() => []),
      ]);
      const names: Record<string, string> = {};
      for (const t of tenants) names[t.id] = t.business_name;
      setTenantNames(names);
      setRows(auditRows);
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const actions = useMemo(() => {
    const set = new Set<string>();
    for (const r of rows ?? []) set.add(r.action);
    return Array.from(set).sort();
  }, [rows]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (rows ?? []).filter((r) => {
      if (actionFilter !== "all" && r.action !== actionFilter) return false;
      if (!needle) return true;
      const bName = r.tenant_id ? (tenantNames[r.tenant_id] ?? "") : "";
      return (
        r.admin_email.toLowerCase().includes(needle) ||
        r.action.toLowerCase().includes(needle) ||
        formatAuditAction(r.action).toLowerCase().includes(needle) ||
        bName.toLowerCase().includes(needle) ||
        (r.tenant_id ?? "").toLowerCase().includes(needle) ||
        formatDetails(r.details).toLowerCase().includes(needle)
      );
    });
  }, [rows, q, actionFilter, tenantNames]);

  useEffect(() => {
    setPage(1);
  }, [q, actionFilter]);

  const totalPages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paged = shown.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
  const startIdx = shown.length === 0 ? 0 : (safePage - 1) * PAGE_SIZE + 1;
  const endIdx = Math.min(safePage * PAGE_SIZE, shown.length);

  if (error) return <ErrorBox message={error} onRetry={() => void load()} />;
  return (
    <div className="space-y-4">
      <h2 className="text-base font-semibold text-[#1F1C18]">Audit log</h2>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-2 sm:max-w-sm">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search admin, business, or details"
            aria-label="Search audit log"
            className="min-h-10 w-full rounded-xl border border-[#E6DFD5] bg-white px-3 py-2 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
          />
          {q ? (
            <button
              type="button"
              onClick={() => setQ("")}
              className="inline-flex min-h-10 shrink-0 items-center rounded-full border border-[#E2D9CE] bg-white px-3 text-xs font-medium text-[#5C554D] hover:bg-[#FBF9F6]"
            >
              Clear
            </button>
          ) : null}
        </div>
        <select
          aria-label="Filter by action"
          value={actionFilter}
          onChange={(e) => setActionFilter(e.target.value)}
          className="min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-3 py-2 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
        >
          <option value="all">All actions</option>
          {actions.map((a) => (
            <option key={a} value={a}>{formatAuditAction(a)}</option>
          ))}
        </select>
      </div>

      <Table head={["When", "Admin", "Action", "Business", "Details"]}>
        {!rows ? (
          <tr><td colSpan={5} className="px-4 py-8 text-center text-xs text-[#6B645C]"><span role="status">Loading…</span></td></tr>
        ) : paged.length === 0 ? (
          <tr><td colSpan={5} className="px-4 py-8 text-center text-sm text-[#6B645C]">No matching admin actions.</td></tr>
        ) : (
          paged.map((r) => (
            <tr key={r.id}>
              <td className="whitespace-nowrap px-4 py-2.5 text-xs text-[#6B645C]">{when(r.created_at)}</td>
              <td className="px-4 py-2.5 text-xs text-[#1F1C18]">{r.admin_email}</td>
              <td className="px-4 py-2.5 text-xs font-medium text-[#1F1C18]">{formatAuditAction(r.action)}</td>
              <td className="px-4 py-2.5 text-xs">
                {r.tenant_id ? (
                  <Link
                    href={`/admin/tenants/${r.tenant_id}`}
                    className="inline-flex min-h-10 items-center text-[#1B4332] underline"
                  >
                    {tenantNames[r.tenant_id] ?? r.tenant_id.slice(0, 8)}
                  </Link>
                ) : "—"}
              </td>
              <td className="px-4 py-2.5 text-xs text-[#6B645C]">{formatDetails(r.details)}</td>
            </tr>
          ))
        )}
      </Table>

      {rows && shown.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#6B645C]">
          <span>Showing {startIdx}–{endIdx} of {num(shown.length)}</span>
          {totalPages > 1 ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={safePage <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-3.5 text-xs font-medium text-[#1F1C18] disabled:opacity-40"
              >
                Previous
              </button>
              <span>Page {safePage} of {totalPages}</span>
              <button
                type="button"
                disabled={safePage >= totalPages}
                onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-3.5 text-xs font-medium text-[#1F1C18] disabled:opacity-40"
              >
                Next
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
