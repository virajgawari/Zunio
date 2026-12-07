"use client";

import { Linkify } from "@/components/chat/Linkify";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  Badge,
  ErrorBox,
  Stat,
  Table,
  errMsg,
  formatLeadState,
  formatStatus,
  inr,
  num,
  statusTone,
  usd,
  when,
} from "@/components/admin";
import { PLANS, normalizeTier } from "@/lib/plans";
import {
  api,
  type AdminChatMessage,
  type AdminCostRow,
  type AdminLeadRow,
  type AdminTenantDetail,
  type PlanStatus,
} from "@/lib/api";

const STATUSES: PlanStatus[] = ["trial", "active", "past_due", "cancelled", "expired"];

export default function AdminTenantPage() {
  const { id } = useParams<{ id: string }>();
  const [t, setT] = useState<AdminTenantDetail | null>(null);
  const [leads, setLeads] = useState<AdminLeadRow[]>([]);
  const [modelCosts, setModelCosts] = useState<AdminCostRow[]>([]);
  const [chat, setChat] = useState<{ lead: AdminLeadRow; messages: AdminChatMessage[] } | null>(null);
  const [loadingLeadId, setLoadingLeadId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [tier, setTier] = useState("starter");
  const [status, setStatus] = useState<PlanStatus>("active");
  const [cap, setCap] = useState("500000");
  const [trialEnds, setTrialEnds] = useState("");

  const [showSuspendForm, setShowSuspendForm] = useState(false);
  const [suspendReason, setSuspendReason] = useState("");
  const [suspendError, setSuspendError] = useState<string | null>(null);
  const [showImpersonateConfirm, setShowImpersonateConfirm] = useState(false);

  const chatViewerRef = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [d, l, mc] = await Promise.all([
        api.adminTenant(id),
        api.adminLeads(id),
        api.adminCosts("model", id),
      ]);
      setT(d);
      setLeads(l);
      setModelCosts(mc);
      setTier(normalizeTier(d.plan_tier));
      setStatus(d.plan_status as PlanStatus);
      setCap(String(d.monthly_token_cap));
      setTrialEnds(d.trial_ends_at ? d.trial_ends_at.slice(0, 10) : "");
    } catch (e) {
      setError(errMsg(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!chat || !chatViewerRef.current) return;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    chatViewerRef.current.scrollIntoView({
      behavior: prefersReduced ? "auto" : "smooth",
      block: "nearest",
    });
  }, [chat]);

  async function act(fn: () => Promise<unknown>, after?: () => void) {
    setBusy(true);
    setError(null);
    setPlanError(null);
    setSavedMsg(null);
    try {
      await fn();
      if (after) after();
      else await load();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  async function openChat(lead: AdminLeadRow) {
    setLoadingLeadId(lead.id);
    setError(null);
    try {
      const messages = await api.adminChat(id, lead.id);
      setChat({ lead, messages });
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setLoadingLeadId(null);
    }
  }

  if (!t) {
    return error ? (
      <div className="space-y-4">
        <Link href="/admin/tenants" className="inline-flex min-h-10 items-center text-xs text-[#5C554D] underline">
          ← All businesses
        </Link>
        <ErrorBox message={error} onRetry={() => void load()} />
      </div>
    ) : (
      <p role="status" className="text-sm text-[#6B645C]">Loading…</p>
    );
  }

  return (
    <div className="space-y-6">
      <Link href="/admin/tenants" className="inline-flex min-h-10 items-center text-xs text-[#5C554D] underline">
        ← All businesses
      </Link>

      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#1F1C18]">{t.business_name}</h2>
          <p className="text-xs text-[#6B645C]">{t.owner_name} · {t.owner_email} · {t.business_category}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Badge tone={t.is_suspended ? "red" : statusTone(t.plan_status)}>
              {formatStatus(t.is_suspended ? "suspended" : t.plan_status)}
            </Badge>
            <Badge tone={t.whatsapp_connected ? "green" : "gray"}>WhatsApp {t.whatsapp_connected ? "on" : "off"}</Badge>
            <Badge tone={t.gcal_connected ? "green" : "gray"}>Calendar {t.gcal_connected ? "on" : "off"}</Badge>
          </div>
          {t.is_suspended ? (
            <p className="mt-2 text-xs text-[#B91C1C]">
              Suspended {when(t.suspended_at)}
              {t.suspended_reason ? `: ${t.suspended_reason}` : ""}
            </p>
          ) : null}
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              setShowSuspendForm(false);
              setShowImpersonateConfirm((v) => !v);
            }}
            className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] hover:bg-[#FBF9F6] disabled:opacity-50"
          >
            Impersonate
          </button>
          {t.is_suspended ? (
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(() => api.adminReactivate(id))}
              className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
            >
              Reactivate
            </button>
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setShowImpersonateConfirm(false);
                setSuspendError(null);
                setShowSuspendForm((v) => !v);
              }}
              className="inline-flex min-h-10 items-center rounded-full bg-[#B91C1C] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#991B1B] disabled:opacity-50"
            >
              Suspend
            </button>
          )}
        </div>
      </div>

      {showImpersonateConfirm ? (
        <div className="rounded-xl border border-[#E6DFD5] bg-[#FBF9F6] p-4">
          <p className="text-sm text-[#1F1C18]">
            Open this business&apos;s dashboard as them (audit-logged). Use &lsquo;Exit impersonation&rsquo; in the top banner to return.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void act(() => api.adminImpersonate(id), () => window.location.assign("/dashboard"))}
              className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
            >
              Continue to dashboard
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setShowImpersonateConfirm(false)}
              className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#5C554D]"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}

      {showSuspendForm ? (
        <form
          className="rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] p-4"
          onSubmit={(e) => {
            e.preventDefault();
            const trimmed = suspendReason.trim();
            if (trimmed.length < 3) {
              setSuspendError("Please enter a reason (at least 3 characters).");
              return;
            }
            setSuspendError(null);
            void act(
              () => api.adminSuspend(id, trimmed),
              async () => {
                setShowSuspendForm(false);
                setSuspendReason("");
                await load();
              }
            );
          }}
        >
          <label className="block text-xs font-medium text-[#9A3412]">
            Reason for suspending {t.business_name}
            <input
              type="text"
              value={suspendReason}
              onChange={(e) => {
                setSuspendReason(e.target.value);
                if (suspendError) setSuspendError(null);
              }}
              placeholder="e.g., Chargeback / abuse / requested pause"
              className="mt-1.5 block min-h-10 w-full max-w-md rounded-xl border border-[#E8B4A2] bg-white px-3 py-2 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            />
          </label>
          {suspendError ? <p role="alert" className="mt-2 text-xs font-medium text-[#B91C1C]">{suspendError}</p> : null}
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="submit"
              disabled={busy}
              className="inline-flex min-h-10 items-center rounded-full bg-[#B91C1C] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#991B1B] disabled:opacity-50"
            >
              Confirm suspend
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setShowSuspendForm(false);
                setSuspendError(null);
              }}
              className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#5C554D]"
            >
              Cancel
            </button>
          </div>
        </form>
      ) : null}

      {error ? <ErrorBox message={error} /> : null}

      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat
          label="Tokens this month"
          value={num(t.month_tokens)}
          sub={`${t.token_cap_used_pct.toFixed(0)}% of ${num(t.monthly_token_cap)}`}
          tone={t.token_cap_used_pct >= 80 ? "bad" : undefined}
        />
        <Stat label="AI cost" value={usd(t.month_cost_usd, 4)} sub={inr(t.month_cost_inr, 2)} />
        <Stat label="MRR" value={usd(t.mrr_usd)} sub={inr(t.mrr_inr, 0)} tone="good" />
        <Stat label="Margin" value={usd(t.margin_usd)} sub={inr(t.margin_inr, 0)} tone={t.margin_usd < 0 ? "bad" : "good"} />
        <Stat label="Appointments" value={num(t.appointments_total)} />
        <Stat label="Knowledge chunks" value={num(t.knowledge_chunks)} />
        <Stat
          label="Leads"
          value={num(Object.values(t.leads_by_state).reduce((a, b) => a + b, 0))}
          sub={Object.entries(t.leads_by_state).map(([k, v]) => `${formatLeadState(k)}: ${v}`).join(", ") || "none"}
        />
        <Stat label="Last activity" value={when(t.last_activity_at)} compact />
      </dl>

      <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-[#1F1C18]">AI usage by model (last 30 days)</h3>
          <Link
            href={`/admin/costs?tenant_id=${t.id}`}
            className="inline-flex min-h-9 items-center text-xs font-medium text-[#1B4332] underline"
          >
            View full usage &amp; cost breakdown →
          </Link>
        </div>
        <Table head={["Model", "Cost (USD)", "Cost (INR)", "Calls", "Failures", "Tokens"]}>
          {modelCosts.length === 0 ? (
            <tr>
              <td colSpan={6} className="px-4 py-6 text-center text-xs text-[#6B645C]">
                No AI usage recorded in the last 30 days.
              </td>
            </tr>
          ) : (
            modelCosts.map((c) => (
              <tr key={c.key}>
                <td className="px-4 py-2.5 font-mono text-xs text-[#1F1C18]">{c.key}</td>
                <td className="px-4 py-2.5 font-mono text-xs">{usd(c.cost_usd, 4)}</td>
                <td className="px-4 py-2.5 font-mono text-xs text-[#5C554D]">{inr(c.cost_inr, 2)}</td>
                <td className="px-4 py-2.5 font-mono text-xs">{num(c.calls)}</td>
                <td className={`px-4 py-2.5 font-mono text-xs ${c.failures ? "text-[#B91C1C]" : ""}`}>{num(c.failures)}</td>
                <td className="px-4 py-2.5 font-mono text-xs">{num(c.prompt_tokens + c.completion_tokens)}</td>
              </tr>
            ))
          )}
        </Table>
      </section>

      <section className="rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
        <h3 className="text-sm font-semibold text-[#1F1C18]">Plan &amp; token cap</h3>
        <form
          className="mt-3 flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            setPlanError(null);
            setSavedMsg(null);
            const parsedCap = Number(cap);
            if (!Number.isInteger(parsedCap) || parsedCap < 1000) {
              setPlanError("Monthly token cap must be a whole number of at least 1,000.");
              return;
            }
            const nextTrial = trialEnds ? `${trialEnds}T23:59:59Z` : null;
            const prevTrial = t.trial_ends_at ? t.trial_ends_at.slice(0, 10) : "";
            const trialPatch = trialEnds !== prevTrial ? { trial_ends_at: nextTrial } : {};
            void act(
              () =>
                api.adminPatchPlan(id, {
                  plan_tier: tier,
                  plan_status: status,
                  monthly_token_cap: parsedCap,
                  ...trialPatch,
                }),
              async () => {
                await load();
                setSavedMsg("Plan & token cap saved.");
              }
            );
          }}
        >
          <label className="text-xs text-[#6B645C]">
            Tier
            <select
              value={tier}
              onChange={(e) => setTier(e.target.value)}
              className="mt-1 block min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-2.5 py-1.5 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            >
              {PLANS.map((p) => (
                <option key={p.tier} value={p.tier}>{p.name}</option>
              ))}
            </select>
          </label>
          <label className="text-xs text-[#6B645C]">
            Status
            <select
              value={status}
              onChange={(e) => setStatus(e.target.value as PlanStatus)}
              className="mt-1 block min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-2.5 py-1.5 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>{formatStatus(s)}</option>
              ))}
            </select>
          </label>
          <label className="text-xs text-[#6B645C]">
            Monthly token cap
            <input
              type="number"
              min={1000}
              step={1}
              value={cap}
              onChange={(e) => {
                setCap(e.target.value);
                if (planError) setPlanError(null);
              }}
              className="mt-1 block min-h-10 w-36 rounded-xl border border-[#E6DFD5] bg-white px-2.5 py-1.5 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            />
          </label>
          <label className="text-xs text-[#6B645C]">
            Trial ends
            <input
              type="date"
              value={trialEnds}
              onChange={(e) => setTrialEnds(e.target.value)}
              className="mt-1 block min-h-10 rounded-xl border border-[#E6DFD5] bg-white px-2.5 py-1.5 text-sm text-[#1F1C18] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
          >
            Save
          </button>
          {savedMsg && <span role="status" className="text-xs font-medium text-[#059669]">{savedMsg}</span>}
          {planError && <span role="alert" className="text-xs font-medium text-[#B91C1C]">{planError}</span>}
        </form>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold text-[#1F1C18]">Customer chats (read-only)</h3>
        <Table head={["Customer", "State", "Messages", "Last message", ""]}>
          {leads.length === 0 ? (
            <tr><td colSpan={5} className="px-4 py-6 text-center text-sm text-[#6B645C]">No customers yet.</td></tr>
          ) : (
            leads.map((l) => {
              const isSelected = chat?.lead.id === l.id;
              const isLoading = loadingLeadId === l.id;
              return (
                <tr key={l.id} className={isSelected ? "bg-[#F5F2EC]" : undefined}>
                  <td className="px-4 py-2.5 text-sm text-[#1F1C18]">
                    {l.customer_name ?? "—"}
                    <span className="ml-2 font-mono text-xs text-[#6B645C]">{l.customer_phone}</span>
                  </td>
                  <td className="px-4 py-2.5 text-xs text-[#1F1C18]">{formatLeadState(l.state)}</td>
                  <td className="px-4 py-2.5 text-xs text-[#1F1C18]">{num(l.message_count)}</td>
                  <td className="px-4 py-2.5 text-xs text-[#6B645C]">{when(l.last_message_at)}</td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      disabled={isLoading}
                      className="inline-flex min-h-10 items-center text-xs font-medium text-[#1B4332] underline disabled:opacity-50"
                      onClick={() => void openChat(l)}
                    >
                      {isLoading ? "Loading…" : "View"}
                    </button>
                  </td>
                </tr>
              );
            })
          )}
        </Table>
        {chat ? (
          <div ref={chatViewerRef} className="mt-4 rounded-xl border border-[#E6DFD5] bg-white p-4 shadow-2xs">
            <div className="flex items-center justify-between gap-2 text-xs text-[#6B645C]">
              <span>{chat.lead.customer_name ?? chat.lead.customer_phone} (access is audit-logged)</span>
              <button
                type="button"
                aria-label="Close chat transcript"
                onClick={() => setChat(null)}
                className="inline-flex min-h-10 items-center px-2 font-medium text-[#1F1C18] underline"
              >
                Close
              </button>
            </div>
            <ul className="mt-3 space-y-2">
              {chat.messages.map((m) => {
                const bubbleStyle =
                  m.direction === "inbound"
                    ? "bg-[#F5F2EC] text-[#1F1C18]"
                    : m.direction === "draft"
                      ? "ml-auto border border-dashed border-[#D6B88D] bg-[#FFFBEB] text-[#1F1C18]"
                      : "ml-auto bg-[#E8F3EC] text-[#1F1C18]";
                return (
                  <li key={m.id} className={`w-fit max-w-[80%] whitespace-pre-wrap break-words rounded-xl px-3 py-2 text-sm ${bubbleStyle}`}>
                    <Linkify text={m.content} />
                    <p className="mt-1 text-[10px] text-[#6B645C]">
                      {m.direction === "draft" ? "Draft · " : ""}
                      {m.agent_name ? `${m.agent_name} · ` : ""}
                      {when(m.created_at)}
                    </p>
                  </li>
                );
              })}
            </ul>
          </div>
        ) : null}
      </section>
    </div>
  );
}
