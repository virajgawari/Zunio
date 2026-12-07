"use client";

import { motion, useReducedMotion, useScroll, useSpring } from "motion/react";
import { useRef } from "react";

const STEPS = [
  { t: "Add your rate card & hours", d: "Paste or upload once. Every price the AI quotes comes from here." },
  { t: "Share your booking link", d: "Put the QR at the counter and the link in your Instagram bio." },
  { t: "Wake up to confirmed visits", d: "Customers get instant answers; you approve edge cases from the inbox." },
];

export default function HowItWorks() {
  const reduce = useReducedMotion();
  const ref = useRef<HTMLDivElement>(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start 80%", "end 60%"] });
  const scaleY = useSpring(scrollYProgress, { stiffness: 90, damping: 20 });

  return (
    <section id="how-it-works" className="mx-auto max-w-5xl overflow-x-clip px-5 py-12 sm:px-8 sm:py-20">
      <h2 className="font-display text-3xl font-semibold text-[#1F1C18]">How it works</h2>
      <div ref={ref} className="relative mt-10 pl-10">
        <div className="absolute bottom-2 left-3 top-2 w-0.5 bg-[#E2D9CE]" />
        <motion.div
          className="absolute bottom-2 left-3 top-2 w-0.5 origin-top bg-[#1B4332]"
          style={{ scaleY: reduce ? 1 : scaleY }}
        />
        <ol className="space-y-10">
          {STEPS.map((s, i) => (
            <motion.li
              key={s.t}
              initial={reduce ? false : { opacity: 0, x: 24 }}
              whileInView={{ opacity: 1, x: 0 }}
              viewport={{ once: true, amount: "some" }}
              className="relative card-elevated rounded-2xl p-5"
            >
              <span className="absolute -left-10 top-5 flex h-7 w-7 items-center justify-center rounded-full bg-[#1B4332] text-xs font-semibold text-white">
                {i + 1}
              </span>
              <h3 className="text-sm font-semibold text-[#1F1C18]">{s.t}</h3>
              <p className="mt-1 text-xs leading-relaxed text-[#6B645C]">{s.d}</p>
            </motion.li>
          ))}
        </ol>
      </div>
    </section>
  );
}
