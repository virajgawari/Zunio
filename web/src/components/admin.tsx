"use client";

import { useState, type ReactNode } from "react";

export const USD_TO_INR_RATE = 84;

export const usd = (n: number, digits = 2) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(n);

export const inr = (n: number, digits = 2) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(n);
export const num = (n: number) => n.toLocaleString("en-US");
export function when(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeStyle: "short" }).format(d);
}

const STATUS_LABELS: Record<string, string> = {
  trial: "Trial",
  active: "Active",
  past_due: "Past due",
  cancelled: "Cancelled",
  expired: "Expired",
  suspended: "Suspended",
};

export function formatStatus(status: string): string {
  return STATUS_LABELS[status] ?? status.replace(/_/g, " ");
}

const LEAD_STATE_LABELS: Record<string, string> = {
  NEW: "New",
  QUALIFYING: "Qualifying",
  SLOT_PROPOSED: "Slot proposed",
  BOOKED: "Booked",
  COLD: "Cold",
  ESCALATED: "Escalated",
};

export function formatLeadState(state: string): string {
  return LEAD_STATE_LABELS[state] ?? state.replace(/_/g, " ");
}

const AUDIT_ACTION_LABELS: Record<string, string> = {
  "tenant.suspend": "Suspended business",
  "tenant.reactivate": "Reactivated business",
  "tenant.plan_patch": "Updated plan",
  "tenant.impersonate": "Impersonated business",
  "chat.view": "Viewed chat",
};

export function formatAuditAction(action: string): string {
  return AUDIT_ACTION_LABELS[action] ?? action.replace(/[._]/g, " ");
}

export function Stat({
  label,
  value,
  sub,
  tone,
  compact,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: "bad" | "good";
  compact?: boolean;
}) {
  const color = tone === "bad" ? "text-[#B91C1C]" : tone === "good" ? "text-[#059669]" : "text-[#1F1C18]";
  return (
    <div className="rounded-xl border border-[#E6DFD5] bg-white px-4 py-3.5 shadow-2xs">
      <dt className="text-xs font-medium text-[#6B645C]">{label}</dt>
      <dd className={`mt-1 ${compact ? "text-base leading-snug" : "text-2xl tabular"} font-semibold ${color}`}>{value}</dd>
      {sub ? <dd className="mt-0.5 text-[11px] text-[#6B645C]">{sub}</dd> : null}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]">
      <span>{message}</span>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex min-h-10 items-center rounded-full border border-[#E8B4A2] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#9A3412] hover:bg-[#FCE8E0]"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone: "green" | "blue" | "amber" | "red" | "gray" }) {
  const t = {
    green: "bg-[#ECFDF5] text-[#059669] ring-[#A7F3D0]",
    blue: "bg-[#EFF6FF] text-[#1D4ED8] ring-[#BFDBFE]",
    amber: "bg-[#FFFBEB] text-[#B45309] ring-[#FDE68A]",
    red: "bg-[#FEF2F2] text-[#B91C1C] ring-[#FECACA]",
    gray: "bg-[#F5F2EC] text-[#6B645C] ring-[#E6DFD5]",
  }[tone];
  return <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-medium uppercase ring-1 ring-inset ${t}`}>{children}</span>;
}

export function statusTone(s: string): "green" | "blue" | "amber" | "red" | "gray" {
  return s === "active" ? "green" : s === "trial" ? "blue" : s === "past_due" ? "amber" : s === "suspended" ? "red" : "gray";
}

/** Interactive SVG bar chart with axes, labels, and screen-reader table (no chart dependency). */
export function BarChart({ data, height = 140 }: { data: { label: string; value: number }[]; height?: number }) {
  const [activeIdx, setActiveIdx] = useState<number | null>(null);
  const maxRaw = data.length ? Math.max(...data.map((d) => d.value), 0) : 0;
  const max = maxRaw > 0 ? maxRaw : 1;
  const w = 100 / Math.max(data.length, 1);
  const active = activeIdx !== null ? data[activeIdx] : null;
  const midIdx = data.length > 2 ? Math.floor((data.length - 1) / 2) : -1;

  return (
    <div className="mt-2">
      <div className="mb-1 flex items-center justify-between text-[11px] text-[#6B645C]">
        <span>
          {maxRaw > 0
            ? `Peak: ${usd(maxRaw, 4)} · ${inr(maxRaw * USD_TO_INR_RATE, 2)}`
            : "All values $0.0000 · ₹0.00"}
        </span>
        <span aria-live="polite" className="font-mono font-medium text-[#1F1C18]">
          {active
            ? `${active.label}: ${usd(active.value, 4)} · ${inr(active.value * USD_TO_INR_RATE, 2)}`
            : "Hover or focus a bar for details"}
        </span>
      </div>
      <div className="flex gap-2">
        <div className="flex flex-col justify-between py-0.5 text-right font-mono text-[10px] text-[#6B645C]" style={{ height }}>
          <span>{usd(maxRaw, 2)}</span>
          <span>$0.00</span>
        </div>
        <div className="relative min-w-0 flex-1 border-b border-l border-[#E6DFD5]">
          <div className="pointer-events-none absolute inset-x-0 top-1/2 border-t border-dashed border-[#EFEAE2]" />
          <svg viewBox={`0 0 100 ${height / 4}`} preserveAspectRatio="none" className="block w-full" style={{ height }} role="img" aria-label="Cost per period">
            {data.map((d, i) => {
              const barH = maxRaw > 0 ? Math.max((d.value / max) * (height / 4 - 2), d.value > 0 ? 1.5 : 0.4) : 0.4;
              const isSelected = activeIdx === i;
              const labelText = `${d.label}: ${usd(d.value, 4)} · ${inr(d.value * USD_TO_INR_RATE, 2)}`;
              return (
                <rect
                  key={d.label}
                  x={i * w + w * 0.15}
                  y={height / 4 - barH}
                  width={w * 0.7}
                  height={barH}
                  fill={isSelected ? "#1B4332" : "#2D6A4F"}
                  tabIndex={0}
                  role="button"
                  aria-label={labelText}
                  onMouseEnter={() => setActiveIdx(i)}
                  onMouseLeave={() => setActiveIdx((prev) => (prev === i ? null : prev))}
                  onFocus={() => setActiveIdx(i)}
                  onClick={() => setActiveIdx(i)}
                  className="cursor-pointer outline-none"
                >
                  <title>{labelText}</title>
                </rect>
              );
            })}
          </svg>
        </div>
      </div>
      {data.length > 0 && (
        <div className="mt-1 flex justify-between pl-10 font-mono text-[10px] text-[#6B645C]">
          <span>{data[0].label}</span>
          {midIdx > 0 && <span>{data[midIdx].label}</span>}
          {data.length > 1 && <span>{data[data.length - 1].label}</span>}
        </div>
      )}
      <table className="sr-only">
        <caption>Cost breakdown</caption>
        <thead>
          <tr>
            <th scope="col">Period</th>
            <th scope="col">Cost (USD)</th>
            <th scope="col">Cost (INR)</th>
          </tr>
        </thead>
        <tbody>
          {data.map((d) => (
            <tr key={d.label}>
              <td>{d.label}</td>
              <td>{usd(d.value, 4)}</td>
              <td>{inr(d.value * USD_TO_INR_RATE, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-[#E6DFD5] bg-white shadow-2xs">
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr className="border-b border-[#E6DFD5] bg-[#FBF9F6] text-xs font-medium text-[#6B645C]">
            {head.map((h, idx) => (
              <th key={h || `col-${idx}`} scope="col" className="px-4 py-3">
                {h || <span className="sr-only">Actions</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-[#EFEAE2]">{children}</tbody>
      </table>
    </div>
  );
}

export function errMsg(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}
