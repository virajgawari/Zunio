"use client";

import { animate, useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef, useState } from "react";

function CountUp({ to, suffix = "" }: { to: number; suffix?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const inView = useInView(ref, { once: true });
  const reduce = useReducedMotion();
  const [n, setN] = useState(reduce ? to : 0);
  useEffect(() => {
    if (!inView || reduce) return;
    const c = animate(0, to, { duration: 1.4, ease: "easeOut", onUpdate: (v) => setN(Math.round(v)) });
    return () => c.stop();
  }, [inView, to, reduce]);
  return (
    <span ref={ref}>
      {reduce ? to : n}
      {suffix}
    </span>
  );
}

const STATS = [
  { to: 24, suffix: "/7", label: "Replies, even after hours" },
  { to: 3, suffix: " min", label: "Typical setup time" },
  { to: 4, suffix: "", label: "Languages understood" },
  { to: 0, suffix: "", label: "Made-up prices quoted" },
];

export default function StatsBand() {
  return (
    <section className="bg-[#1B4332] text-white">
      <div className="mx-auto grid max-w-[88rem] grid-cols-2 gap-8 px-5 py-8 sm:px-10 sm:py-14 md:grid-cols-4">
        {STATS.map((s) => (
          <div key={s.label}>
            <p className="font-display text-3xl font-semibold sm:text-4xl">
              <CountUp to={s.to} suffix={s.suffix} />
            </p>
            <p className="mt-1 text-xs text-[#D8F3DC]/80">{s.label}</p>
          </div>
        ))}
      </div>
    </section>
  );
}
