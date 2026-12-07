import Link from "next/link";

export default function NotFound() {
  return (
    <main className="mx-auto flex min-h-[60vh] max-w-xl flex-col items-center justify-center px-5 py-16 text-center">
      <p className="text-xs font-semibold uppercase tracking-wider text-[#C25934]">404</p>
      <h1 className="font-display mt-2 text-3xl font-semibold text-[#1F1C18]">Page not found</h1>
      <p className="mt-2 text-sm text-[#6B645C]">
        The page you&apos;re looking for doesn&apos;t exist or may have moved.
      </p>
      <div className="mt-6 flex flex-wrap justify-center gap-3">
        <Link
          href="/"
          className="inline-flex min-h-11 items-center rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white hover:bg-[#143326]"
        >
          Go home
        </Link>
        <Link
          href="/dashboard"
          className="inline-flex min-h-11 items-center rounded-full border border-[#E2D9CE] bg-white px-6 py-2.5 text-sm font-semibold text-[#1F1C18] hover:bg-[#F3EEE6]"
        >
          Open dashboard
        </Link>
      </div>
    </main>
  );
}
