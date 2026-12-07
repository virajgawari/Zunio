import type { WebChatSlotItem } from "@/lib/api";

function formatInZone(
  date: Date,
  options: Intl.DateTimeFormatOptions,
  timeZone?: string,
): string {
  try {
    return date.toLocaleString("en-US", timeZone ? { ...options, timeZone } : options);
  } catch {
    return date.toLocaleString("en-US", options);
  }
}

export function formatSlotLabel(slot: WebChatSlotItem, timeZone?: string): string {
  try {
    const start = new Date(slot.start_iso);
    const end = new Date(slot.end_iso);
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
      return slot.start_iso;
    }
    const day = formatInZone(
      start,
      { weekday: "short", month: "short", day: "numeric" },
      timeZone,
    );
    const t = (d: Date) =>
      formatInZone(d, { hour: "numeric", minute: "2-digit", hour12: true }, timeZone);
    return `${day} · ${t(start)}–${t(end)}`;
  } catch {
    return slot.start_iso;
  }
}

export function initials(name: string): string {
  const result = name
    .split(/\s+/)
    .map((part) => part.replace(/^[^a-zA-Z0-9]+/, ""))
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "")
    .join("");
  return result || "?";
}

export function formatClock(iso: string | null | undefined, timeZone?: string): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return formatInZone(d, { hour: "numeric", minute: "2-digit", hour12: true }, timeZone);
  } catch {
    return "";
  }
}
