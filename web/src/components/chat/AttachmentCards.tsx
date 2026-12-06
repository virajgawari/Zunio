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
    <div className="flex gap-3 rounded-xl border border-black/10 bg-white p-2 text-slate-900 shadow-sm">
      {img && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={img}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          className="h-16 w-16 shrink-0 rounded-lg object-cover"
        />
      )}
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold">{a.title}</p>
        {typeof a.price === "number" && (
          <p className="text-sm text-slate-600">{formatPrice(a.price, a.currency)}</p>
        )}
        {href && (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer nofollow"
            className="mt-1 inline-block rounded-md bg-slate-900 px-2 py-0.5 text-xs font-medium text-white"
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
      className="block rounded-xl border border-black/10 bg-white p-2 text-slate-900 shadow-sm"
    >
      <p className="truncate text-sm font-semibold">{a.title || host}</p>
      <p className="truncate text-xs text-slate-500">{host}</p>
    </a>
  );
}

function LocationCard({ a }: { a: ChatAttachment }) {
  if (typeof a.latitude !== "number" || typeof a.longitude !== "number") return null;
  return (
    <div className="overflow-hidden rounded-xl border border-black/10 bg-white text-slate-900 shadow-sm">
      <iframe
        title="Map"
        src={osmEmbedUrl(a.latitude, a.longitude)}
        loading="lazy"
        referrerPolicy="no-referrer"
        className="h-36 w-full border-0"
      />
      <div className="flex items-center justify-between gap-2 p-2">
        <p className="min-w-0 truncate text-xs text-slate-600">{a.address || a.title}</p>
        <a
          href={directionsLink(a.latitude, a.longitude)}
          target="_blank"
          rel="noopener noreferrer nofollow"
          className="shrink-0 rounded-md bg-slate-900 px-2 py-0.5 text-xs font-medium text-white"
        >
          Directions
        </a>
      </div>
      <p className="px-2 pb-1 text-[10px] text-slate-400">© OpenStreetMap contributors</p>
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
        ) : null
      )}
    </div>
  );
}
