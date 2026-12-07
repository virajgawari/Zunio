import type { ChatAttachment } from "@/lib/api";
import { directionsLink, osmEmbedUrl, safeUrl } from "@/lib/safeUrl";

function formatPrice(price: number, currency?: string | null): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: currency || "INR",
      maximumFractionDigits: 2,
    }).format(price);
  } catch {
    return `${currency ?? ""} ${price}`.trim();
  }
}

function ProductCard({ a }: { a: ChatAttachment }) {
  const href = safeUrl(a.url);
  const img = safeUrl(a.image_url);
  return (
    <div className="flex gap-3 rounded-xl border border-[#E6DFD5] bg-white p-2 text-[#1F1C18] shadow-2xs">
      {img && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={img}
          alt={a.title || "Product"}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={(e) => {
            e.currentTarget.style.display = "none";
          }}
          className="h-16 w-16 shrink-0 rounded-lg object-cover"
        />
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold">{a.title}</p>
        {typeof a.price === "number" && (
          <p className="text-sm text-[#6B645C]">{formatPrice(a.price, a.currency)}</p>
        )}
        {href && (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            aria-label={`View ${a.title || "product"}`}
            className="mt-1 inline-flex min-h-9 items-center rounded-xl bg-[#1B4332] px-3 py-1 text-xs font-medium text-white transition-colors hover:bg-[#143326]"
          >
            View
          </a>
        )}
      </div>
    </div>
  );
}

function LinkCard({ a }: { a: ChatAttachment }) {
  const href = safeUrl(a.url);
  if (!href) return null;
  let host = "";
  try {
    host = new URL(href).hostname;
  } catch {
    /* ignore */
  }
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer nofollow"
      className="block rounded-xl border border-[#E6DFD5] bg-white p-2 text-[#1F1C18] shadow-2xs transition-colors hover:border-[#1B4332]"
    >
      <p className="truncate text-sm font-semibold">{a.title || host}</p>
      <p className="truncate text-xs text-[#6B645C]">{host}</p>
    </a>
  );
}

function LocationCard({ a }: { a: ChatAttachment }) {
  if (typeof a.latitude !== "number" || typeof a.longitude !== "number") return null;
  const label = a.address || a.title || "location";
  return (
    <div className="overflow-hidden rounded-xl border border-[#E6DFD5] bg-white text-[#1F1C18] shadow-2xs">
      <iframe
        title={`Map of ${label}`}
        src={osmEmbedUrl(a.latitude, a.longitude)}
        loading="lazy"
        referrerPolicy="no-referrer"
        className="h-40 w-full border-0"
      />
      <div className="flex items-center justify-between gap-2 p-2">
        <p className="min-w-0 truncate text-xs text-[#6B645C]">{a.address || a.title}</p>
        <a
          href={directionsLink(a.latitude, a.longitude)}
          target="_blank"
          rel="noopener noreferrer nofollow"
          aria-label={`Directions to ${label}`}
          className="inline-flex min-h-9 shrink-0 items-center rounded-xl bg-[#1B4332] px-3 py-1 text-xs font-medium text-white transition-colors hover:bg-[#143326]"
        >
          Directions
        </a>
      </div>
      <p className="px-2 pb-1 text-[10px] text-[#6B645C]">© OpenStreetMap contributors</p>
    </div>
  );
}

function TokenCard({ a }: { a: ChatAttachment }) {
  const href = safeUrl(a.url);
  const isCalled = a.token_status === "called";
  const statusLabel = isCalled
    ? "Your Turn"
    : a.token_status === "waiting"
      ? "Confirmed"
      : a.token_status
        ? a.token_status.replace(/_/g, " ")
        : "Confirmed";
  return (
    <div
      data-testid="chat-token-card"
      className={`rounded-xl border p-3 shadow-2xs ${
        isCalled
          ? "border-[#1B4332] bg-[#1B4332] text-white"
          : "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <span
            className={`inline-block rounded-lg px-2 py-0.5 text-xs font-bold tracking-wide ${
              isCalled ? "bg-white text-[#1B4332]" : "bg-[#1B4332] text-white"
            }`}
          >
            TOKEN #{a.token_number ?? "—"}
          </span>
          {a.title && (
            <p className={`mt-1 text-xs font-semibold ${isCalled ? "text-white" : "text-[#1F1C18]"}`}>
              {a.title}
            </p>
          )}
        </div>
        <span
          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
            isCalled ? "bg-[#6EE7B7] text-[#065F46]" : "bg-white text-[#047857]"
          }`}
        >
          {statusLabel}
        </span>
      </div>

      {(a.session_label || a.queue_date) && (
        <p className={`mt-1.5 text-xs ${isCalled ? "text-white/90" : "text-[#065F46]"}`}>
          {[a.session_label, a.queue_date].filter(Boolean).join(" · ")}
        </p>
      )}
      {a.customer_name && (
        <p className={`mt-0.5 text-xs ${isCalled ? "text-white/90" : "text-[#3D3832]"}`}>
          Patient: <span className="font-medium">{a.customer_name}</span>
        </p>
      )}
      {a.appointment_info && (
        <p className={`mt-0.5 text-xs ${isCalled ? "text-white/90" : "text-[#3D3832]"}`}>
          {a.appointment_info}
        </p>
      )}
      {typeof a.people_ahead === "number" && (
        <p className={`mt-1 text-xs font-medium ${isCalled ? "text-[#6EE7B7]" : "text-[#047857]"}`}>
          {a.people_ahead === 0
            ? "You are next in line!"
            : `${a.people_ahead} ahead${typeof a.est_wait_minutes === "number" ? ` · ~${a.est_wait_minutes} min wait` : ""}`}
        </p>
      )}
      {href && (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer nofollow"
          className={`mt-2 inline-flex min-h-8 items-center rounded-lg px-3 py-1 text-xs font-semibold transition-colors ${
            isCalled
              ? "bg-white text-[#1B4332] hover:bg-[#FAF9F6]"
              : "bg-[#1B4332] text-white hover:bg-[#143326]"
          }`}
        >
          View Live Queue ↗
        </a>
      )}
    </div>
  );
}

export function AttachmentCards({ attachments }: { attachments?: ChatAttachment[] | null }) {
  if (!attachments?.length) return null;
  return (
    <div className="mt-2 flex flex-col gap-2">
      {attachments.map((a, i) =>
        a.type === "product" ? (
          <ProductCard key={i} a={a} />
        ) : a.type === "link" ? (
          <LinkCard key={i} a={a} />
        ) : a.type === "location" ? (
          <LocationCard key={i} a={a} />
        ) : a.type === "token" ? (
          <TokenCard key={i} a={a} />
        ) : null
      )}
    </div>
  );
}
