export function TypingIndicator({ label }: { label?: string }) {
  return (
    <div
      className="flex justify-start"
      role="status"
      aria-live="polite"
      aria-label={label ?? "Typing"}
    >
      <div className="flex items-center gap-1 rounded-2xl rounded-tl-sm border border-[var(--border-warm)] bg-white px-4 py-3 shadow-2xs">
        {[0, 150, 300].map((d) => (
          <span
            key={d}
            className="h-1.5 w-1.5 animate-bounce rounded-full bg-[var(--ink-secondary)]/60 motion-reduce:animate-none"
            style={{ animationDelay: `${d}ms` }}
          />
        ))}
        {label && <span className="ml-2 text-xs text-[var(--ink-secondary)]">{label}</span>}
      </div>
    </div>
  );
}
