"use client";

import { motion, useMotionTemplate, useMotionValue, useReducedMotion } from "motion/react";
import { GCAL_COMING_SOON, WHATSAPP_COMING_SOON } from "@/lib/features";

const FEATURES = [
  { i: "✓", t: "Verified prices only", d: "Quotes are checked against your rate card; discount requests go to you." },
  { i: "अ", t: "Local language fluent", d: "English, Hindi, Marathi and Hinglish, no setup." },
  { i: "◷", t: "After-hours bookings", d: "Late-night enquiries turn into confirmed slots." },
  { i: "↻", t: "Automatic follow-ups", d: "Nudges customers who go quiet, so fewer leads slip away." },
  {
    i: "☰",
    t: "Owner digest",
    d: WHATSAPP_COMING_SOON
      ? "A daily owner summary and a weekly bookings report (Growth and above)."
      : "A daily WhatsApp summary and a weekly bookings report (Growth and above).",
  },
  {
    i: "▦",
    t: "Calendar sync",
    d: GCAL_COMING_SOON
      ? "Google Calendar sync is coming soon."
      : "Two-way Google Calendar sync keeps your availability up to date.",
  },
];

function Card({ f, idx }: { f: (typeof FEATURES)[number]; idx: number }) {
  const reduce = useReducedMotion();
  const x = useMotionValue(-200);
  const y = useMotionValue(-200);
  const bg = useMotionTemplate`radial-gradient(180px circle at ${x}px ${y}px, rgba(116,198,157,0.28), transparent 70%)`;
  return (
    <motion.div
      initial={reduce ? false : { opacity: 0, y: 24 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: "some" }}
      transition={{ delay: (idx % 3) * 0.08 }}
      whileHover={reduce ? undefined : { y: -4 }}
      onMouseMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        x.set(e.clientX - r.left);
        y.set(e.clientY - r.top);
      }}
      className="card-elevated relative overflow-hidden rounded-2xl p-5"
    >
      {!reduce && <motion.div aria-hidden="true" className="pointer-events-none absolute inset-0" style={{ background: bg }} />}
      <span className="relative inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#E8F3EC] text-xs font-semibold text-[#1B4332]">
        {f.i}
      </span>
      <h3 className="relative mt-3 text-sm font-semibold text-[#1F1C18]">{f.t}</h3>
      <p className="relative mt-1 text-xs leading-relaxed text-[#6B645C]">{f.d}</p>
    </motion.div>
  );
}

export default function FeatureGrid() {
  return (
    <section id="features" className="mx-auto max-w-[88rem] px-5 py-10 sm:px-8 sm:py-16">
      <div className="flex items-baseline justify-between gap-4">
        <h2 className="font-display text-3xl font-semibold text-[#1F1C18]">Built for the front desk</h2>
        <span className="text-xs font-medium text-[#6B645C] sm:hidden">Swipe &rarr;</span>
      </div>
      <div className="-mx-5 mt-8 flex snap-x snap-mandatory gap-4 overflow-x-auto px-5 pb-4 sm:mx-0 sm:grid sm:grid-cols-2 sm:overflow-visible sm:px-0 lg:grid-cols-3 [&>*]:w-[78%] [&>*]:shrink-0 [&>*]:snap-center sm:[&>*]:w-auto">
        {FEATURES.map((f, i) => (
          <Card key={f.t} f={f} idx={i} />
        ))}
      </div>
    </section>
  );
}
