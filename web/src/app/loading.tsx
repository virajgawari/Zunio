export default function Loading() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-[60vh] flex-col items-center justify-center gap-3.5 bg-[#F6F3EE] px-5 py-16 text-sm text-[#6B645C]"
    >
      <div className="relative flex h-12 w-12 items-center justify-center rounded-2xl bg-[#1B4332] text-white shadow-sm">
        <span
          aria-hidden="true"
          className="absolute -inset-1.5 animate-ping rounded-2xl bg-[#74C69D]/30"
          style={{ animationDuration: "2s" }}
        />
        <svg className="relative h-5 w-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path
            d="M10 2.5C6.5 2.5 3.5 5.5 3.5 9c0 4.5 6.5 8.5 6.5 8.5s6.5-4 6.5-8.5c0-3.5-3-6.5-6.5-6.5z"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="10" cy="9" r="2.2" fill="currentColor" stroke="none" />
        </svg>
      </div>
      <p className="text-xs font-medium tracking-wide text-[#6B645C]">Loading ZeroLeak…</p>
    </div>
  );
}
