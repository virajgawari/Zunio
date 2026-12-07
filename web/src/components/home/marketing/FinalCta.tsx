"use client";

import { motion, useReducedMotion } from "motion/react";
import Link from "next/link";

export default function FinalCta() {
  const reduce = useReducedMotion();
  return (
    <section id="final-cta" className="mx-auto max-w-5xl px-5 pb-20 sm:px-8">
      <motion.div
        initial={reduce ? false : { opacity: 0, y: 24 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: "some" }}
        className="rounded-3xl bg-[#1B4332] px-8 py-12 text-center text-white"
      >
        <h2 className="font-display text-3xl font-semibold">Let your front desk work nights too.</h2>
        <p className="mx-auto mt-3 max-w-md text-sm text-[#D8F3DC]/85">
          Set up in minutes. Add your prices, share your link, and start capturing bookings.
        </p>
        <Link href="/onboarding" className="mt-6 inline-flex min-h-11 items-center rounded-full bg-white px-6 py-3 text-sm font-semibold text-[#1B4332] hover:bg-[#F6F3EE]">
          Start 7-day trial &rarr;
        </Link>
      </motion.div>
    </section>
  );
}
