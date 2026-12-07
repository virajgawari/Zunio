"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Badge, ErrorBox, Table, errMsg, formatStatus, inr, num, statusTone, usd, when } from "@/components/admin";
import { api, type AdminTenantSummary } from "@/lib/api";

const PAGE_SIZE = 25;
type SortKey = "cost_desc" | "margin_asc" | "tokens_desc" | "name_asc" | "activity_desc";

export default function AdminTenants() {
  const [rows, setRows] = useState<AdminTenantSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [sortBy, setSortBy] = useState<SortKey>("cost_desc");
  const [page, setPage] = useState(1);

  const load = useCallback(async () => {
    setError(null);
    try {
      setRows(await api.adminTenants());
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const filtered = (rows ?? []).filter((t) => {
      if (needle && !t.business_name.toLowerCase().includes(needle) && !t.owner_email.toLowerCase().includes(needle)) {
        return false;
      }
      if (statusFilter === "suspended") return t.is_suspended;
      if (statusFilter !== "all") return !t.is_suspended && t.plan_status === statusFilter;
      return true;
    });
    return [...filtered].sort((a, b) => {
      if (sortBy === "margin_asc") return a.margin_usd - b.margin_usd;
      if (sortBy === "tokens_desc") return b.month_tokens - a.month_tokens;
      if (sortBy === "name_asc") return a.business_name.localeCompare(b.business_name);
      if (sortBy === "activity_desc") {
        const ta = a.last_activity_at ? new Date(a.last_activity_at).getTime() : 0;
        const tb = b.last_activity_at ? new Date(b.last_activity_at).getTime() : 0;
        return tb - ta;
      }
      return b.month_cost_usd - a.month_cost_usd;
    });
  }, [rows, q, statusFilter, sortBy]);

  useEffect(() => {
    setPage(1);
  }, [q, statusFilter, sortBy]);

  const totalPages = Math.max(1, Math.ceil(shown.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const paged = shown.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
  const startIdx = shown.length === 0 ? 0 : (safePage - 1) * PAGE_SIZE + 1;
  const endIdx = Math.min(safePage * PAGE_SIZE, shown.length);

  if (error) return <ErrorBox message={error} onRetry={() => void load()} />;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-[#1F1C18]">Businesses</h2>
        {rows && rows.length >= 500 ? (
          <p className="text-xs text-[#6B645C]">API caps results at 500 businesses.</p>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex min-w-0 flex-1 items-center gap-2 sm:max-w-sm">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search business or email"
            aria-label="Search businesses"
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
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-3 py-2 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
        >
          <option value="all">All statuses</option>
          <option value="active">Active</option>
          <option value="trial">Trial</option>
          <option value="past_due">Past due</option>
          <option value="suspended">Suspended</option>
          <option value="cancelled">Cancelled</option>
          <option value="expired">Expired</option>
        </select>

        <select
          aria-label="Sort businesses"
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as SortKey)}
          className="min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-3 py-2 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
        >
          <option value="cost_desc">Highest AI cost</option>
          <option value="margin_asc">Lowest margin</option>
          <option value="tokens_desc">Most tokens</option>
          <option value="activity_desc">Recent activity</option>
          <option value="name_asc">Name (A–Z)</option>
        </select>
      </div>

      {/* Mobile card list */}
      <div className="space-y-3 md:hidden">
        {!rows ? (
          <p role="status" className="rounded-xl border border-[#E6DFD5] bg-white px-4 py-8 text-center text-xs text-[#6B645C]">Loading…</p>
        ) : paged.length === 0 ? (
          <p className="rounded-xl border border-[#E6DFD5] bg-white px-4 py-8 text-center text-sm text-[#6B645C]">No businesses match.</p>
        ) : (
          paged.map((t) => (
            <div key={t.id} className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <Link href={`/admin/tenants/${t.id}`} className="inline-flex min-h-10 items-center font-medium text-[#1F1C18] underline">
                    {t.business_name}
                  </Link>
                  <p className="truncate text-xs text-[#6B645C]">{t.owner_email}</p>
                </div>
                <Badge tone={t.is_suspended ? "red" : statusTone(t.plan_status)}>
                  {formatStatus(t.is_suspended ? "suspended" : t.plan_status)}
                </Badge>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                <div>
                  <dt className="text-[#6B645C]">Tier</dt>
                  <dd className="font-medium capitalize text-[#1F1C18]">{t.plan_tier}</dd>
                </div>
                <div>
                  <dt className="text-[#6B645C]">Tokens</dt>
                  <dd className="font-mono text-[#1F1C18]">{num(t.month_tokens)} / {num(t.monthly_token_cap)}</dd>
                </div>
                <div>
                  <dt className="text-[#6B645C]">AI Cost / MRR</dt>
                  <dd className="font-mono text-[#1F1C18]">
                    {usd(t.month_cost_usd, 4)} ({inr(t.month_cost_inr, 2)}) / {usd(t.mrr_usd)} ({inr(t.mrr_inr, 0)})
                  </dd>
                </div>
                <div>
                  <dt className="text-[#6B645C]">Margin</dt>
                  <dd className={`font-mono ${t.margin_usd < 0 ? "text-[#B91C1C]" : "text-[#1F1C18]"}`}>
                    {usd(t.margin_usd)} ({inr(t.margin_inr, 0)})
                  </dd>
                </div>
              </dl>
              <p className="mt-2 text-[11px] text-[#6B645C]">Last active: {when(t.last_activity_at)}</p>
            </div>
          ))
        )}
      </div>

      {/* Desktop table */}
      <div className="hidden md:block">
        <Table head={["Business", "Plan", "Tokens", "Cost", "MRR", "Margin", "Last active"]}>
          {!rows ? (
            <tr><td colSpan={7} className="px-4 py-8 text-center text-xs text-[#6B645C]"><span role="status">Loading…</span></td></tr>
          ) : paged.length === 0 ? (
            <tr><td colSpan={7} className="px-4 py-8 text-center text-sm text-[#6B645C]">No businesses match.</td></tr>
          ) : (
            paged.map((t) => (
              <tr key={t.id} className="hover:bg-[#FBF9F6]">
                <td className="px-4 py-3">
                  <Link href={`/admin/tenants/${t.id}`} className="font-medium text-[#1F1C18] hover:underline">{t.business_name}</Link>
                  <p className="text-xs text-[#6B645C]">{t.owner_email}</p>
                </td>
                <td className="px-4 py-3">
                  <Badge tone={t.is_suspended ? "red" : statusTone(t.plan_status)}>
                    {formatStatus(t.is_suspended ? "suspended" : t.plan_status)}
                  </Badge>
                  <p className="mt-1 text-xs capitalize text-[#6B645C]">{t.plan_tier}</p>
                </td>
                <td className="px-4 py-3 font-mono text-xs">{num(t.month_tokens)} / {num(t.monthly_token_cap)}</td>
                <td className="px-4 py-3 font-mono text-xs">
                  <div>{usd(t.month_cost_usd, 4)}</div>
                  <div className="text-[11px] text-[#6B645C]">{inr(t.month_cost_inr, 2)}</div>
                </td>
                <td className="px-4 py-3 font-mono text-xs">
                  <div>{usd(t.mrr_usd)}</div>
                  <div className="text-[11px] text-[#6B645C]">{inr(t.mrr_inr, 0)}</div>
                </td>
                <td className={`px-4 py-3 font-mono text-xs ${t.margin_usd < 0 ? "text-[#B91C1C]" : ""}`}>
                  <div>{usd(t.margin_usd)}</div>
                  <div className="text-[11px] text-[#6B645C]">{inr(t.margin_inr, 0)}</div>
                </td>
                <td className="px-4 py-3 text-xs text-[#6B645C]">{when(t.last_activity_at)}</td>
              </tr>
            ))
          )}
        </Table>
      </div>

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
