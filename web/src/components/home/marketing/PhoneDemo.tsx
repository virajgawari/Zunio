"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";

type Msg = { from: "customer" | "bot"; text: string };
type Script = { key: string; label: string; msgs: Msg[]; confirm: string };

const SCRIPTS: Script[] = [
  {
    key: "clinic",
    label: "Clinic",
    msgs: [
      { from: "customer", text: "Teeth cleaning ka rate kya hai?" },
      { from: "bot", text: "Scaling & polishing is ₹1,200 (from your rate card). Kal 5 PM ka slot khaali hai." },
      { from: "customer", text: "Book kar do" },
    ],
    confirm: "Booking confirmed · Tomorrow 5:00 PM",
  },
  {
    key: "salon",
    label: "Salon",
    msgs: [
      { from: "customer", text: "Haircut + beard trim price?" },
      { from: "bot", text: "Haircut ₹400 + beard trim ₹200 = ₹600. Saturday 11 AM works?" },
      { from: "customer", text: "Yes please" },
    ],
    confirm: "Booking confirmed · Sat 11:00 AM",
  },
  {
    key: "class",
    label: "Coaching",
    msgs: [
      { from: "customer", text: "Batch timings kya hain?" },
      { from: "bot", text: "Weekday batch 6–8 PM, weekend 10 AM–12 PM. Demo class book karu?" },
      { from: "customer", text: "Haan, Sunday" },
    ],
    confirm: "Demo booked · Sun 10:00 AM",
  },
];

export default function PhoneDemo() {
  const reduce = useReducedMotion();
  const [active, setActive] = useState(0);
  const [step, setStep] = useState(0); // number of items shown (msgs + confirm)
  const script = SCRIPTS[active];
  const total = script.msgs.length + 1;

  useEffect(() => {
    if (reduce) {
      setStep(total);
      return;
    }
    let i = 1;
    setStep(1);
    let t: ReturnType<typeof setTimeout>;
    const tick = () => {
      i = i >= total ? 1 : i + 1;
      setStep(i);
      t = setTimeout(tick, i >= total ? 4500 : 1600);
    };
    t = setTimeout(tick, 1600);
    return () => clearTimeout(t);
  }, [active, total, reduce]);

  const typing = !reduce && step < total && step > 0 && script.msgs[step - 1]?.from === "customer";

  return (
    <div className="mx-auto w-full max-w-[270px] sm:max-w-[300px]">
      <div className="mb-3 flex justify-center gap-1.5" role="tablist" aria-label="Business type">
        {SCRIPTS.map((s, i) => (
          <button
            key={s.key}
            role="tab"
            aria-selected={i === active}
            onClick={() => setActive(i)}
            className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
              i === active ? "bg-[#1B4332] text-white" : "bg-white/70 text-[#3D3832] hover:bg-white"
            }`}
          >
            {s.label}
          </button>
        ))}
      </div>
      <div className="rounded-3xl bg-white p-1 shadow-[0_20px_40px_-24px_rgba(27,67,50,0.4)] ring-1 ring-[#E2D9CE] sm:rounded-[2.2rem] sm:bg-[#1F1C18] sm:p-2.5 sm:shadow-[0_30px_60px_-25px_rgba(27,67,50,0.55)] sm:ring-0">
        <div className="flex h-[330px] flex-col sm:h-[440px] overflow-hidden rounded-[1.25rem] bg-[#ECE5DD] sm:rounded-[1.8rem]">
          <div className="flex items-center gap-2 bg-[#1B4332] px-4 py-3 text-white">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-white/20 text-xs font-semibold">
              AI
            </span>
            <div>
              <p className="text-xs font-semibold leading-none">Front Desk</p>
              <p className="mt-0.5 text-[10px] text-[#B7E4C7]">online · replies in seconds</p>
            </div>
          </div>
          <div className="flex flex-1 flex-col justify-end gap-2 p-3" aria-live="polite">
            <AnimatePresence initial={false}>
              {script.msgs.slice(0, Math.min(step, script.msgs.length)).map((m, i) => (
                <motion.div
                  key={`${script.key}-${i}`}
                  initial={reduce ? false : { opacity: 0, y: 12, scale: 0.96 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  className={`max-w-[85%] rounded-2xl px-3 py-2 text-xs leading-snug text-[#1F1C18] shadow-xs ${
                    m.from === "customer" ? "self-end bg-[#DCF8C6]" : "self-start bg-white"
                  }`}
                >
                  {m.text}
                </motion.div>
              ))}
              {typing && (
                <motion.div
                  key="typing"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  exit={{ opacity: 0 }}
                  className="flex gap-1 self-start rounded-2xl bg-white px-3 py-2.5"
                  aria-hidden="true"
                >
                  {[0, 1, 2].map((d) => (
                    <motion.span
                      key={d}
                      className="h-1.5 w-1.5 rounded-full bg-[#9A9288]"
                      animate={{ y: [0, -3, 0] }}
                      transition={{ repeat: Infinity, duration: 0.8, delay: d * 0.15 }}
                    />
                  ))}
                </motion.div>
              )}
              {step >= total && (
                <motion.div
                  key={`${script.key}-ok`}
                  initial={reduce ? false : { opacity: 0, scale: 0.9 }}
                  animate={{ opacity: 1, scale: 1 }}
                  className="self-start rounded-2xl border border-[#74C69D] bg-[#E8F3EC] px-3 py-2 text-xs font-semibold text-[#1B4332]"
                >
                  ✓ {script.confirm}
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
}
