"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useEffect, useState } from "react";

/** Mobile-only bottom CTA that appears once the hero is scrolled past. */
export default function StickyCta() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const on = () => setShow(window.scrollY > window.innerHeight * 0.8);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, []);
  return (
    <AnimatePresence>
      {show && (
        <motion.div
          initial={{ y: 80, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={{ y: 80, opacity: 0 }}
          className="fixed inset-x-3 bottom-3 z-50 sm:hidden"
        >
          <Link href="/onboarding" className="flex items-center justify-center rounded-full bg-[#1B4332] px-6 py-3.5 text-sm font-semibold text-white shadow-[0_16px_32px_-12px_rgba(27,67,50,0.7)]">
            Start free setup &rarr;
          </Link>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
