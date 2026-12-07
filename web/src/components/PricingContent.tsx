"use client";

import Link from "next/link";
import { useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ADDON, PLANS } from "@/lib/plans";
import { SpringCard } from "@/components/ui/MotionPrimitives";

export function PricingContent() {
  const reduce = useReducedMotion();
  const [cur, setCur] = useState<"inr" | "usd">("inr");

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs font-medium text-[#6B645C]">
          Showing prices in {cur === "inr" ? "Indian Rupees (INR)" : "US Dollars (USD)"}
        </p>
        <div
          className="inline-flex rounded-full bg-[#EFEAE2] p-1"
          role="group"
          aria-label="Currency"
        >
          {(["inr", "usd"] as const).map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCur(c)}
              aria-pressed={cur === c}
              className={`relative min-h-11 rounded-full px-4 py-1.5 text-xs font-semibold transition-colors ${
                cur === c ? "text-white" : "text-[#3D3832] hover:text-[#1F1C18]"
              }`}
            >
              {cur === c && (
                <motion.span
                  layoutId={reduce ? undefined : "pricing-currency-pill"}
                  transition={{ type: "spring", stiffness: 420, damping: 32 }}
                  className="absolute inset-0 rounded-full bg-[#1B4332] shadow-2xs"
                />
              )}
              <span className="relative z-10">{c.toUpperCase()}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        {PLANS.map((p, idx) => (
          <SpringCard
            key={p.tier}
            delay={idx * 0.06}
            data-testid={`pricing-${p.tier}`}
            className={`card-elevated flex flex-col rounded-2xl p-6 ${
              p.popular ? "border-[#1B4332] ring-2 ring-[#1B4332]" : ""
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-[#6B645C]">
                {p.name}
              </p>
              {p.popular && (
                <span className="shrink-0 rounded-full bg-[#1B4332] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                  Most popular
                </span>
              )}
            </div>
            <AnimatePresence mode="wait">
              <motion.p
                key={`${p.tier}-${cur}`}
                initial={reduce ? false : { opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={reduce ? undefined : { opacity: 0, y: -6 }}
                transition={{ duration: 0.16 }}
                className="font-display mt-2 text-3xl font-semibold text-[#1F1C18]"
              >
                {cur === "inr" ? p.inr : p.usd}
                <span className="text-sm font-normal text-[#6B645C]">/month</span>
              </motion.p>
            </AnimatePresence>
            <p className="text-xs text-[#6B645C]">
              or {cur === "inr" ? `${p.usd}/month outside India` : `${p.inr}/month in India`}
            </p>
            <ul className="mt-4 space-y-2">
              {p.points.map((pt) => (
                <li key={pt} className="flex gap-2">
                  <span aria-hidden="true" className="mt-0.5 text-[#1B4332]">
                    ✓
                  </span>
                  <span>{pt}</span>
                </li>
              ))}
            </ul>
            <Link
              href={`/onboarding?plan=${p.tier}`}
              className={`mt-6 inline-flex min-h-11 w-full items-center justify-center rounded-full px-5 py-2.5 text-sm font-semibold transition-colors ${
                p.popular
                  ? "bg-[#1B4332] text-white hover:bg-[#143326]"
                  : "border border-[#E2D9CE] bg-[#FCFBF9] text-[#1F1C18] hover:border-[#1B4332] hover:bg-[#E8F3EC] hover:text-[#1B4332]"
              }`}
            >
              Start trial &rarr;
            </Link>
          </SpringCard>
        ))}
      </div>

      <div
        data-testid="pricing-addon"
        className="rounded-2xl border border-[#E6DFD5] bg-[#FBF8F3] p-5 text-sm"
      >
        <p className="font-semibold text-[#1F1C18]">Need more replies this month?</p>
        <p className="mt-1">
          Add{" "}
          <strong>
            {ADDON.replies.toLocaleString("en-IN")} extra AI replies for{" "}
            {cur === "inr" ? ADDON.inr : ADDON.usd}
          </strong>{" "}
          (or {cur === "inr" ? `${ADDON.usd} outside India` : `${ADDON.inr} in India`}). They last
          until the end of the month. If you ever run out, customers are politely pointed to call
          you, so nobody is left hanging.
        </p>
        <p className="mt-2 text-xs text-[#6B645C]">
          An AI reply is one message our assistant writes to a customer. Messages you type yourself
          are always free.
        </p>
      </div>

      <p data-testid="pricing-coming-soon" className="text-sm text-[#3D3832]">
        <span className="mr-2 rounded-full bg-[#EFEAE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#6B645C]">
          Coming soon
        </span>
        WhatsApp inbox and Google Calendar sync.
      </p>
      <p className="text-xs text-[#6B645C]">
        Prices exclude GST, which is added where applicable. Cancel any time.
      </p>
      <Link
        href="/onboarding"
        className="inline-flex min-h-11 items-center rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#143326]"
      >
        Start your trial &rarr;
      </Link>
    </>
  );
}
