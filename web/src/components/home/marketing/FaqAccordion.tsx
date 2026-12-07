"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useState } from "react";

const FAQS = [
  { q: "Will it make up prices?", a: "No. It only quotes prices from the rate card you upload; anything else goes to you." },
  { q: "Which languages does it reply in?", a: "English, Hindi, Marathi and Hinglish, matching the customer." },
  { q: "Do I stay in control?", a: "Yes. Use draft mode to approve or edit replies, and step in any time from the inbox." },
  { q: "How long does setup take?", a: "Most businesses finish in a few minutes: add hours and prices, then share the booking link." },
];

export default function FaqAccordion() {
  const reduce = useReducedMotion();
  const [open, setOpen] = useState<number | null>(0);
  return (
    <section id="faq" className="mx-auto max-w-3xl px-5 py-10 sm:px-8 sm:py-16">
      <h2 className="font-display text-3xl font-semibold text-[#1F1C18]">Questions</h2>
      <div className="mt-6 divide-y divide-[#EFEAE2] rounded-2xl card-elevated">
        {FAQS.map((f, i) => {
          const isOpen = open === i;
          return (
            <div key={f.q}>
              <button
                type="button"
                id={`faq-trigger-${i}`}
                aria-controls={`faq-panel-${i}`}
                onClick={() => setOpen(isOpen ? null : i)}
                aria-expanded={isOpen}
                className="flex min-h-12 w-full items-center justify-between px-5 py-4 text-left text-sm font-semibold text-[#1F1C18]"
              >
                {f.q}
                <motion.span
                  aria-hidden="true"
                  animate={reduce ? undefined : { rotate: isOpen ? 45 : 0 }}
                  className={`text-lg text-[#1B4332] ${reduce && isOpen ? "rotate-45" : ""}`}
                >
                  +
                </motion.span>
              </button>
              <AnimatePresence initial={false}>
                {isOpen && (
                  <motion.div
                    id={`faq-panel-${i}`}
                    role="region"
                    aria-labelledby={`faq-trigger-${i}`}
                    initial={reduce ? false : { height: 0, opacity: 0 }}
                    animate={reduce ? { opacity: 1 } : { height: "auto", opacity: 1 }}
                    exit={reduce ? { opacity: 0 } : { height: 0, opacity: 0 }}
                    className="overflow-hidden"
                  >
                    <p className="px-5 pb-4 text-xs leading-relaxed text-[#6B645C]">{f.a}</p>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
          );
        })}
      </div>
    </section>
  );
}
