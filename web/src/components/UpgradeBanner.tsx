"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ADDON } from "@/lib/plans";

const WARN_AT = 0.8;

function nextMonthLabel(locale: string, timeZone?: string): string {
  const now = new Date();
  const first = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 1));
  try {
    return first.toLocaleDateString(locale, {
      day: "numeric",
      month: "short",
      timeZone: timeZone || "UTC",
    });
  } catch {
    return first.toLocaleDateString(locale, {
      day: "numeric",
      month: "short",
      timeZone: "UTC",
    });
  }
}

/** AI-reply allowance nudge: warns at 80%, switches to a "paused" notice at the limit. */
export function UpgradeBanner({
  used,
  limit,
  tenantId,
  addonReplies = ADDON.replies,
  currency = "INR",
  timezone,
}: {
  used: number;
  limit: number | null | undefined;
  tenantId: string;
  addonReplies?: number;
  currency?: "INR" | "USD";
  timezone?: string;
}) {
  const key = `reply-banner-dismissed:${tenantId}`;
  const [dismissed, setDismissed] = useState(false);
  const [filled, setFilled] = useState(0);

  const locale = currency === "USD" ? "en-US" : "en-IN";
  const addonPrice = currency === "USD" ? ADDON.usd : ADDON.inr;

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
      data-testid="reply-limit-banner"
      role="status"
      className={`flex flex-col gap-3 border-t px-5 py-4 sm:flex-row sm:items-center sm:justify-between ${
        atLimit ? "border-[#E9C9BB] bg-[#FDF1EB]" : "border-[#EFEAE2] bg-[#FBF8F1]"
      }`}
    >
      <div className="min-w-0 flex-1">
        <p className={`text-sm font-semibold ${atLimit ? "text-[#9A3F1F]" : "text-[#1F1C18]"}`}>
          {atLimit
            ? `AI replies paused until ${nextMonthLabel(locale, timezone)}`
            : `${used.toLocaleString(locale)}/${(limit as number).toLocaleString(locale)} AI replies used this month`}
        </p>
        <p className="mt-0.5 text-xs text-[#6B645C]">
          {atLimit
            ? "Customers are being asked to contact you directly. Add more replies or upgrade to resume the assistant now."
            : `Add ${addonReplies.toLocaleString(locale)} more replies for ${addonPrice}, or upgrade for a bigger monthly allowance.`}
        </p>
        <div
          className="mt-2 h-1.5 w-full max-w-sm overflow-hidden rounded-full bg-[#E8E2D8]"
          role="progressbar"
          aria-label="Monthly AI reply usage"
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
          className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[#143225]"
        >
          Add replies or upgrade
        </Link>
        {!atLimit && (
          <button
            type="button"
            onClick={() => {
              sessionStorage.setItem(key, "1");
              setDismissed(true);
            }}
            className="min-h-10 rounded-full px-3 py-2 text-sm text-[#6B645C] hover:bg-[#EFEAE2]"
          >
            Dismiss
          </button>
        )}
      </div>
    </div>
  );
}
