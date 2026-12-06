"use client";

import { Linkify } from "@/components/chat/Linkify";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { Badge, ErrorBox, Stat, Table, errMsg, num, statusTone, usd, when } from "@/components/admin";
import {
  api,
  type AdminChatMessage,
  type AdminLeadRow,
  type AdminTenantDetail,
  type PlanStatus,
} from "@/lib/api";

const STATUSES: PlanStatus[] = ["trial", "active", "past_due", "cancelled", "expired"];

export default function AdminTenantPage() {
  const { id } = useParams<{ id: string }>();
  const [t, setT] = useState<AdminTenantDetail | null>(null);
  const [leads, setLeads] = useState<AdminLeadRow[]>([]);
  const [chat, setChat] = useState<{ lead: AdminLeadRow; messages: AdminChatMessage[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [tier, setTier] = useState("starter");
  const [status, setStatus] = useState<PlanStatus>("active");
  const [cap, setCap] = useState("500000");

  const load = useCallback(async () => {
    try {
      const [d, l] = await Promise.all([api.adminTenant(id), api.adminLeads(id)]);
      setT(d);
      setLeads(l);
      setTier(d.plan_tier);
      setStatus(d.plan_status as PlanStatus);
      setCap(String(d.monthly_token_cap));
    } catch (e) {
      setError(errMsg(e));
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(fn: () => Promise<unknown>, after?: () => void) {
    setBusy(true);
    setError(null);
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

  function suspend() {
    const reason = window.prompt("Reason for suspending this business?");
    if (reason && reason.trim().length >= 3) void act(() => api.adminSuspend(id, reason.trim()));
  }

  function impersonate() {
    if (!window.confirm("Open this business's dashboard as them? This is audit-logged.")) return;
    void act(() => api.adminImpersonate(id), () => window.location.assign("/dashboard"));
  }

  if (!t) return error ? <ErrorBox message={error} /> : <p className="text-sm text-[#6B7280]">Loading…</p>;

  return (
    <div className="space-y-6">
      <Link href="/admin/tenants" className="text-xs text-[#5C554D] underline">← All businesses</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#111827]">{t.business_name}</h2>
          <p className="text-xs text-[#6B7280]">{t.owner_name} · {t.owner_email} · {t.business_category}</p>
          <div className="mt-2 flex gap-2">
            <Badge tone={t.is_suspended ? "red" : statusTone(t.plan_status)}>{t.is_suspended ? "suspended" : t.plan_status}</Badge>
            <Badge tone={t.whatsapp_connected ? "green" : "gray"}>WhatsApp {t.whatsapp_connected ? "on" : "off"}</Badge>
            <Badge tone={t.gcal_connected ? "green" : "gray"}>Calendar {t.gcal_connected ? "on" : "off"}</Badge>
          </div>
          {t.is_suspended ? <p className="mt-2 text-xs text-[#B91C1C]">Suspended {when(t.suspended_at)}: {t.suspended_reason}</p> : null}
        </div>
        <div className="flex gap-2">
          <button type="button" disabled={busy} onClick={impersonate} className="rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold">Impersonate</button>
          {t.is_suspended ? (
            <button type="button" disabled={busy} onClick={() => void act(() => api.adminReactivate(id))} className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white">Reactivate</button>
          ) : (
            <button type="button" disabled={busy} onClick={suspend} className="rounded-full bg-[#B91C1C] px-4 py-1.5 text-xs font-semibold text-white">Suspend</button>
          )}
        </div>
      </div>

      {error ? <ErrorBox message={error} /> : null}

      <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Stat label="Tokens this month" value={num(t.month_tokens)} sub={`${t.token_cap_used_pct.toFixed(0)}% of ${num(t.monthly_token_cap)}`} tone={t.token_cap_used_pct >= 80 ? "bad" : undefined} />
        <Stat label="AI cost" value={usd(t.month_cost_usd, 4)} />
        <Stat label="MRR" value={usd(t.mrr_usd)} tone="good" />
        <Stat label="Margin" value={usd(t.margin_usd)} tone={t.margin_usd < 0 ? "bad" : "good"} />
        <Stat label="Appointments" value={t.appointments_total} />
        <Stat label="Knowledge chunks" value={t.knowledge_chunks} />
        <Stat label="Leads" value={Object.values(t.leads_by_state).reduce((a, b) => a + b, 0)} sub={Object.entries(t.leads_by_state).map(([k, v]) => `${k}: ${v}`).join(", ")} />
        <Stat label="Last activity" value={<span className="text-sm">{when(t.last_activity_at)}</span>} />
      </dl>

      <section className="rounded-lg border border-[#E5E7EB] bg-white p-4 shadow-2xs">
        <h3 className="text-sm font-semibold text-[#111827]">Plan &amp; token cap</h3>
        <form
          className="mt-3 flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            void act(() => api.adminPatchPlan(id, { plan_tier: tier, plan_status: status, monthly_token_cap: Number(cap) }));
          }}
        >
          <label className="text-xs text-[#6B7280]">Tier
            <select value={tier} onChange={(e) => setTier(e.target.value)} className="mt-1 block rounded-md border border-[#E5E7EB] px-2 py-1.5 text-sm text-[#111827]">
              <option value="starter">starter</option>
              <option value="pro">pro</option>
            </select>
          </label>
          <label className="text-xs text-[#6B7280]">Status
            <select value={status} onChange={(e) => setStatus(e.target.value as PlanStatus)} className="mt-1 block rounded-md border border-[#E5E7EB] px-2 py-1.5 text-sm text-[#111827]">
              {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label className="text-xs text-[#6B7280]">Monthly token cap
            <input type="number" min={1000} value={cap} onChange={(e) => setCap(e.target.value)} className="mt-1 block w-36 rounded-md border border-[#E5E7EB] px-2 py-1.5 text-sm text-[#111827]" />
          </label>
          <button type="submit" disabled={busy} className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white">Save</button>
        </form>
      </section>

      <section>
        <h3 className="mb-2 text-sm font-semibold text-[#111827]">Customer chats (read-only)</h3>
        <Table head={["Customer", "State", "Messages", "Last message", ""]}>
          {leads.length === 0 ? (
            <tr><td colSpan={5} className="px-4 py-6 text-center text-sm text-[#6B7280]">No customers yet.</td></tr>
          ) : (
            leads.map((l) => (
              <tr key={l.id}>
                <td className="px-4 py-2.5 text-sm">{l.customer_name ?? "—"}<span className="ml-2 font-mono text-xs text-[#6B7280]">{l.customer_phone}</span></td>
                <td className="px-4 py-2.5 text-xs">{l.state}</td>
                <td className="px-4 py-2.5 text-xs">{l.message_count}</td>
                <td className="px-4 py-2.5 text-xs text-[#6B7280]">{when(l.last_message_at)}</td>
                <td className="px-4 py-2.5 text-right">
                  <button type="button" className="text-xs font-medium text-[#1B4332] underline" onClick={() => void act(async () => setChat({ lead: l, messages: await api.adminChat(id, l.id) }), () => undefined)}>View</button>
                </td>
              </tr>
            ))
          )}
        </Table>
        {chat ? (
          <div className="mt-4 rounded-lg border border-[#E5E7EB] bg-white p-4">
            <div className="flex justify-between text-xs text-[#6B7280]">
              <span>{chat.lead.customer_name ?? chat.lead.customer_phone} (access is audit-logged)</span>
              <button type="button" onClick={() => setChat(null)} className="underline">Close</button>
            </div>
            <ul className="mt-3 space-y-2">
              {chat.messages.map((m) => (
                <li key={m.id} className={`max-w-[80%] rounded-lg px-3 py-2 text-sm ${m.direction === "inbound" ? "bg-[#F3F4F6]" : "ml-auto bg-[#E8F3EC]"}`}>
                  <Linkify text={m.content} />
                  <p className="mt-1 text-[10px] text-[#6B7280]">{m.agent_name ? `${m.agent_name} · ` : ""}{when(m.created_at)}</p>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>
    </div>
  );
}
