"use client";

import { motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import { useState } from "react";
import { PLANS } from "@/lib/plans";

export default function PricingPreview() {
  const reduce = useReducedMotion();
  const [cur, setCur] = useState<"inr" | "usd">("inr");
  return (
    <section id="pricing" className="mx-auto max-w-5xl px-5 py-10 sm:px-8 sm:py-16">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="font-display text-3xl font-semibold text-[#1F1C18]">Simple pricing</h2>
        <div className="inline-flex rounded-full bg-[#EFEAE2] p-1" role="group" aria-label="Currency">
          {(["inr", "usd"] as const).map((c) => (
            <button
              key={c}
              type="button"
              onClick={() => setCur(c)}
              aria-pressed={cur === c}
              className={`min-h-10 rounded-full px-4 py-1 text-xs font-semibold ${cur === c ? "bg-[#1B4332] text-white" : "text-[#3D3832]"}`}
            >
              {c.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
      <div className="mt-8 grid gap-5 md:grid-cols-3">
        {PLANS.map((p) => (
          <motion.div
            key={p.tier}
            layout={!reduce}
            whileHover={reduce ? undefined : { y: -4 }}
            className={`card-elevated rounded-2xl p-6 ${p.popular ? "ring-2 ring-[#1B4332]" : ""}`}
          >
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-[#1F1C18]">{p.name}</h3>
              {p.popular && (
                <span className="shrink-0 rounded-full bg-[#1B4332] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                  Most popular
                </span>
              )}
            </div>
            <p className="font-display mt-2 text-3xl font-semibold text-[#1B4332]">
              {cur === "inr" ? p.inr : p.usd}
              <span className="text-sm font-normal text-[#6B645C]"> / month</span>
            </p>
            <ul className="mt-4 space-y-1.5 text-xs text-[#6B645C]">
              {p.points.map((pt) => (
                <li key={pt}>✓ {pt}</li>
              ))}
            </ul>
          </motion.div>
        ))}
      </div>
      <Link href="/pricing" className="mt-6 inline-flex min-h-10 items-center text-sm font-semibold text-[#1B4332] hover:underline">
        Compare all features &rarr;
      </Link>
    </section>
  );
}
