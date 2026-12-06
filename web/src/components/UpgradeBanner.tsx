"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

const WARN_AT = 0.8;

function nextMonthLabel(): string {
  const now = new Date();
  const first = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
  return first.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
}

/** Starter follow-up allowance nudge: warns at 80%, switches to a "paused" notice at the limit. */
export function UpgradeBanner({
  used,
  limit,
  tenantId,
}: {
  used: number;
  limit: number | null | undefined;
  tenantId: string;
}) {
  const key = `followup-banner-dismissed:${tenantId}`;
  const [dismissed, setDismissed] = useState(false);
  const [filled, setFilled] = useState(0);

  const hasLimit = typeof limit === "number" && limit > 0;
  const ratio = hasLimit ? Math.min(used / (limit as number), 1) : 0;
  const atLimit = hasLimit && used >= (limit as number);

  useEffect(() => {
    setDismissed(sessionStorage.getItem(key) === "1");
  }, [key]);

  useEffect(() => {
    const id = requestAnimationFrame(() => setFilled(ratio));
    return () => cancelAnimationFrame(id);
  }, [ratio]);

  if (!hasLimit || ratio < WARN_AT || (dismissed && !atLimit)) return null;

  return (
    <div
      data-testid="followup-limit-banner"
      role="status"
      className={`flex flex-col gap-3 border-t px-5 py-4 sm:flex-row sm:items-center sm:justify-between ${
        atLimit ? "border-[#E9C9BB] bg-[#FDF1EB]" : "border-[#EFEAE2] bg-[#FBF8F1]"
      }`}
    >
      <div className="min-w-0 flex-1">
        <p className={`text-sm font-semibold ${atLimit ? "text-[#9A3F1F]" : "text-[#1F1C18]"}`}>
          {atLimit
            ? `Follow-ups paused until ${nextMonthLabel()}`
            : `${used}/${limit} follow-ups used this month`}
        </p>
        <p className="mt-0.5 text-xs text-[#7A7268]">
          {atLimit
            ? `You've used all ${limit} automatic follow-ups on Starter. Customers who go quiet won't be nudged until the month resets — upgrade to Pro for unlimited follow-ups.`
            : "Starter includes a monthly follow-up allowance. Pro removes the cap."}
        </p>
        <div
          className="mt-2 h-1.5 w-full max-w-sm overflow-hidden rounded-full bg-[#E8E2D8]"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={limit as number}
          aria-valuenow={Math.min(used, limit as number)}
        >
          <div
            className={`h-full rounded-full transition-[width] duration-700 ease-out motion-reduce:transition-none ${
              atLimit ? "bg-[#C25934]" : "bg-[#1B4332]"
            }`}
            style={{ width: `${Math.round(filled * 100)}%` }}
          />
        </div>
      </div>
      <div className="flex items-center gap-2">
        <Link
          href="/pricing"
          className="rounded-lg bg-[#1B4332] px-3.5 py-2 text-sm font-semibold text-white transition hover:bg-[#143225]"
        >
          Upgrade to Pro
        </Link>
        {!atLimit && (
          <button
            type="button"
            onClick={() => {
              sessionStorage.setItem(key, "1");
              setDismissed(true);
            }}
            className="rounded-lg px-2.5 py-2 text-sm text-[#7A7268] hover:bg-[#EFEAE2]"
          >
            Dismiss
          </button>
        )}
      </div>
    </div>
  );
}
