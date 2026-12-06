"use client";

import {
  AnimatePresence,
  type MotionValue,
  motion,
  useMotionTemplate,
  useMotionValue,
  useReducedMotion,
  useSpring,
  useTransform,
} from "motion/react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import PhoneDemo from "./PhoneDemo";

const TYPES = ["clinic", "salon", "coaching class", "spa", "studio"];

const CHIPS = [
  { t: "₹1,200 · verified price", c: "-top-3 right-2 sm:right-auto sm:top-[12%] sm:-left-10", d: 18, delay: 0 },
  { t: "Replied in 4 sec", c: "hidden sm:block sm:right-0 sm:top-[34%] sm:-right-12", d: -26, delay: 0.6 },
  { t: "✓ Booked 9:40 PM", c: "-bottom-3 left-2 sm:bottom-[10%] sm:-left-14", d: 32, delay: 1.2 },
];

function Chip({ chip: c, smx, smy }: { chip: (typeof CHIPS)[number]; smx: MotionValue<number>; smy: MotionValue<number> }) {
  const x = useTransform(smx, [-0.5, 0.5], [-c.d, c.d]);
  const y = useTransform(smy, [-0.5, 0.5], [-c.d, c.d]);
  return (
    <motion.div aria-hidden="true" className={`absolute z-10 ${c.c}`} style={{ x, y }}>
      <motion.div
        animate={{ y: [0, -8, 0] }}
        transition={{ repeat: Infinity, duration: 4, delay: c.delay, ease: "easeInOut" }}
        className="whitespace-nowrap rounded-full border border-white/70 bg-white/85 px-3 py-1.5 text-[11px] font-semibold text-[#1B4332] shadow-[0_10px_24px_-10px_rgba(27,67,50,0.4)] backdrop-blur sm:text-xs"
      >
        {c.t}
      </motion.div>
    </motion.div>
  );
}

export default function Hero() {
  const reduce = useReducedMotion();
  const ref = useRef<HTMLElement>(null);
  const [i, setI] = useState(0);
  useEffect(() => {
    if (reduce) return;
    const t = setInterval(() => setI((n) => (n + 1) % TYPES.length), 2400);
    return () => clearInterval(t);
  }, [reduce]);

  // Mouse position, normalised -0.5..0.5 across hero; px for spotlight.
  const mx = useMotionValue(0);
  const my = useMotionValue(0);
  const px = useMotionValue(-400);
  const py = useMotionValue(-400);
  const smx = useSpring(mx, { stiffness: 90, damping: 18 });
  const smy = useSpring(my, { stiffness: 90, damping: 18 });
  const rotY = useTransform(smx, [-0.5, 0.5], [-9, 9]);
  const rotX = useTransform(smy, [-0.5, 0.5], [7, -7]);
  const blobX = useTransform(smx, [-0.5, 0.5], [-40, 40]);
  const blobY = useTransform(smy, [-0.5, 0.5], [-30, 30]);
  const blobXr = useTransform(blobX, (v) => -v);
  const blobYr = useTransform(blobY, (v) => -v);
  const spot = useMotionTemplate`radial-gradient(420px circle at ${px}px ${py}px, rgba(116,198,157,0.30), transparent 70%)`;

  const onMove = (e: React.PointerEvent) => {
    if (reduce || e.pointerType === "touch") return;
    const r = ref.current!.getBoundingClientRect();
    px.set(e.clientX - r.left);
    py.set(e.clientY - r.top);
    mx.set((e.clientX - r.left) / r.width - 0.5);
    my.set((e.clientY - r.top) / r.height - 0.5);
  };
  const onLeave = () => {
    mx.set(0);
    my.set(0);
    px.set(-400);
    py.set(-400);
  };

  const words = "Your AI receptionist for your".split(" ");

  return (
    <section
      ref={ref}
      onPointerMove={onMove}
      onPointerLeave={onLeave}
      className="relative flex min-h-[calc(100svh-6.5rem)] items-center overflow-hidden"
    >
      <motion.div aria-hidden="true" className="pointer-events-none absolute inset-0" style={{ background: spot }} />
      <motion.div aria-hidden="true" style={{ x: blobX, y: blobY }} className="pointer-events-none absolute -left-24 -top-24 h-72 w-72 sm:h-[30rem] sm:w-[30rem]">
        <div className="blob-drift h-full w-full rounded-full bg-[#74C69D]/35 blur-3xl" />
      </motion.div>
      <motion.div aria-hidden="true" style={{ x: blobXr, y: blobYr }} className="pointer-events-none absolute -right-20 bottom-0 h-60 w-60 sm:h-[26rem] sm:w-[26rem]">
        <div className="blob-drift-b h-full w-full rounded-full bg-[#C25934]/20 blur-3xl" />
      </motion.div>

      <div className="relative mx-auto grid w-full max-w-[88rem] items-center gap-6 px-5 py-8 sm:px-10 lg:grid-cols-[1.1fr_0.9fr] lg:gap-16 lg:py-12">
        <div>
          <motion.p initial={reduce ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="text-xs font-semibold uppercase tracking-wider text-[#C25934]">
            WhatsApp front desk, always on
          </motion.p>
          <h1 className="font-display mt-3 text-[2.15rem] font-semibold leading-[1.1] tracking-tight text-[#1F1C18] sm:text-6xl lg:text-7xl">
            {words.map((w, k) => (
              <motion.span key={k} className="mr-[0.25em] inline-block" initial={reduce ? false : { opacity: 0, y: 24, rotateX: -40 }} animate={{ opacity: 1, y: 0, rotateX: 0 }} transition={{ delay: 0.08 * k, duration: 0.55 }}>
                {w}
              </motion.span>
            ))}
            <span className="relative block min-w-[5ch] text-[#1B4332] sm:inline-block">
              <AnimatePresence mode="wait">
                <motion.span key={TYPES[i]} className="inline-block" initial={reduce ? false : { opacity: 0, y: 16, filter: "blur(6px)" }} animate={{ opacity: 1, y: 0, filter: "blur(0px)" }} exit={{ opacity: 0, y: -16, filter: "blur(6px)" }} transition={{ duration: 0.3 }}>
                  {TYPES[i]}
                </motion.span>
              </AnimatePresence>
            </span>
          </h1>
          <motion.p initial={reduce ? false : { opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.7 }} className="mt-5 max-w-xl text-base leading-relaxed text-[#6B645C] sm:text-lg">
            Replies in seconds in English, Hindi, Marathi and Hinglish. Quotes only prices from your own rate card, and books open slots 24/7.
          </motion.p>
          <motion.div initial={reduce ? false : { opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.9 }} className="mt-7 flex flex-wrap gap-3">
            <motion.div whileHover={reduce ? undefined : { scale: 1.05 }} whileTap={{ scale: 0.96 }}>
              <Link href="/onboarding" className="inline-flex rounded-full bg-[#1B4332] px-7 py-3.5 text-sm font-semibold text-white shadow-[0_12px_28px_-14px_rgba(27,67,50,0.8)] hover:bg-[#143326]">
                Start free setup &rarr;
              </Link>
            </motion.div>
            <motion.div whileHover={reduce ? undefined : { scale: 1.05 }} whileTap={{ scale: 0.96 }}>
              <Link href="/login" className="inline-flex rounded-full border border-[#E2D9CE] bg-white px-7 py-3.5 text-sm font-semibold text-[#3D3832] hover:bg-[#F3EEE6]">
                Log in
              </Link>
            </motion.div>
          </motion.div>
        </div>

        <motion.div
          initial={reduce ? false : { opacity: 0, y: 30 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3, duration: 0.7 }}
          className="relative mx-auto w-full max-w-[22rem] sm:max-w-md"
          style={{ perspective: 1000 }}
        >
          <motion.div style={reduce ? undefined : { rotateX: rotX, rotateY: rotY, transformStyle: "preserve-3d" }}>
            <PhoneDemo />
          </motion.div>
          {!reduce && CHIPS.map((c) => <Chip key={c.t} chip={c} smx={smx} smy={smy} />)}
        </motion.div>
      </div>
    </section>
  );
}
