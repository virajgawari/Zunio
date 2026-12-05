"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, ApiError, type AdminOverviewResponse, type PlanStatus } from "@/lib/api";

function planBadge(status: PlanStatus): string {
  switch (status) {
    case "active":
      return "bg-[#ECFDF5] text-[#059669] ring-1 ring-inset ring-[#A7F3D0]";
    case "trial":
      return "bg-[#EFF6FF] text-[#1D4ED8] ring-1 ring-inset ring-[#BFDBFE]";
    case "past_due":
      return "bg-[#FFFBEB] text-[#B45309] ring-1 ring-inset ring-[#FDE68A]";
    default:
      return "bg-[#F3F4F6] text-[#6B7280] ring-1 ring-inset ring-[#E5E7EB]";
  }
}

export default function AdminPage() {
  const [data, setData] = useState<AdminOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getAdminOverview()
      .then(setData)
      .catch((err) => {
        setError(
          err instanceof ApiError
            ? err.message
            : "Could not reach backend API. Ensure FastAPI is running on port 8000."
        );
      })
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="mx-auto max-w-6xl px-6 py-8">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#E5E7EB] pb-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-[#111827]">Founder Ledger</h1>
          <p className="mt-0.5 text-sm text-[#6B7280]">
            Active tenants, monthly conversations, LLM token spend, and MRR.
          </p>
        </div>

        {data && (
          <div className="text-left sm:text-right">
            <p className="text-xs font-medium text-[#6B7280]">Monthly Recurring Revenue</p>
            <p className="mt-0.5 text-2xl font-semibold tabular text-[#059669]">
              ₹{data.total_mrr_inr.toLocaleString("en-IN")}
              <span className="ml-2 font-mono text-xs font-normal text-[#6B7280]">
                (${data.total_mrr_usd.toFixed(2)})
              </span>
            </p>
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="mt-5 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B91C1C]"
        >
          {error}
        </div>
      )}

      {data && (
        <dl className="mt-6 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div className="rounded-lg border border-[#E5E7EB] bg-white px-4 py-3.5 shadow-2xs">
            <dt className="text-xs font-medium text-[#6B7280]">Active Paying</dt>
            <dd className="mt-1 text-2xl font-semibold tabular text-[#111827]">
              {data.active_tenants}
              <span className="ml-1.5 text-xs font-normal text-[#6B7280]">
                / {data.total_tenants}
              </span>
            </dd>
          </div>
          <div className="rounded-lg border border-[#E5E7EB] bg-white px-4 py-3.5 shadow-2xs">
            <dt className="text-xs font-medium text-[#6B7280]">In Trial</dt>
            <dd className="mt-1 text-2xl font-semibold tabular text-[#111827]">
              {data.trial_tenants}
            </dd>
          </div>
          <div className="rounded-lg border border-[#E5E7EB] bg-white px-4 py-3.5 shadow-2xs">
            <dt className="text-xs font-medium text-[#6B7280]">Monthly Convs</dt>
            <dd className="mt-1 text-2xl font-semibold tabular text-[#111827]">
              {data.total_monthly_conversations.toLocaleString()}
            </dd>
          </div>
          <div className="rounded-lg border border-[#E5E7EB] bg-white px-4 py-3.5 shadow-2xs">
            <dt className="text-xs font-medium text-[#6B7280]">Monthly Tokens</dt>
            <dd className="mt-1 text-2xl font-semibold tabular text-[#111827]">
              {data.total_monthly_tokens.toLocaleString()}
            </dd>
          </div>
        </dl>
      )}

      <div className="mt-6 overflow-x-auto rounded-lg border border-[#E5E7EB] bg-white shadow-2xs">
        <table className="w-full border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-[#E5E7EB] bg-[#F9FAFB] text-xs font-medium text-[#6B7280]">
              <th className="px-4 py-3">Business</th>
              <th className="px-4 py-3">Plan</th>
              <th className="px-4 py-3">Mode</th>
              <th className="px-4 py-3 text-right">Convs</th>
              <th className="px-4 py-3 text-right">Tokens / Cost</th>
              <th className="px-4 py-3 text-right">MRR</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F3F4F6]">
            {loading ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-xs text-[#6B7280]">
                  Loading ledger...
                </td>
              </tr>
            ) : !data || data.tenants.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center text-sm text-[#6B7280]">
                  No tenants registered yet.{" "}
                  <Link href="/onboarding" className="font-medium text-[#111827] underline">
                    Add your first business
                  </Link>
                  .
                </td>
              </tr>
            ) : (
              data.tenants.map((t) => (
                <tr key={t.id} className="hover:bg-[#F9FAFB]">
                  <td className="px-4 py-3.5">
                    <Link
                      href={`/dashboard?tenant=${t.id}`}
                      className="font-medium text-[#111827] hover:underline"
                    >
                      {t.business_name}
                    </Link>
                    <p className="text-xs text-[#6B7280]">{t.owner_email}</p>
                  </td>
                  <td className="px-4 py-3.5">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium uppercase ${planBadge(t.plan_status)}`}
                    >
                      {t.plan_status}
                    </span>
                    <p className="mt-1 text-xs capitalize text-[#6B7280]">
                      {t.plan_tier} · {t.billing_provider ?? "unassigned"}
                    </p>
                  </td>
                  <td className="px-4 py-3.5 text-xs text-[#4B5563]">
                    <span className="font-medium capitalize text-[#111827]">
                      {t.automation_mode}
                    </span>
                    <p className="mt-0.5 text-[#9CA3AF]">
                      WA: {t.whatsapp_connected ? "On" : "Hold"} · GCal:{" "}
                      {t.gcal_connected ? "On" : "Hold"}
                    </p>
                  </td>
                  <td className="px-4 py-3.5 text-right font-mono text-xs tabular text-[#111827]">
                    {t.monthly_conversations}
                  </td>
                  <td className="px-4 py-3.5 text-right font-mono text-xs tabular text-[#111827]">
                    {t.monthly_tokens.toLocaleString()}
                    <span className="block text-[11px] text-[#6B7280]">
                      ${t.estimated_llm_cost_usd.toFixed(4)}
                    </span>
                  </td>
                  <td className="px-4 py-3.5 text-right font-mono text-xs font-medium tabular text-[#059669]">
                    {t.mrr_inr > 0 ? `₹${t.mrr_inr.toLocaleString("en-IN")}` : "—"}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </main>
  );
}
