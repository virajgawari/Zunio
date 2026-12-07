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
    <main className="mx-auto flex min-h-[60vh] max-w-xl flex-col items-center justify-center px-5 py-16 text-center">
      <div
        role="alert"
        className="w-full rounded-3xl border border-[#E6DFD5] bg-white p-8 shadow-2xs"
      >
        <p className="text-xs font-semibold uppercase tracking-wider text-[#C25934]">Error</p>
        <h1 className="font-display mt-2 text-2xl font-semibold text-[#1F1C18]">
          Something went wrong
        </h1>
        <p className="mt-2 text-sm text-[#6B645C]">
          We ran into an unexpected problem loading this view.
        </p>
        <div className="mt-6 flex flex-wrap justify-center gap-3">
          <button
            type="button"
            onClick={() => reset()}
            className="inline-flex min-h-11 items-center rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white hover:bg-[#143326]"
          >
            Try again
          </button>
          <Link
            href="/"
            className="inline-flex min-h-11 items-center rounded-full border border-[#E2D9CE] bg-white px-6 py-2.5 text-sm font-semibold text-[#1F1C18] hover:bg-[#F3EEE6]"
          >
            Go home
          </Link>
        </div>
      </div>
    </main>
  );
}
