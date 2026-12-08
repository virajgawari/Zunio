"use client";

import Link from "next/link";
import { useEffect } from "react";

export default function AppError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <main className="relative flex min-h-[70vh] items-center justify-center overflow-hidden px-5 py-16">
      <div aria-hidden="true" className="pointer-events-none absolute -left-24 -top-24 h-72 w-72 sm:h-96 sm:w-96">
        <div className="blob-drift h-full w-full rounded-full bg-[#74C69D]/20 blur-3xl" />
      </div>
      <div aria-hidden="true" className="pointer-events-none absolute -bottom-24 -right-24 h-64 w-64 sm:h-96 sm:w-96">
        <div className="blob-drift-b h-full w-full rounded-full bg-[#C25934]/15 blur-3xl" />
      </div>

      <section
        role="alert"
        className="card-elevated relative w-full max-w-lg rounded-3xl p-8 text-center sm:p-10"
      >
        <span className="inline-flex items-center rounded-full bg-[#FDF2EE] px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-[#C25934] ring-1 ring-inset ring-[#F5C2B4]">
          Unexpected Error
        </span>
        <h1 className="font-display mt-4 text-2xl font-semibold tracking-tight text-[#1F1C18] sm:text-3xl">
          Something went wrong
        </h1>
        <p className="mt-2.5 text-sm leading-relaxed text-[#6B645C]">
          We ran into an unexpected problem loading this view. Please try again or return home.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <button
            type="button"
            onClick={() => reset()}
            className="inline-flex min-h-11 items-center rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98]"
          >
            Try again
          </button>
          <Link
            href="/"
            className="inline-flex min-h-11 items-center rounded-full border border-[#E2D9CE] bg-white px-6 py-2.5 text-sm font-semibold text-[#1F1C18] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
          >
            Go home
          </Link>
        </div>
      </section>
    </main>
  );
}
