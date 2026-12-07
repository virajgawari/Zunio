"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { api, ApiError, type CrawlStatus } from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";
import { AnimatedCollapse } from "@/components/ui/MotionPrimitives";
import { safeUrl } from "@/lib/safeUrl";

const inputClass =
  "block w-full rounded-md border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30";

const STATUS_LABEL: Record<string, string> = {
  queued: "Queued",
  fetching: "Reading…",
  done: "Added",
  failed: "Failed",
  skipped: "Skipped",
  excluded: "Excluded",
};

/** Multi-page website scan: start, progress, per-page include/exclude, re-scan. */
export function WebsiteCrawlPanel({
  tenantId,
  websiteUrl,
  pageLimit,
  onEditWebsite,
  onChanged,
  onUpgrade,
}: {
  tenantId: string;
  websiteUrl?: string | null;
  pageLimit?: number;
  onEditWebsite?: () => void;
  onChanged?: () => void;
  onUpgrade?: () => void;
}) {
  const normalizedUrl = (websiteUrl ?? "").trim();
  const [permissionGranted, setPermissionGranted] = useState(false);
  const [status, setStatus] = useState<CrawlStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const hasLoadedRef = useRef(false);

  useEffect(() => {
    hasLoadedRef.current = false;
  }, [tenantId]);

  useEffect(() => {
    setPermissionGranted(false);
    setError(null);
  }, [normalizedUrl]);

  const refresh = useCallback(async () => {
    try {
      const next = await api.getCrawlStatus(tenantId);
      hasLoadedRef.current = true;
      setStatus(next);
      setLoadError(null);
    } catch (e) {
      if (!hasLoadedRef.current) {
        setLoadError(e instanceof ApiError ? e.message : "Could not load website scan status.");
      }
    }
  }, [tenantId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const job = status?.job ?? null;
  const running = job?.status === "running";
  const limit = status?.page_limit ?? pageLimit ?? 50;

  // Tell the parent once when a running job finishes (knowledge list changed).
  const [wasRunning, setWasRunning] = useState(false);
  const [showPages, setShowPages] = useState(false);
  const [pageFilter, setPageFilter] = useState("");
  const [manage, setManage] = useState(false);
  useEffect(() => {
    if (running) setWasRunning(true);
    else if (wasRunning) {
      setWasRunning(false);
      onChanged?.();
    }
  }, [running, wasRunning, onChanged]);

  usePolling(refresh, 3000, running);

  async function start() {
    if (!permissionGranted) {
      setError("Please confirm that you own or have permission to crawl this website before scanning.");
      return;
    }
    const safe = safeUrl(normalizedUrl);
    if (!safe) {
      setError("Add a valid website URL starting with http:// or https:// in Business profile above.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setStatus(await api.startCrawl(tenantId, safe, permissionGranted));
      setManage(false);
      onChanged?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not start the scan.");
    } finally {
      setBusy(false);
    }
  }

  async function toggle(pageId: string, excluded: boolean) {
    setError(null);
    try {
      await api.setCrawlPageExcluded(tenantId, pageId, excluded);
      await refresh();
      onChanged?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not update the page.");
    }
  }

  const reduce = useReducedMotion();
  const found = job?.pages_found ?? 0;
  const done = (job?.pages_done ?? 0) + (job?.pages_failed ?? 0);
  const pct = found > 0 ? Math.min(100, Math.round((done / found) * 100)) : 0;

  // Once a scan has finished its data lives in the knowledge base, so the scan
  // controls collapse to a one-line summary until the owner wants to re-scan.
  const finished = !!job && !running && job.status === "done";
  const failedOrCancelled = !!job && !running && job.status !== "done";
  const showControls = !finished || manage;

  const totalPagesFound = Math.max(job?.pages_available ?? 0, found);
  const pagesNotCrawled =
    job?.pages_not_crawled ??
    Math.max(0, totalPagesFound - (finished ? (job?.pages_done ?? 0) : found));
  const showProducts = Boolean(status?.products_enabled) && (job?.products_available ?? 0) > 0;
  const productsRemaining = showProducts
    ? Math.max(0, (job?.products_available ?? 0) - (status?.products_read ?? 0))
    : 0;

  const activePage =
    status?.pages?.find((p) => p.status === "fetching") ??
    status?.pages?.find((p) => p.status === "done") ??
    null;

  let domainHost = normalizedUrl;
  try {
    if (normalizedUrl) domainHost = new URL(normalizedUrl).hostname;
  } catch {
    domainHost = normalizedUrl;
  }

  return (
    <div className="space-y-3">
      {status?.is_trial_preview && (
        <div className="rounded-xl border border-[#F5D0A9] bg-[#FFF8F1] px-3.5 py-2.5 text-xs text-[#7C3A0B]">
          <strong>Preview scan:</strong> up to 10 pages during trial. Activate Starter (50 pages),
          Growth (200 pages), or Business (1,000 pages) to sync your full site.
        </div>
      )}
      {job && (
        <motion.div
          initial={reduce ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.28 }}
          className="overflow-hidden rounded-2xl border border-[#E6DFD5] bg-white p-4 shadow-[0_1px_2px_rgba(31,28,24,0.04)]"
        >
          {/* Animated Status Header */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              {running ? (
                <div className="relative flex h-10 w-10 shrink-0 items-center justify-center">
                  <span aria-hidden="true" className="radar-ping absolute inset-0 rounded-full bg-[#74C69D]/40" />
                  <span className="relative flex h-9 w-9 items-center justify-center rounded-full bg-[#E8F3EC] text-[#1B4332] ring-1 ring-[#CBE4D3]">
                    <svg className="h-4 w-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
                      <circle cx="12" cy="12" r="9" />
                      <path d="M3.6 9h16.8M3.6 15h16.8M12 3a13.5 13.5 0 0 1 0 18M12 3a13.5 13.5 0 0 0 0 18" />
                    </svg>
                  </span>
                </div>
              ) : finished ? (
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#1B4332] text-white shadow-xs">
                  <svg className="h-4.5 w-4.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round">
                    <motion.path
                      d="M5 13l4 4L19 7"
                      initial={reduce ? false : { pathLength: 0 }}
                      animate={{ pathLength: 1 }}
                      transition={{ duration: 0.4, ease: "easeOut" }}
                    />
                  </svg>
                </div>
              ) : (
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-[#FDF2EE] text-[#C25934] ring-1 ring-[#F5C2B4]">
                  <svg className="h-4.5 w-4.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="9" />
                    <path d="M12 8v4M12 16h.01" />
                  </svg>
                </div>
              )}
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-[#1F1C18]">
                  {running
                    ? found === 0
                      ? "Discovering your website…"
                      : "Scanning pages live…"
                    : finished
                      ? "Website indexed"
                      : job.status === "failed"
                        ? "Scan needs attention"
                        : "Scan cancelled"}
                </p>
                <p className="truncate text-xs text-[#6B645C]">
                  {domainHost || "Website"}
                  {job.pages_failed > 0 ? ` · ${job.pages_failed} failed` : ""}
                  {failedOrCancelled && job.error ? ` · ${job.error}` : ""}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <span className="font-mono tabular rounded-full border border-[#E6DFD5] bg-[#FBF9F6] px-2.5 py-1 text-xs font-semibold text-[#1B4332]">
                {finished ? "100%" : `${pct}%`}
              </span>
              {finished && (
                <button
                  type="button"
                  onClick={() => setManage((v) => !v)}
                  aria-expanded={manage}
                  className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs font-semibold text-[#1B4332] transition-colors hover:border-[#1B4332] hover:bg-[#E8F3EC]"
                >
                  {manage ? "Hide scan details" : "Re-scan / manage pages"}
                </button>
              )}
            </div>
          </div>

          {/* Animated Progress Bar */}
          {(running || finished) && (
            <div className="mt-3.5">
              <div
                role="progressbar"
                aria-valuenow={finished ? 100 : pct}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-label="Website scan progress"
                className="relative h-2.5 overflow-hidden rounded-full bg-[#EFE8DD]"
              >
                <motion.div
                  className="relative h-full overflow-hidden rounded-full bg-gradient-to-r from-[#1B4332] to-[#2D6A4F]"
                  initial={reduce ? false : { width: 0 }}
                  animate={{ width: `${finished ? 100 : Math.max(pct, running ? 6 : 0)}%` }}
                  transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 120, damping: 20 }}
                >
                  {running && (
                    <span
                      aria-hidden="true"
                      className="scan-shimmer absolute inset-y-0 w-1/2 bg-gradient-to-r from-transparent via-white/35 to-transparent"
                    />
                  )}
                </motion.div>
              </div>
            </div>
          )}

          {/* 3 Animated Metric Tiles */}
          <div className="mt-3.5 grid grid-cols-3 gap-2.5">
            <div className="rounded-xl border border-[#EFEAE2] bg-[#FBF9F6] px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6B645C]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#8C8378]" />
                <span>Pages Found</span>
              </div>
              <motion.p
                key={`found-${totalPagesFound}`}
                initial={reduce ? false : { opacity: 0.5, y: 2 }}
                animate={{ opacity: 1, y: 0 }}
                className="font-mono tabular mt-0.5 text-lg font-semibold text-[#1F1C18]"
              >
                {totalPagesFound}
              </motion.p>
            </div>

            <div className="rounded-xl border border-[#CBE4D3] bg-[#F2F8F4] px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#1B4332]">
                <span
                  className={`h-1.5 w-1.5 rounded-full bg-[#2D6A4F] ${
                    running && !reduce ? "animate-pulse" : ""
                  }`}
                />
                <span>Scanned</span>
              </div>
              <motion.p
                key={`done-${finished ? job.pages_done : done}`}
                initial={reduce ? false : { opacity: 0.5, y: 2 }}
                animate={{ opacity: 1, y: 0 }}
                className="font-mono tabular mt-0.5 text-lg font-semibold text-[#1B4332]"
              >
                {finished ? job.pages_done : done}
              </motion.p>
            </div>

            <div className="rounded-xl border border-[#EFEAE2] bg-[#FBF9F6] px-3 py-2">
              <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#6B645C]">
                <span className="h-1.5 w-1.5 rounded-full bg-[#C25934]" />
                <span>Not Crawled</span>
              </div>
              <motion.p
                key={`remaining-${pagesNotCrawled}`}
                initial={reduce ? false : { opacity: 0.5, y: 2 }}
                animate={{ opacity: 1, y: 0 }}
                className="font-mono tabular mt-0.5 text-lg font-semibold text-[#1F1C18]"
              >
                {pagesNotCrawled}
              </motion.p>
            </div>
          </div>

          {showProducts && (
            <div className="mt-2.5 flex items-center justify-between rounded-xl border border-[#E6DFD5] bg-[#FAF6EF] px-3 py-1.5 text-xs text-[#3D3833]">
              <span>Products synced from website</span>
              <span className="font-mono tabular font-semibold text-[#1B4332]">
                {status?.products_read ?? 0} of {job.products_available}
              </span>
            </div>
          )}

          {/* Live Activity Ticker while running */}
          {running && (
            <div className="mt-2.5 flex items-center gap-2 rounded-xl border border-[#EFEAE2] bg-[#FBF9F6] px-3 py-1.5 text-xs text-[#575049]">
              <span className="shrink-0 rounded-full bg-[#E8F3EC] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#1B4332]">
                Live
              </span>
              <AnimatePresence mode="wait">
                <motion.span
                  key={activePage?.url ?? "discovering"}
                  initial={reduce ? false : { opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={reduce ? undefined : { opacity: 0, y: -4 }}
                  transition={{ duration: 0.18 }}
                  className="min-w-0 flex-1 truncate font-mono text-[11px]"
                >
                  {activePage ? activePage.title || activePage.url : `Reading sitemap for ${domainHost || "website"}…`}
                </motion.span>
              </AnimatePresence>
            </div>
          )}
        </motion.div>
      )}

      <AnimatedCollapse open={showControls}>
        <div className="space-y-3 pt-0.5">
      <p className="text-xs text-[#6B6358]">
        We read up to <strong>{limit}</strong> pages of your website on your plan, in the background.
        Replies never wait for this.
        {job
          ? " Re-scanning deletes previously scanned website pages and imported website data before starting a fresh scan (manual notes and uploads are kept)."
          : ""}
      </p>
      {normalizedUrl ? (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <div className="flex min-w-0 flex-1 items-center justify-between gap-2 rounded-xl border border-[#E2D9CE] bg-[#FBF8F3] px-3 py-2 text-sm text-[#1F1C18]">
            <span className="truncate font-medium" title={normalizedUrl}>
              {normalizedUrl}
            </span>
            {onEditWebsite && (
              <button
                type="button"
                onClick={onEditWebsite}
                className="shrink-0 text-xs font-semibold text-[#1B4332] underline-offset-2 hover:underline"
              >
                Edit in Business profile
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={start}
            disabled={busy || running || !normalizedUrl || !permissionGranted}
            className="shrink-0 rounded-full bg-[#1B4332] px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
          >
            {busy ? "Starting…" : running ? "Scanning…" : job ? "Re-scan" : "Scan website"}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2D9CE] bg-[#FBF8F3] px-3 py-2.5 text-xs text-[#3D3833]">
          <span>Add your website URL in Business profile above to scan its pages.</span>
          <div className="flex items-center gap-2">
            {onEditWebsite && (
              <button
                type="button"
                onClick={onEditWebsite}
                className="rounded-full border border-[#1B4332] bg-white px-3 py-1 font-semibold text-[#1B4332] hover:bg-[#E8F3EC]"
              >
                Go to Website field
              </button>
            )}
            <button
              type="button"
              disabled
              className="shrink-0 rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-medium text-white opacity-50"
            >
              Scan website
            </button>
          </div>
        </div>
      )}

      <label className="flex min-h-11 cursor-pointer items-start gap-2.5 rounded-xl border border-[#E2D9CE] bg-[#FBF8F3] px-3 py-2 text-xs text-[#3D3833]">
        <input
          type="checkbox"
          checked={permissionGranted}
          disabled={busy || running}
          onChange={(e) => {
            setPermissionGranted(e.target.checked);
            if (e.target.checked) setError(null);
          }}
          className="mt-0.5 h-4 w-4 shrink-0 rounded border-[#C9BFB1] accent-[#1B4332] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
        />
        <span>
          I confirm I own this website or have permission from the business to crawl and index its public pages.
        </span>
      </label>

      {loadError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-3 py-2 text-xs text-[#9A3412]"
        >
          <span>{loadError}</span>
          <button
            type="button"
            onClick={() => void refresh()}
            className="rounded-full bg-white px-3 py-1 font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
          >
            Retry
          </button>
        </div>
      )}

      {error && (
        <p role="alert" className="text-xs text-[#9A3412]">
          {error}
        </p>
      )}
        </div>
      </AnimatedCollapse>

      {job && job.status === "done" && (pagesNotCrawled > 0 || showProducts) && (
        <div className="rounded-lg border border-[#E2D9CE] bg-[#FAF6EF] p-3 text-xs text-[#1F1C18]">
          {pagesNotCrawled > 0 ? (
            <>
              <p>
                {showProducts && productsRemaining > 0 ? (
                  <>
                    We found <strong>{totalPagesFound} pages</strong> (including{" "}
                    <strong>{job.products_available} products</strong>) on your website. Your{" "}
                    <strong className="capitalize">{status!.plan_tier}</strong> plan reads {limit} pages, so we added{" "}
                    <strong>{job.pages_done} pages</strong> and <strong>{status!.products_read} products</strong> —{" "}
                    <strong>{pagesNotCrawled} {pagesNotCrawled === 1 ? "page" : "pages"} were not crawled</strong>.
                  </>
                ) : (
                  <>
                    We found <strong>{totalPagesFound} pages</strong> on your website. Your{" "}
                    <strong className="capitalize">{status!.plan_tier}</strong> plan reads {limit} pages, so we added{" "}
                    <strong>{job.pages_done} pages</strong> and{" "}
                    <strong>{pagesNotCrawled} {pagesNotCrawled === 1 ? "page" : "pages"} were not crawled</strong>.
                  </>
                )}
                {status!.next_tier_label && status!.next_tier_page_limit
                  ? ` Upgrade to ${status!.next_tier_label} (${status!.next_tier_page_limit} pages) to read more.`
                  : showProducts && productsRemaining > 0
                    ? " Add the rest in the Products section below."
                    : ""}
              </p>
              {status!.next_tier && onUpgrade && (
                <button
                  type="button"
                  onClick={onUpgrade}
                  className="mt-2 rounded-md bg-[#1B4332] px-3 py-1.5 font-medium text-white"
                >
                  Upgrade to {status!.next_tier_label}
                </button>
              )}
            </>
          ) : (
            <p>
              {productsRemaining > 0 ? (
                <>
                  We read <strong>{job.pages_done} pages</strong> and added{" "}
                  <strong>{status!.products_read}</strong> of <strong>{job.products_available} products</strong> from your website.
                </>
              ) : (
                <>
                  All <strong>{totalPagesFound} pages</strong> (<strong>{job.products_available} products</strong>) from your website were added.
                </>
              )}
            </p>
          )}
        </div>
      )}

      {showControls && status && status.pages.length > 0 && (
        <div className="space-y-2">
          <button
            type="button"
            onClick={() => setShowPages((v) => !v)}
            aria-expanded={showPages}
            className="text-xs font-medium text-[#1B4332] underline-offset-2 hover:underline"
          >
            {showPages ? "Hide" : "Show"} scanned pages ({status.pages.length})
          </button>
          <AnimatedCollapse open={showPages}>
            <div className="space-y-2 pt-1">
              <input
                type="search"
                aria-label="Filter scanned pages"
                value={pageFilter}
                onChange={(e) => setPageFilter(e.target.value)}
                placeholder="Filter pages by title or URL"
                className="w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs focus:border-[#1B4332] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
              />
              <ul className="max-h-80 divide-y divide-[#EFE8DD] overflow-y-auto rounded-xl border border-[#E2D9CE] bg-white">
          {status.pages
            .filter((p) => {
              const q = pageFilter.trim().toLowerCase();
              return !q || `${p.title ?? ""} ${p.url}`.toLowerCase().includes(q);
            })
            .map((p) => {
            const excluded = p.status === "excluded";
            return (
              <li key={p.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-xs sm:flex-nowrap sm:gap-3">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-[#1F1C18]">{p.title || p.url}</p>
                  <p className="truncate text-[#6B645C]">{p.url}</p>
                  {p.error && <p className="truncate text-[#9A3412]">{p.error}</p>}
                </div>
                <span className="shrink-0 text-[#6B645C]">
                  {STATUS_LABEL[p.status] ?? p.status}
                  {p.status === "done" && p.chunks_count
                    ? ` · ${p.chunks_count} ${p.chunks_count === 1 ? "section" : "sections"}`
                    : ""}
                  {p.products_count ? ` · ${p.products_count} products` : ""}
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={!excluded}
                  aria-label={`${excluded ? "Include" : "Exclude"} ${p.title || p.url}`}
                  onClick={() => toggle(p.id, !excluded)}
                  className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${
                    excluded ? "bg-[#D6CCBE]" : "bg-[#1B4332]"
                  }`}
                >
                  <span
                    className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-all ${
                      excluded ? "left-0.5" : "left-4"
                    }`}
                  />
                </button>
              </li>
            );
          })}
              </ul>
            </div>
          </AnimatedCollapse>
        </div>
      )}
    </div>
  );
}
