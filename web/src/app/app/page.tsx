"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type PublicBusinessSummary, type PublicQueueResponse } from "@/lib/api";
import { initials } from "@/components/chat/chatUtils";
import {
  CUSTOMER_APK_URL,
  isCustomerApp,
  dismissAppPrompt,
  loadSavedBusinesses,
  shouldShowApkDownloadPrompt,
  upsertSavedBusiness,
  type SavedBusiness,
} from "@/lib/mobileApp";

type ActiveTokensMap = Record<string, NonNullable<PublicQueueResponse["my_token"]>>;

function extractSlugFromInput(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    if (trimmed.startsWith("http://") || trimmed.startsWith("https://") || trimmed.startsWith("zeroleak://")) {
      const normalized = trimmed.replace(/^zeroleak:\/\//, "https://zeroleak.app/");
      const url = new URL(normalized);
      const match = url.pathname.match(/\/(?:b|q)\/([^/?#]+)/i);
      if (match?.[1]) return decodeURIComponent(match[1]).toLowerCase();
      const parts = url.pathname.split("/").filter(Boolean);
      if (parts.length === 1) return decodeURIComponent(parts[0]).toLowerCase();
    }
  } catch {
    // Fall through to path/slug parsing
  }
  const pathMatch = trimmed.match(/\/(?:b|q)\/([^/?#\s]+)/i);
  if (pathMatch?.[1]) return decodeURIComponent(pathMatch[1]).toLowerCase();
  const clean = trimmed.replace(/^@/, "").toLowerCase();
  if (/^[a-z0-9][a-z0-9-]{1,63}$/.test(clean)) return clean;
  return null;
}

export default function CustomerAppInboxPage() {
  const router = useRouter();
  const [saved, setSaved] = useState<SavedBusiness[]>([]);
  const [directory, setDirectory] = useState<PublicBusinessSummary[]>([]);
  const [activeTokens, setActiveTokens] = useState<ActiveTokensMap>({});
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [inApp, setInApp] = useState(false);
  const [showDownloadBar, setShowDownloadBar] = useState(false);

  // Scan QR / Open Link Modal
  const [scanOpen, setScanOpen] = useState(false);
  const [manualLink, setManualLink] = useState("");
  const [scanError, setScanError] = useState<string | null>(null);
  const [cameraActive, setCameraActive] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    const appMode = isCustomerApp();
    setInApp(appMode);
    setShowDownloadBar(shouldShowApkDownloadPrompt());
    setSaved(loadSavedBusinesses());
  }, []);

  const fetchDirectory = useCallback(async (q: string) => {
    try {
      const res = await api.listPublicBusinesses(q, 30);
      setDirectory(res.businesses);
    } catch {
      // Keep existing directory on transient error
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      void fetchDirectory(query);
    }, query ? 200 : 0);
    return () => clearTimeout(timer);
  }, [query, fetchDirectory]);

  // Refresh live token badges for any saved business with a stored queue phone
  useEffect(() => {
    if (saved.length === 0 || typeof window === "undefined") return;
    let active = true;
    (async () => {
      const entries = await Promise.all(
        saved.slice(0, 12).map(async (biz) => {
          let phone: string | null = null;
          try {
            phone = window.localStorage.getItem(`zl_queue_phone_${biz.slug}`);
          } catch {
            phone = null;
          }
          if (!phone) return null;
          try {
            const q = await api.getPublicQueue(biz.slug, { phone });
            if (
              q.my_token &&
              ["pending_approval", "waiting", "called"].includes(q.my_token.status)
            ) {
              return [biz.slug, q.my_token] as const;
            }
          } catch {
            // Ignore failed per-tenant token poll
          }
          return null;
        })
      );
      if (!active) return;
      const next: ActiveTokensMap = {};
      for (const item of entries) {
        if (item) next[item[0]] = item[1];
      }
      setActiveTokens(next);
    })();
    return () => {
      active = false;
    };
  }, [saved]);

  const stopCamera = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => {
    if (!scanOpen) {
      stopCamera();
      setScanError(null);
    }
  }, [scanOpen, stopCamera]);

  const startCameraScan = async () => {
    setScanError(null);
    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      !navigator.mediaDevices.getUserMedia
    ) {
      setScanError("Camera access is not available on this browser. Paste the business link or code below.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      streamRef.current = stream;
      setCameraActive(true);
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }

      const DetectorCtor = (window as unknown as {
        BarcodeDetector?: new (opts: { formats: string[] }) => {
          detect: (src: HTMLVideoElement) => Promise<Array<{ rawValue?: string }>>;
        };
      }).BarcodeDetector;

      if (!DetectorCtor) {
        setScanError("Live QR detection is unavailable on this WebView. Paste the link or code below.");
        return;
      }

      const detector = new DetectorCtor({ formats: ["qr_code"] });
      const tick = async () => {
        if (!videoRef.current || !streamRef.current) return;
        try {
          const codes = await detector.detect(videoRef.current);
          const raw = codes[0]?.rawValue;
          if (raw) {
            const slug = extractSlugFromInput(raw);
            if (slug) {
              stopCamera();
              setScanOpen(false);
              router.push(`/b/${encodeURIComponent(slug)}?mode=chat&from=app`);
              return;
            }
          }
        } catch {
          // Continue scanning
        }
        rafRef.current = requestAnimationFrame(() => void tick());
      };
      rafRef.current = requestAnimationFrame(() => void tick());
    } catch {
      setScanError("Camera permission denied. Paste the business link or code below.");
    }
  };

  const handleManualOpen = (e: React.FormEvent) => {
    e.preventDefault();
    const slug = extractSlugFromInput(manualLink);
    if (!slug) {
      setScanError("Enter a valid ZeroLeak link or business code (e.g. smilecraft).");
      return;
    }
    setScanOpen(false);
    setManualLink("");
    router.push(`/b/${encodeURIComponent(slug)}?mode=chat&from=app`);
  };

  const openBusinessChat = (biz: PublicBusinessSummary | SavedBusiness) => {
    const next = upsertSavedBusiness({
      slug: biz.slug,
      business_name: biz.business_name,
      business_category: biz.business_category,
      booking_enabled: biz.booking_enabled,
      booking_mode: biz.booking_mode,
    });
    setSaved(next);
    router.push(`/b/${encodeURIComponent(biz.slug)}?mode=chat&from=app`);
  };

  const filteredSaved = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return saved;
    return saved.filter(
      (b) =>
        b.business_name.toLowerCase().includes(q) ||
        b.business_category.toLowerCase().includes(q) ||
        b.slug.toLowerCase().includes(q)
    );
  }, [saved, query]);

  const discoverList = useMemo(() => {
    const savedSlugs = new Set(saved.map((b) => b.slug));
    return directory.filter((b) => !savedSlugs.has(b.slug));
  }, [directory, saved]);

  return (
    <div className="min-h-dvh bg-[#FAF9F6] pb-16">
      {/* WhatsApp-style Top Header */}
      <header className="sticky top-0 z-20 bg-[#1B4332] text-white shadow-xs">
        <div className="mx-auto flex max-w-2xl items-center justify-between gap-3 px-4 py-3.5">
          <div>
            <h1 className="font-display text-xl font-semibold leading-tight tracking-tight">
              ZeroLeak
            </h1>
            <p className="text-[11px] text-[#B7D7C5]">Chats &amp; Live Tokens</p>
          </div>
          <button
            type="button"
            onClick={() => setScanOpen(true)}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-full bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1B4332] shadow-xs transition hover:bg-[#E8F3EC]"
          >
            + Scan QR
          </button>
        </div>

        {/* Search Bar */}
        <div className="mx-auto max-w-2xl px-4 pb-3">
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search clinics, salons, or businesses…"
            className="w-full rounded-xl bg-[#143326] px-3.5 py-2 text-sm text-white placeholder:text-[#9AC2AD] focus:outline-none focus:ring-2 focus:ring-[#74C69D]"
          />
        </div>
      </header>

      <main className="mx-auto max-w-2xl space-y-5 px-0 pt-4 sm:px-4">
        {!inApp && showDownloadBar && (
          <div className="mx-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#D4E2D9] bg-white p-3.5 shadow-2xs sm:mx-0">
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-[#1F1C18]">
                Get the ZeroLeak Android App
              </p>
              <p className="text-[11px] text-[#6B645C]">
                Keep all your business chats and live tokens in one place.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <a
                href={CUSTOMER_APK_URL}
                download
                className="rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#143326]"
              >
                Download APK
              </a>
              <button
                type="button"
                onClick={() => {
                  dismissAppPrompt();
                  setShowDownloadBar(false);
                }}
                className="rounded-full border border-[#E5DEC9] px-3 py-1.5 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5]"
              >
                Browser
              </button>
            </div>
          </div>
        )}

        {/* My Chats Section */}
        <section aria-label="My Chats">
          <div className="mb-2 flex items-center justify-between px-4 sm:px-0">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#6B645C]">
              My Chats ({filteredSaved.length})
            </h2>
          </div>

          {filteredSaved.length === 0 ? (
            <div className="mx-4 rounded-2xl border border-[#EAE5DC] bg-white p-5 text-center text-xs text-[#6B645C] sm:mx-0">
              {saved.length === 0
                ? "No business chats yet. Tap “+ Scan QR” or pick a business below to start chatting or get a token."
                : "No saved chats match your search."}
            </div>
          ) : (
            <div className="divide-y divide-[#F0EAE0] overflow-hidden border-y border-[#EAE5DC] bg-white shadow-2xs sm:rounded-2xl sm:border">
              {filteredSaved.map((biz) => {
                const tok = activeTokens[biz.slug];
                return (
                  <div
                    key={biz.slug}
                    className="flex items-center justify-between gap-3 px-4 py-3 transition hover:bg-[#FAF8F5]"
                  >
                    <button
                      type="button"
                      onClick={() => openBusinessChat(biz)}
                      className="flex min-w-0 flex-1 items-center gap-3 text-left"
                    >
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#1B4332] font-display text-sm font-semibold text-white">
                        {initials(biz.business_name)}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-[#1F1C18]">
                          {biz.business_name}
                        </p>
                        <p className="truncate text-xs text-[#6B645C]">
                          {biz.last_message || biz.business_category}
                        </p>
                      </div>
                    </button>

                    {biz.booking_enabled !== false && (
                      <Link
                        href={`/q/${encodeURIComponent(biz.slug)}`}
                        className={`shrink-0 rounded-full px-3 py-1.5 text-[11px] font-semibold transition ${
                          tok
                            ? "bg-[#E8F3EC] text-[#1B4332] ring-1 ring-[#1B4332]/20"
                            : "border border-[#D4E2D9] bg-[#F8FBF9] text-[#1B4332] hover:bg-[#E8F3EC]"
                        }`}
                      >
                        {tok?.token_number
                          ? `Token #${tok.token_number}`
                          : tok
                            ? "Token Pending"
                            : "Get Token"}
                      </Link>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Discover Businesses Section */}
        <section aria-label="Discover Businesses">
          <h2 className="mb-2 px-4 text-xs font-semibold uppercase tracking-wider text-[#6B645C] sm:px-0">
            Discover Businesses
          </h2>
          {loading && discoverList.length === 0 ? (
            <div className="mx-4 rounded-2xl border border-[#EAE5DC] bg-white p-5 text-center text-xs text-[#6B645C] sm:mx-0">
              Loading businesses…
            </div>
          ) : discoverList.length === 0 ? (
            <div className="mx-4 rounded-2xl border border-[#EAE5DC] bg-white p-5 text-center text-xs text-[#6B645C] sm:mx-0">
              {query ? "No other businesses match your search." : "All listed businesses are in your chats."}
            </div>
          ) : (
            <div className="divide-y divide-[#F0EAE0] overflow-hidden border-y border-[#EAE5DC] bg-white shadow-2xs sm:rounded-2xl sm:border">
              {discoverList.map((biz) => (
                <div
                  key={biz.slug}
                  className="flex items-center justify-between gap-3 px-4 py-3 transition hover:bg-[#FAF8F5]"
                >
                  <button
                    type="button"
                    onClick={() => openBusinessChat(biz)}
                    className="flex min-w-0 flex-1 items-center gap-3 text-left"
                  >
                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[#E8F3EC] font-display text-sm font-semibold text-[#1B4332]">
                      {initials(biz.business_name)}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-[#1F1C18]">
                        {biz.business_name}
                      </p>
                      <p className="truncate text-xs capitalize text-[#6B645C]">
                        {biz.business_category}
                      </p>
                    </div>
                  </button>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {biz.booking_enabled !== false && (
                      <Link
                        href={`/q/${encodeURIComponent(biz.slug)}`}
                        className="rounded-full border border-[#D4E2D9] bg-[#F8FBF9] px-3 py-1.5 text-[11px] font-semibold text-[#1B4332] hover:bg-[#E8F3EC]"
                      >
                        Token
                      </Link>
                    )}
                    <button
                      type="button"
                      onClick={() => openBusinessChat(biz)}
                      className="rounded-full bg-[#1B4332] px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-[#143326]"
                    >
                      Chat
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </main>

      {/* Scan QR / Open Business Modal */}
      {scanOpen && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 p-4 sm:items-center">
          <div className="w-full max-w-md rounded-3xl bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between">
              <h2 className="font-display text-lg font-semibold text-[#1F1C18]">
                Scan Business QR
              </h2>
              <button
                type="button"
                onClick={() => setScanOpen(false)}
                className="rounded-full px-2.5 py-1 text-xs font-medium text-[#6B645C] hover:bg-[#F5F1EA]"
              >
                Close
              </button>
            </div>

            <div className="mt-3">
              {cameraActive ? (
                <div className="overflow-hidden rounded-2xl bg-black">
                  <video ref={videoRef} playsInline muted className="h-56 w-full object-cover" />
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => void startCameraScan()}
                  className="w-full rounded-2xl border border-dashed border-[#1B4332]/40 bg-[#F4F8F5] py-4 text-xs font-semibold text-[#1B4332] hover:bg-[#E8F3EC]"
                >
                  Open Camera to Scan QR
                </button>
              )}
            </div>

            {scanError && (
              <p className="mt-2.5 rounded-xl bg-[#FDF2EE] px-3 py-2 text-xs text-[#A33D1E]">
                {scanError}
              </p>
            )}

            <form onSubmit={handleManualOpen} className="mt-4 space-y-2.5">
              <label className="block text-xs font-medium text-[#575049]">
                Or paste business link / code
              </label>
              <input
                type="text"
                value={manualLink}
                onChange={(e) => setManualLink(e.target.value)}
                placeholder="e.g. smilecraft or https://zeroleak-nu.vercel.app/b/smilecraft"
                className="w-full rounded-xl border border-[#E5DEC9] px-3 py-2.5 text-sm"
              />
              <button
                type="submit"
                className="w-full rounded-xl bg-[#1B4332] py-2.5 text-xs font-semibold text-white hover:bg-[#143326]"
              >
                Open Business
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
