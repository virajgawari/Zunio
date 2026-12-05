"use client";

import { useEffect, useMemo, useState } from "react";

/**
 * Pure-TypeScript ISO/IEC 18004 QR Code encoder (Byte mode, ECC Level M, Versions 1–8).
 * Generates a real, scannable QR matrix with zero external dependencies or network calls.
 */

// Version capacities & Reed-Solomon block specs for ECC Level M (Versions 1..8)
// [version, size, totalDataCodewords, ecCodewordsPerBlock, group1Blocks, group1Data, group2Blocks, group2Data, alignCenters]
const QR_VERSIONS: ReadonlyArray<
  readonly [number, number, number, number, number, number, number, number, readonly number[]]
> = [
  [1, 21, 16, 10, 1, 16, 0, 0, []],
  [2, 25, 28, 16, 1, 28, 0, 0, [6, 18]],
  [3, 29, 44, 26, 1, 44, 0, 0, [6, 22]],
  [4, 33, 64, 18, 2, 32, 0, 0, [6, 26]],
  [5, 37, 86, 24, 2, 43, 0, 0, [6, 30]],
  [6, 41, 108, 16, 4, 27, 0, 0, [6, 34]],
  [7, 45, 124, 18, 4, 31, 0, 0, [6, 22, 38]],
  [8, 49, 154, 22, 2, 38, 2, 39, [6, 24, 42]],
];

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) {
    GF_EXP[i] = GF_EXP[i - 255];
  }
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGeneratorPoly(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const next = new Uint8Array(poly.length + 1);
    const factor = GF_EXP[i];
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], factor);
    }
    poly = next;
  }
  return poly;
}

function rsComputeRemainder(data: Uint8Array, ecCount: number): Uint8Array {
  const gen = rsGeneratorPoly(ecCount);
  const rem = new Uint8Array(ecCount);
  for (let i = 0; i < data.length; i++) {
    const factor = data[i] ^ rem[0];
    rem.copyWithin(0, 1);
    rem[ecCount - 1] = 0;
    if (factor !== 0) {
      for (let j = 0; j < ecCount; j++) {
        rem[j] ^= gfMul(gen[j + 1], factor);
      }
    }
  }
  return rem;
}

function encodeQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text);
  // Byte mode overhead: 4-bit mode + 8-bit length + 4-bit terminator = 2 bytes
  const spec =
    QR_VERSIONS.find(([, , totalData]) => bytes.length + 2 <= totalData) ??
    QR_VERSIONS[QR_VERSIONS.length - 1];

  const [version, size, totalData, ecPerBlock, g1Blocks, g1Data, g2Blocks, g2Data, alignCenters] =
    spec;

  // 1. Build data bit stream (Byte mode 0100)
  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) {
      bits.push((val >>> i) & 1);
    }
  };

  pushBits(0b0100, 4);
  pushBits(Math.min(bytes.length, totalData - 2), 8);
  const maxPayload = Math.min(bytes.length, totalData - 2);
  for (let i = 0; i < maxPayload; i++) {
    pushBits(bytes[i], 8);
  }
  const totalBits = totalData * 8;
  const termLen = Math.min(4, totalBits - bits.length);
  pushBits(0, termLen);
  while (bits.length % 8 !== 0) bits.push(0);

  const dataCodewords = new Uint8Array(totalData);
  let byteIdx = 0;
  for (let i = 0; i < bits.length; i += 8) {
    let b = 0;
    for (let j = 0; j < 8; j++) b = (b << 1) | bits[i + j];
    dataCodewords[byteIdx++] = b;
  }
  const padBytes = [0xec, 0x11];
  let padToggle = 0;
  while (byteIdx < totalData) {
    dataCodewords[byteIdx++] = padBytes[padToggle++ & 1];
  }

  // 2. Split into RS blocks & compute EC codewords
  const dataBlocks: Uint8Array[] = [];
  const ecBlocks: Uint8Array[] = [];
  let offset = 0;
  for (let b = 0; b < g1Blocks; b++) {
    const slice = dataCodewords.slice(offset, offset + g1Data);
    offset += g1Data;
    dataBlocks.push(slice);
    ecBlocks.push(rsComputeRemainder(slice, ecPerBlock));
  }
  for (let b = 0; b < g2Blocks; b++) {
    const slice = dataCodewords.slice(offset, offset + g2Data);
    offset += g2Data;
    dataBlocks.push(slice);
    ecBlocks.push(rsComputeRemainder(slice, ecPerBlock));
  }

  // 3. Interleave codewords
  const interleaved: number[] = [];
  const maxBlockData = Math.max(g1Data, g2Data);
  for (let i = 0; i < maxBlockData; i++) {
    for (const blk of dataBlocks) {
      if (i < blk.length) interleaved.push(blk[i]);
    }
  }
  for (let i = 0; i < ecPerBlock; i++) {
    for (const ec of ecBlocks) {
      interleaved.push(ec[i]);
    }
  }

  // 4. Initialize matrix + function module mask
  const modules: boolean[][] = Array.from({ length: size }, () => Array<boolean>(size).fill(false));
  const isFunction: boolean[][] = Array.from({ length: size }, () =>
    Array<boolean>(size).fill(false)
  );

  const setFunc = (r: number, c: number, dark: boolean) => {
    if (r >= 0 && r < size && c >= 0 && c < size) {
      modules[r][c] = dark;
      isFunction[r][c] = true;
    }
  };

  // Finder patterns + separators
  const drawFinder = (r0: number, c0: number) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const r = r0 + dr;
        const c = c0 + dc;
        if (r < 0 || r >= size || c < 0 || c >= size) continue;
        const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6;
        const isBorder = dr === 0 || dr === 6 || dc === 0 || dc === 6;
        const isCore = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4;
        setFunc(r, c, inOuter && (isBorder || isCore));
      }
    }
  };
  drawFinder(0, 0);
  drawFinder(0, size - 7);
  drawFinder(size - 7, 0);

  // Timing patterns
  for (let i = 8; i < size - 8; i++) {
    setFunc(6, i, i % 2 === 0);
    setFunc(i, 6, i % 2 === 0);
  }

  // Alignment patterns
  for (const rCenter of alignCenters) {
    for (const cCenter of alignCenters) {
      const overlapsFinder =
        (rCenter <= 8 && cCenter <= 8) ||
        (rCenter <= 8 && cCenter >= size - 9) ||
        (rCenter >= size - 9 && cCenter <= 8);
      if (overlapsFinder) continue;
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          const dist = Math.max(Math.abs(dr), Math.abs(dc));
          setFunc(rCenter + dr, cCenter + dc, dist !== 1);
        }
      }
    }
  }

  // Reserve format info areas + dark module
  for (let i = 0; i <= 8; i++) {
    if (i !== 6) {
      setFunc(8, i, false);
      setFunc(i, 8, false);
    }
  }
  for (let i = size - 8; i < size; i++) {
    setFunc(8, i, false);
    setFunc(i, 8, false);
  }
  setFunc(size - 8, 8, true);

  // Version info (required for version >= 7)
  if (version >= 7) {
    let rem = version;
    for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1f25);
    const vBits = (version << 12) | rem;
    for (let i = 0; i < 18; i++) {
      const dark = ((vBits >>> i) & 1) === 1;
      const a = size - 11 + (i % 3);
      const b = Math.floor(i / 3);
      setFunc(a, b, dark);
      setFunc(b, a, dark);
    }
  }

  // 5. Place data bits in zigzag columns
  let bitPos = 0;
  const totalStreamBits = interleaved.length * 8;
  let upward = true;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let step = 0; step < size; step++) {
      const r = upward ? size - 1 - step : step;
      for (let j = 0; j < 2; j++) {
        const c = right - j;
        if (!isFunction[r][c]) {
          let dark = false;
          if (bitPos < totalStreamBits) {
            dark = ((interleaved[bitPos >>> 3] >>> (7 - (bitPos & 7))) & 1) === 1;
            bitPos++;
          }
          // Apply Mask 0: (r + c) % 2 === 0
          modules[r][c] = (r + c) % 2 === 0 ? !dark : dark;
        }
      }
    }
    upward = !upward;
  }

  // 6. Write format bits for ECC Level M (00) + Mask 0 (000) -> data = 0b00000
  const fmtData = 0b00000;
  let fmtRem = fmtData;
  for (let i = 0; i < 10; i++) fmtRem = (fmtRem << 1) ^ ((fmtRem >>> 9) * 0x537);
  const fmtBits = ((fmtData << 10) | fmtRem) ^ 0x5412;

  for (let i = 0; i <= 5; i++) modules[8][i] = ((fmtBits >>> i) & 1) === 1;
  modules[8][7] = ((fmtBits >>> 6) & 1) === 1;
  modules[8][8] = ((fmtBits >>> 7) & 1) === 1;
  modules[7][8] = ((fmtBits >>> 8) & 1) === 1;
  for (let i = 9; i < 15; i++) modules[14 - i][8] = ((fmtBits >>> i) & 1) === 1;

  for (let i = 0; i < 8; i++) modules[size - 1 - i][8] = ((fmtBits >>> i) & 1) === 1;
  for (let i = 8; i < 15; i++) modules[8][size - 15 + i] = ((fmtBits >>> i) & 1) === 1;

  return modules;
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
    default:
      return "Reception Desk";
  }
}

export interface QrReceptionKitProps {
  businessName: string;
  businessCategory?: string;
  publicSlug: string;
  compact?: boolean;
}

export function QrReceptionKit({
  businessName,
  businessCategory,
  publicSlug,
  compact = false,
}: QrReceptionKitProps) {
  const [origin, setOrigin] = useState("https://yourapp.com");
  const [copiedKey, setCopiedKey] = useState<"bio" | "widget" | null>(null);

  useEffect(() => {
    if (typeof window !== "undefined" && window.location.origin) {
      setOrigin(window.location.origin);
    }
  }, []);

  const bookingUrl = `${origin}/b/${encodeURIComponent(publicSlug)}`;
  const widgetSnippet = `<script src="${origin}/widget.js" data-business="${publicSlug}" async></script>`;

  const { viewBoxSize, pathD } = useMemo(() => {
    const matrix = encodeQrMatrix(bookingUrl);
    return buildQrSvgPath(matrix, 4);
  }, [bookingUrl]);

  const qrSvgMarkup = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${viewBoxSize} ${viewBoxSize}" shape-rendering="crispEdges" role="img" aria-label="QR code for ${escapeHtml(businessName)}"><rect width="${viewBoxSize}" height="${viewBoxSize}" fill="#FFFFFF"/><path d="${pathD}" fill="#111827"/></svg>`;

  const handleCopy = async (key: "bio" | "widget", value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
    } catch {
      // Fallback for restricted clipboard contexts
      const textarea = document.createElement("textarea");
      textarea.value = value;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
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
    const printWin = window.open("", "_blank", "width=540,height=740");
    if (!printWin) return;
    const safeName = escapeHtml(businessName);
    const safeCategory = escapeHtml(formatCategoryLabel(businessCategory));
    const safeUrl = escapeHtml(bookingUrl);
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
    <p class="sub">Scan to check verified prices &amp; book your slot in 30 seconds</p>
    <div class="qr-box">${qrSvgMarkup}</div>
    <p class="cta">Instant 24/7 Booking &amp; Rate Card</p>
    <p class="url">${safeUrl}</p>
    <div class="footer">Verified Rate Card · Zero Wait Time · Instant Slot Confirmation</div>
  </div>
  <script>window.onload = function () { window.focus(); window.print(); };</script>
</body>
</html>`);
    printWin.document.close();
  };

  return (
    <section
      data-testid="qr-reception-kit"
      className={`card-elevated rounded-3xl ${compact ? "p-5" : "p-6"}`}
    >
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
            Scan to check verified prices &amp; book instantly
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

          <p className="mt-3 max-w-full truncate font-mono text-[10px] text-[#7A7268]">
            /b/{publicSlug}
          </p>
          <p className="mt-1 text-[10px] font-semibold text-[#1B4332]">
            24/7 Verified Rate Card · Instant Slot Confirmation
          </p>
        </div>

        {/* Shareable Bio Link + 1-Line Widget Embed */}
        <div className="flex flex-col justify-between space-y-4 md:col-span-7">
          <div className="rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6] p-4">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#1F1C18]">
                Instagram Bio &amp; Google Maps Booking Link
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
                className="w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 font-mono text-xs text-[#1F1C18] focus:outline-none"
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
              Drop this single script tag before <code>&lt;/body&gt;</code> on WordPress, Wix,
              Squarespace, or any HTML site.
            </p>
            <div className="mt-2.5 flex items-center gap-2">
              <input
                readOnly
                data-testid="qr-widget-snippet-input"
                value={widgetSnippet}
                aria-label="Website widget embed snippet"
                className="w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 font-mono text-[11px] text-[#1F1C18] focus:outline-none"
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
