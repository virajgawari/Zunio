"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import Link from "next/link";
import { useEffect, useState } from "react";

/** Mobile-only bottom CTA that appears once the hero is scrolled past and hides near the footer/final CTA. */
export default function StickyCta() {
  const reduce = useReducedMotion();
  const [pastHero, setPastHero] = useState(false);
  const [endVisible, setEndVisible] = useState(false);

  useEffect(() => {
    const onScroll = () => setPastHero(window.scrollY > window.innerHeight * 0.8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const targets = [
      document.getElementById("final-cta"),
      document.querySelector("footer"),
    ].filter((el): el is HTMLElement => el !== null);
    if (!targets.length) return;

    const visible = new Set<Element>();
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target);
          else visible.delete(entry.target);
        }
        setEndVisible(visible.size > 0);
      },
      { threshold: 0.05 },
    );
    for (const t of targets) io.observe(t);
    return () => io.disconnect();
  }, []);

  const show = pastHero && !endVisible;

  return (
    <AnimatePresence>
      {show && (
        <motion.div
          initial={reduce ? false : { y: 80, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={reduce ? undefined : { y: 80, opacity: 0 }}
          className="fixed inset-x-3 bottom-3 z-50 sm:hidden"
        >
          <Link href="/onboarding" className="flex min-h-11 items-center justify-center rounded-full bg-[#1B4332] px-6 py-3 text-sm font-semibold text-white shadow-[0_16px_32px_-12px_rgba(27,67,50,0.7)]">
            Start 7-day trial &rarr;
          </Link>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
