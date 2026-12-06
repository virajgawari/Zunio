"use client";

import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

const FAQS = [
  { q: "Will it make up prices?", a: "No. It only quotes prices from the rate card you upload; anything else goes to you." },
  { q: "Which languages does it reply in?", a: "English, Hindi, Marathi and Hinglish, matching the customer." },
  { q: "Do I stay in control?", a: "Yes. Use draft mode to approve or edit replies, and step in any time from the inbox." },
  { q: "How long does setup take?", a: "Most businesses finish in a few minutes: add hours and prices, then share the booking link." },
];

export default function FaqAccordion() {
  const [open, setOpen] = useState<number | null>(0);
  return (
    <section className="mx-auto max-w-3xl px-5 py-10 sm:px-8 sm:py-16">
      <h2 className="font-display text-3xl font-semibold text-[#1F1C18]">Questions</h2>
      <div className="mt-6 divide-y divide-[#EFEAE2] rounded-2xl card-elevated">
        {FAQS.map((f, i) => (
          <div key={f.q}>
            <button
              onClick={() => setOpen(open === i ? null : i)}
              aria-expanded={open === i}
              className="flex w-full items-center justify-between px-5 py-4 text-left text-sm font-semibold text-[#1F1C18]"
            >
              {f.q}
              <motion.span animate={{ rotate: open === i ? 45 : 0 }} className="text-lg text-[#1B4332]">+</motion.span>
            </button>
            <AnimatePresence initial={false}>
              {open === i && (
                <motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  className="overflow-hidden"
                >
                  <p className="px-5 pb-4 text-xs leading-relaxed text-[#6B645C]">{f.a}</p>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        ))}
      </div>
    </section>
  );
}
