"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";
import { WHATSAPP_COMING_SOON } from "@/lib/features";

const SCENARIOS = [
  { biz: "Dental clinic", ask: "Teeth cleaning ka rate kya hai?", item: "Scaling & polishing", price: "₹1,200", slot: "Tomorrow · 5:00 PM" },
  { biz: "Salon", ask: "Haircut + beard trim price?", item: "Haircut + beard trim", price: "₹600", slot: "Saturday · 11:00 AM" },
  { biz: "Coaching class", ask: "Batch timings kya hain?", item: "Demo class", price: "Free", slot: "Sunday · 10:00 AM" },
];

const STEPS = 4; // 1 enquiry, 2 rate card lookup, 3 reply, 4 booked

export default function BookingCard() {
  const reduce = useReducedMotion();
  const [n, setN] = useState(0);
  const [step, setStep] = useState(reduce ? STEPS : 1);
  const [paused, setPaused] = useState(false);
  const s = SCENARIOS[n];

  useEffect(() => {
    if (reduce || paused) return;
    const t = setTimeout(
      () => {
        if (step >= STEPS) {
          setN((v) => (v + 1) % SCENARIOS.length);
          setStep(1);
        } else setStep(step + 1);
      },
      step >= STEPS ? 3800 : 1300,
    );
    return () => clearTimeout(t);
  }, [step, reduce, paused]);

  const fade = { initial: reduce ? false : { opacity: 0, y: 14 }, animate: { opacity: 1, y: 0 } } as const;

  return (
    <div className="w-full rounded-3xl bg-white p-5 shadow-[0_30px_70px_-30px_rgba(27,67,50,0.5)] ring-1 ring-[#E2D9CE] sm:p-6">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2.5 w-2.5 shrink-0">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#40916C] opacity-60 motion-reduce:animate-none" />
            <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-[#1B4332]" />
          </span>
          <p className="text-xs font-semibold uppercase tracking-wider text-[#1B4332]">
            {WHATSAPP_COMING_SOON ? "Live on web & booking link" : "Live on WhatsApp"}
          </p>
        </div>
        <AnimatePresence mode="wait">
          <motion.span key={s.biz} initial={reduce ? false : { opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="shrink-0 rounded-full bg-[#F3EEE6] px-3 py-1 text-xs font-semibold text-[#3D3832]">
            {s.biz}
          </motion.span>
        </AnimatePresence>
      </div>

      <div className="mt-5 min-h-[17rem] space-y-3">
        <AnimatePresence initial={false} mode="popLayout">
          {step >= 1 && (
            <motion.div key={`${n}-ask`} {...fade} className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-[#DCF8C6] px-4 py-2.5 text-sm text-[#1F1C18]">
              {s.ask}
            </motion.div>
          )}
          {step >= 2 && (
            <motion.div key={`${n}-look`} {...fade} className="rounded-2xl border border-dashed border-[#CFC5B8] px-4 py-3">
              <div className="flex items-center justify-between text-xs font-medium text-[#6B645C]">
                <span>Checking your rate card…</span>
                <span className="text-[#1B4332]">{step >= 3 ? "✓ verified" : ""}</span>
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-[#EFE8DD]">
                <motion.div
                  key={`${n}-bar`}
                  className="h-full rounded-full bg-[#40916C]"
                  initial={reduce ? false : { width: "0%" }}
                  animate={{ width: "100%" }}
                  transition={{ duration: 1.1, ease: "easeOut" }}
                />
              </div>
            </motion.div>
          )}
          {step >= 3 && (
            <motion.div key={`${n}-reply`} {...fade} className="w-fit max-w-[88%] rounded-2xl rounded-bl-md bg-[#F3EEE6] px-4 py-2.5 text-sm text-[#1F1C18]">
              <span className="font-semibold">{s.item}</span> is <span className="font-semibold text-[#1B4332]">{s.price}</span>. {s.slot} is open. Book karu?
            </motion.div>
          )}
          {step >= 4 && (
            <motion.div key={`${n}-ok`} initial={reduce ? false : { opacity: 0, scale: 0.92 }} animate={{ opacity: 1, scale: 1 }} className="flex items-center gap-3 rounded-2xl bg-[#1B4332] px-4 py-3 text-white">
              <svg viewBox="0 0 24 24" className="h-6 w-6 shrink-0" fill="none" stroke="#B7E4C7" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <circle cx="12" cy="12" r="10" opacity="0.4" />
                <motion.path d="M7 12.5l3.2 3.2L17 9" initial={reduce ? false : { pathLength: 0 }} animate={{ pathLength: 1 }} transition={{ duration: 0.5, delay: 0.15 }} />
              </svg>
              <div>
                <p className="text-sm font-semibold leading-tight">Booking confirmed</p>
                <p className="text-xs text-[#B7E4C7]">{s.slot}</p>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-[#EFE8DD] pt-3 text-xs text-[#6B645C]">
        <span>
          {step >= 3 ? "Replied in 4 sec" : step === 2 ? "Checking rate card…" : "Customer enquiry"}
        </span>
        <div className="flex items-center gap-2">
          {!reduce && (
            <button
              type="button"
              onClick={() => setPaused((p) => !p)}
              aria-pressed={paused}
              className="rounded-full border border-[#E2D9CE] px-2.5 py-0.5 text-[11px] font-medium text-[#3D3832] hover:bg-[#F3EEE6]"
            >
              {paused ? "Play" : "Pause"}
            </button>
          )}
          <div className="flex gap-1.5" role="group" aria-label="Sample business scenarios">
            {SCENARIOS.map((sc, k) => (
              <button
                key={sc.biz}
                type="button"
                aria-label={`Show ${sc.biz} example`}
                aria-current={k === n ? "true" : undefined}
                onClick={() => {
                  setN(k);
                  setStep(STEPS);
                }}
                className={`h-2 rounded-full transition-all ${k === n ? "w-5 bg-[#1B4332]" : "w-2 bg-[#D8CFC2] hover:bg-[#B8AEA0]"}`}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
