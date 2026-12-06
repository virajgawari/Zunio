"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import { useEffect, useState } from "react";
import PhoneDemo from "./PhoneDemo";

const TYPES = ["clinic", "salon", "coaching class", "spa", "studio"];

export default function Hero() {
  const reduce = useReducedMotion();
  const [i, setI] = useState(0);
  useEffect(() => {
    if (reduce) return;
    const t = setInterval(() => setI((n) => (n + 1) % TYPES.length), 2400);
    return () => clearInterval(t);
  }, [reduce]);

  const words = "Your AI receptionist for your".split(" ");

  return (
    <section className="relative overflow-hidden">
      <div aria-hidden="true" className="blob-drift pointer-events-none absolute -left-24 -top-24 h-64 w-64 sm:h-96 sm:w-96 rounded-full bg-[#74C69D]/35 blur-3xl" />
      <div aria-hidden="true" className="blob-drift-b pointer-events-none absolute -right-20 top-40 h-52 w-52 sm:h-80 sm:w-80 rounded-full bg-[#C25934]/20 blur-3xl" />
      <div className="relative mx-auto grid max-w-6xl items-center gap-8 px-5 py-8 sm:px-8 sm:py-14 lg:grid-cols-2 lg:gap-12 lg:py-24">
        <div>
          <motion.p
            initial={reduce ? false : { opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="text-xs font-semibold uppercase tracking-wider text-[#C25934]"
          >
            WhatsApp front desk, always on
          </motion.p>
          <h1 className="font-display mt-3 text-[2rem] font-semibold leading-[1.12] tracking-tight text-[#1F1C18] sm:text-5xl">
            {words.map((w, k) => (
              <motion.span
                key={k}
                className="mr-[0.25em] inline-block"
                initial={reduce ? false : { opacity: 0, y: 18 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.08 * k, duration: 0.5 }}
              >
                {w}
              </motion.span>
            ))}
            <span className="relative block min-w-[5ch] sm:inline-block text-[#1B4332]">
              <AnimatePresence mode="wait">
                <motion.span
                  key={TYPES[i]}
                  className="inline-block"
                  initial={reduce ? false : { opacity: 0, y: 14 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -14 }}
                  transition={{ duration: 0.3 }}
                >
                  {TYPES[i]}
                </motion.span>
              </AnimatePresence>
            </span>
          </h1>
          <motion.p
            initial={reduce ? false : { opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.7 }}
            className="mt-5 max-w-lg text-base leading-relaxed text-[#6B645C]"
          >
            Replies in seconds in English, Hindi, Marathi and Hinglish. Quotes only prices from your
            own rate card, and books open slots 24/7.
          </motion.p>
          <motion.div
            initial={reduce ? false : { opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.9 }}
            className="mt-6 flex flex-wrap gap-3 sm:mt-8"
          >
            <motion.div whileHover={reduce ? undefined : { scale: 1.04 }} whileTap={{ scale: 0.97 }}>
              <Link href="/onboarding" className="inline-flex rounded-full bg-[#1B4332] px-6 py-3 text-sm font-semibold text-white shadow-[0_12px_28px_-14px_rgba(27,67,50,0.8)] hover:bg-[#143326]">
                Start free setup &rarr;
              </Link>
            </motion.div>
            <motion.div whileHover={reduce ? undefined : { scale: 1.04 }} whileTap={{ scale: 0.97 }}>
              <Link href="/login" className="inline-flex rounded-full border border-[#E2D9CE] bg-white px-6 py-3 text-sm font-semibold text-[#3D3832] hover:bg-[#F3EEE6]">
                Log in
              </Link>
            </motion.div>
          </motion.div>
        </div>
        <motion.div
          initial={reduce ? false : { opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3, duration: 0.7 }}
        >
          <PhoneDemo />
        </motion.div>
      </div>
    </section>
  );
}
