"use client";

import { useEffect, useMemo, useState } from "react";

import QRCode from "qrcode";

/** QR matrix for `text` (byte mode, ECC level M) via the `qrcode` package. */
function encodeQrMatrix(text: string): boolean[][] {
  const { modules } = QRCode.create(text, { errorCorrectionLevel: "M" });
  const n = modules.size;
  return Array.from({ length: n }, (_, r) =>
    Array.from({ length: n }, (_, c) => Boolean(modules.get(r, c))),
  );
}

function buildQrSvgPath(matrix: boolean[][], quietZone = 4): { viewBoxSize: number; pathD: string } {
  const n = matrix.length;
  const viewBoxSize = n + quietZone * 2;
  const parts: string[] = [];
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) {
      if (matrix[r][c]) {
        parts.push(`M${c + quietZone},${r + quietZone}h1v1h-1z`);
      }
    }
  }
  return { viewBoxSize, pathD: parts.join("") };
}

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatCategoryLabel(category?: string): string {
  switch ((category ?? "").toLowerCase()) {
    case "clinic":
      return "Clinic Reception";
    case "salon":
      return "Salon Counter";
    case "spa":
      return "Wellness Spa";
    case "consultant":
      return "Consultation Desk";
    default: {
      const own = (category ?? "").trim();
      return own ? own.replace(/\b\w/g, (c) => c.toUpperCase()) : "Reception Desk";
    }
  }
}

export interface QrReceptionKitProps {
  businessName: string;
  businessCategory?: string;
  publicSlug: string;
  bookingEnabled?: boolean;
  compact?: boolean;
  embedded?: boolean;
}

export function QrReceptionKit({
  businessName,
  businessCategory,
  publicSlug,
  bookingEnabled = true,
  compact = false,
  embedded = false,
}: QrReceptionKitProps) {
  const [origin, setOrigin] = useState("");
  const [copiedKey, setCopiedKey] = useState<"bio" | "widget" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    if (typeof window !== "undefined" && window.location.origin) {
      setOrigin(window.location.origin);
    }
  }, []);

  const pathWithMode = bookingEnabled
    ? `/b/${encodeURIComponent(publicSlug)}`
    : `/b/${encodeURIComponent(publicSlug)}?mode=chat`;
  const bookingUrl = origin ? `${origin}${pathWithMode}` : pathWithMode;
  const widgetSnippet = `<script src="${origin || ""}/widget.js" data-business="${publicSlug}" async></script>`;

  const { viewBoxSize, pathD } = useMemo(() => {
    const matrix = encodeQrMatrix(bookingUrl);
    return buildQrSvgPath(matrix, 4);
  }, [bookingUrl]);

  const qrSvgMarkup = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${viewBoxSize} ${viewBoxSize}" shape-rendering="crispEdges" role="img" aria-label="QR code for ${escapeHtml(businessName)}"><rect width="${viewBoxSize}" height="${viewBoxSize}" fill="#FFFFFF"/><path d="${pathD}" fill="#111827"/></svg>`;

  const handleCopy = async (key: "bio" | "widget", value: string) => {
    setActionError(null);
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
    } catch {
      // Fallback for restricted clipboard contexts
      let ok = false;
      const textarea = document.createElement("textarea");
      textarea.value = value;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      } finally {
        document.body.removeChild(textarea);
      }
      if (ok) {
        setCopiedKey(key);
        window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
      } else {
        setActionError("Could not copy automatically. Select the text and copy it manually.");
      }
    }
  };

  const handleDownloadSvg = () => {
    const blob = new Blob([qrSvgMarkup], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${publicSlug}-reception-qr.svg`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const handlePrintStandee = () => {
    setActionError(null);
    const printWin = window.open("", "_blank", "width=540,height=740");
    if (!printWin) {
      setActionError("Pop-up blocked by your browser. Allow pop-ups for this site to print the standee.");
      return;
    }
    const safeName = escapeHtml(businessName);
    const safeCategory = escapeHtml(formatCategoryLabel(businessCategory));
    const safeUrl = escapeHtml(bookingUrl);
    const standeeSub = bookingEnabled
      ? "Scan to check verified prices &amp; book your slot in 30 seconds"
      : "Scan to ask about prices, products &amp; business info";
    const standeeCta = bookingEnabled
      ? "Instant 24/7 Booking &amp; Rate Card"
      : "24/7 Instant Info &amp; AI Chat";
    const standeeFooter = bookingEnabled
      ? "Verified Rate Card · Zero Wait Time · Instant Slot Confirmation"
      : "Verified Info · Instant Answers · 24/7 AI Chat";
    printWin.document.write(`<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>${safeName} — Reception QR Standee</title>
  <style>
    @page { size: A5 portrait; margin: 12mm; }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      background: #FFFFFF;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      color: #111827;
    }
    .standee {
      width: 100%;
      max-width: 420px;
      border: 2px solid #111827;
      border-radius: 20px;
      padding: 32px 28px;
      text-align: center;
    }
    .badge {
      display: inline-block;
      padding: 4px 12px;
      border-radius: 9999px;
      background: #ECFDF5;
      color: #065F46;
      border: 1px solid #A7F3D0;
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }
    h1 { margin: 14px 0 6px; font-size: 24px; line-height: 1.2; }
    .sub { margin: 0 0 22px; font-size: 14px; color: #4B5563; }
    .qr-box {
      display: inline-block;
      padding: 16px;
      border: 1px solid #E5E7EB;
      border-radius: 16px;
      background: #FFFFFF;
    }
    .qr-box svg { width: 220px; height: 220px; display: block; }
    .cta { margin: 20px 0 6px; font-size: 15px; font-weight: 600; }
    .url { margin: 0; font-family: ui-monospace, SFMono-Regular, monospace; font-size: 11px; color: #6B7280; word-break: break-all; }
    .footer { margin-top: 22px; padding-top: 14px; border-top: 1px solid #E5E7EB; font-size: 11px; color: #6B7280; }
  </style>
</head>
<body>
  <div class="standee">
    <div class="badge">${safeCategory}</div>
    <h1>${safeName}</h1>
    <p class="sub">${standeeSub}</p>
    <div class="qr-box">${qrSvgMarkup}</div>
    <p class="cta">${standeeCta}</p>
    <p class="url">${safeUrl}</p>
    <div class="footer">${standeeFooter}</div>
  </div>
  <script>window.onload = function () { window.focus(); window.print(); };</script>
</body>
</html>`);
    printWin.document.close();
  };

  return (
    <section
      data-testid="qr-reception-kit"
      className={embedded ? "" : `card-elevated rounded-3xl ${compact ? "p-5" : "p-6"}`}
    >
      <span className="sr-only" aria-live="polite">
        {copiedKey === "bio"
          ? bookingEnabled
            ? "Booking link copied"
            : "Chat link copied"
          : copiedKey === "widget"
            ? "Widget snippet copied"
            : ""}
      </span>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <span className="inline-block rounded-full bg-[#E8F3EC] px-3 py-0.5 text-[11px] font-semibold text-[#1B4332]">
            Ready in 3 Minutes · No WhatsApp Setup Needed
          </span>
          <h3 className="font-display mt-2 text-lg font-semibold text-[#1F1C18]">
            Printable Counter QR Standee &amp; Bio Link
          </h3>
          <p className="mt-0.5 text-xs text-[#6B645C]">
            Print the standee for walk-ins, paste your bio link on Instagram &amp; Google Maps, or
            add the 1-line chat launcher to your website.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="qr-download-svg-btn"
            onClick={handleDownloadSvg}
            className="rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-1.5 text-xs font-medium text-[#3D3832] transition-colors hover:bg-[#F3EEE6]"
          >
            Download QR SVG
          </button>
          <button
            type="button"
            data-testid="qr-print-standee-btn"
            onClick={handlePrintStandee}
            className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#143326]"
          >
            Print Counter Standee
          </button>
        </div>
      </div>

      {actionError && (
        <p
          role="alert"
          className="mt-3 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-3 py-2 text-xs text-[#9A3412]"
        >
          {actionError}
        </p>
      )}

      <div className="mt-5 grid gap-5 md:grid-cols-12">
        {/* Printable Counter Standee Card Preview */}
        <div
          data-testid="qr-standee-card"
          className="flex flex-col items-center justify-center rounded-2xl border-2 border-[#1B4332] bg-[#FBF9F6] p-5 text-center md:col-span-5"
        >
          <span className="rounded-full bg-[#E8F3EC] px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#1B4332]">
            {formatCategoryLabel(businessCategory)}
          </span>
          <p className="font-display mt-2.5 text-base font-semibold tracking-tight text-[#1F1C18]">
            {businessName}
          </p>
          <p className="mt-0.5 text-[11px] text-[#6B645C]">
            {bookingEnabled
              ? "Scan to check verified prices & book instantly"
              : "Scan to chat for prices & business info"}
          </p>

          <div className="mt-3.5 rounded-2xl border border-[#E6DFD5] bg-white p-2.5 shadow-2xs">
            <svg
              data-testid="qr-code-svg"
              xmlns="http://www.w3.org/2000/svg"
              viewBox={`0 0 ${viewBoxSize} ${viewBoxSize}`}
              shapeRendering="crispEdges"
              role="img"
              aria-label={`QR code for ${businessName}`}
              className="h-36 w-36"
            >
              <rect width={viewBoxSize} height={viewBoxSize} fill="#FFFFFF" />
              <path d={pathD} fill="#1B4332" />
            </svg>
          </div>

          <p className="mt-3 max-w-full truncate font-mono text-[10px] text-[#6B645C]">
            {pathWithMode}
          </p>
          <p className="mt-1 text-[10px] font-semibold text-[#1B4332]">
            {bookingEnabled
              ? "24/7 Verified Rate Card · Instant Slot Confirmation"
              : "Verified Info · Instant Answers · 24/7 AI Chat"}
          </p>
        </div>

        {/* Shareable Bio Link + 1-Line Widget Embed */}
        <div className="flex flex-col justify-between space-y-4 md:col-span-7">
          <div className="rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6] p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#1F1C18]">
                {bookingEnabled
                  ? "Instagram Bio & Google Maps Booking Link"
                  : "Instagram Bio & Google Maps Chat Link"}
              </span>
              <a
                href={bookingUrl}
                target="_blank"
                rel="noreferrer"
                className="text-[11px] font-semibold text-[#1B4332] hover:underline"
              >
                Open Page ↗
              </a>
            </div>
            <p className="mt-0.5 text-[11px] text-[#6B645C]">
              Paste into your Instagram bio, Google Business Profile website button, or WhatsApp
              greeting.
            </p>
            <div className="mt-2.5 flex items-center gap-2">
              <input
                readOnly
                data-testid="qr-bio-link-input"
                value={bookingUrl}
                aria-label="Shareable booking link"
                className="min-w-0 w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 font-mono text-xs text-[#1F1C18] focus:outline-none"
              />
              <button
                type="button"
                data-testid="copy-bio-link-btn"
                onClick={() => handleCopy("bio", bookingUrl)}
                className="shrink-0 rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#143326]"
              >
                {copiedKey === "bio" ? "Copied!" : "Copy Link"}
              </button>
            </div>
          </div>

          <div className="rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6] p-4">
            <span className="text-xs font-semibold text-[#1F1C18]">
              1-Line Website Floating Chat Widget
            </span>
            <p className="mt-0.5 text-[11px] text-[#6B645C]">
              Drop this single script tag into <code>&lt;head&gt;</code> or before{" "}
              <code>&lt;/body&gt;</code> on WordPress, Wix, Squarespace, or any HTML site.
            </p>
            <div className="mt-2.5 flex items-center gap-2">
              <input
                readOnly
                data-testid="qr-widget-snippet-input"
                value={widgetSnippet}
                aria-label="Website widget embed snippet"
                className="min-w-0 w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 font-mono text-[11px] text-[#1F1C18] focus:outline-none"
              />
              <button
                type="button"
                data-testid="copy-widget-snippet-btn"
                onClick={() => handleCopy("widget", widgetSnippet)}
                className="shrink-0 rounded-full border border-[#1B4332] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#1B4332] hover:text-white"
              >
                {copiedKey === "widget" ? "Copied!" : "Copy Snippet"}
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
