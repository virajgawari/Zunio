"use client";

import type { ReactNode } from "react";

export const usd = (n: number, digits = 2) => `$${n.toFixed(digits)}`;
export const num = (n: number) => n.toLocaleString("en-IN");
export const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "—");

export function Stat({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "bad" | "good" }) {
  const color = tone === "bad" ? "text-[#B91C1C]" : tone === "good" ? "text-[#059669]" : "text-[#111827]";
  return (
    <div className="rounded-lg border border-[#E5E7EB] bg-white px-4 py-3.5 shadow-2xs">
      <dt className="text-xs font-medium text-[#6B7280]">{label}</dt>
      <dd className={`mt-1 text-2xl font-semibold tabular ${color}`}>{value}</dd>
      {sub ? <p className="mt-0.5 text-[11px] text-[#6B7280]">{sub}</p> : null}
    </div>
  );
}

export function ErrorBox({ message }: { message: string }) {
  return (
    <div role="alert" className="rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-3 text-sm text-[#B91C1C]">
      {message}
    </div>
  );
}

export function Badge({ children, tone }: { children: ReactNode; tone: "green" | "blue" | "amber" | "red" | "gray" }) {
  const t = {
    green: "bg-[#ECFDF5] text-[#059669] ring-[#A7F3D0]",
    blue: "bg-[#EFF6FF] text-[#1D4ED8] ring-[#BFDBFE]",
    amber: "bg-[#FFFBEB] text-[#B45309] ring-[#FDE68A]",
    red: "bg-[#FEF2F2] text-[#B91C1C] ring-[#FECACA]",
    gray: "bg-[#F3F4F6] text-[#6B7280] ring-[#E5E7EB]",
  }[tone];
  return <span className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium uppercase ring-1 ring-inset ${t}`}>{children}</span>;
}

export function statusTone(s: string): "green" | "blue" | "amber" | "red" | "gray" {
  return s === "active" ? "green" : s === "trial" ? "blue" : s === "past_due" ? "amber" : s === "suspended" ? "red" : "gray";
}

/** Hand-written SVG bar chart (no chart dependency). */
export function BarChart({ data, height = 140 }: { data: { label: string; value: number }[]; height?: number }) {
  const max = Math.max(...data.map((d) => d.value), 0.0001);
  const w = 100 / Math.max(data.length, 1);
  return (
    <svg viewBox={`0 0 100 ${height / 4}`} preserveAspectRatio="none" className="w-full" style={{ height }} role="img" aria-label="Cost per period">
      {data.map((d, i) => {
        const h = (d.value / max) * (height / 4 - 2);
        return (
          <rect key={d.label} x={i * w + w * 0.15} y={height / 4 - h} width={w * 0.7} height={h} fill="#2D6A4F" rx={0.4}>
            <title>{`${d.label}: ${usd(d.value, 4)}`}</title>
          </rect>
        );
      })}
    </svg>
  );
}

export function Table({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-[#E5E7EB] bg-white shadow-2xs">
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr className="border-b border-[#E5E7EB] bg-[#F9FAFB] text-xs font-medium text-[#6B7280]">
            {head.map((h) => (
              <th key={h} className="px-4 py-3">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-[#F3F4F6]">{children}</tbody>
      </table>
    </div>
  );
}

export function errMsg(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}
