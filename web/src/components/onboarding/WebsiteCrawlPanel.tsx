"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type CrawlStatus } from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";
import { safeUrl } from "@/lib/safeUrl";

const inputClass =
  "block w-full rounded-md border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none";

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
  initialUrl,
  pageLimit,
  onChanged,
  onUpgrade,
}: {
  tenantId: string;
  initialUrl?: string | null;
  pageLimit?: number;
  onChanged?: () => void;
  onUpgrade?: () => void;
}) {
  const [url, setUrl] = useState(initialUrl ?? "");
  const [status, setStatus] = useState<CrawlStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.getCrawlStatus(tenantId));
    } catch {
      /* transient polling error: keep last status */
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
    const safe = safeUrl(url.trim());
    if (!safe) {
      setError("Enter a full website address starting with http:// or https://");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setStatus(await api.startCrawl(tenantId, safe));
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

  const found = job?.pages_found ?? 0;
  const done = (job?.pages_done ?? 0) + (job?.pages_failed ?? 0);
  const pct = found > 0 ? Math.min(100, Math.round((done / found) * 100)) : 0;

  // Once a scan has finished its data lives in the knowledge base, so the scan
  // controls collapse to a one-line summary until the owner wants to re-scan.
  const finished = !!job && !running && job.status === "done";
  const showControls = !finished || manage;

  return (
    <div className="space-y-3">
      {finished && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#CBE4D3] bg-[#E8F3EC] px-3 py-2 text-xs text-[#1B4332]">
          <span>
            ✓ Website scanned · <strong>{job!.pages_done}</strong> pages added
            {job!.pages_failed ? `, ${job!.pages_failed} failed` : ""}
          </span>
          <button
            type="button"
            onClick={() => setManage((v) => !v)}
            aria-expanded={manage}
            className="font-semibold underline-offset-2 hover:underline"
          >
            {manage ? "Hide scan details" : "Re-scan / manage pages"}
          </button>
        </div>
      )}
      {showControls && (<>
      <p className="text-xs text-[#6B6358]">
        We read up to <strong>{limit}</strong> pages of your website on your plan, in the background.
        Replies never wait for this.
      </p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <input
          type="url"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="https://yourbusiness.com"
          className={inputClass}
        />
        <button
          type="button"
          onClick={start}
          disabled={busy || running || !url.trim()}
          className="shrink-0 rounded-md bg-[#1B4332] px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {busy ? "Starting…" : running ? "Scanning…" : job ? "Re-scan" : "Scan website"}
        </button>
      </div>

      {error && <p className="text-xs text-red-700">{error}</p>}

      {job && !finished && (
        <div className="space-y-1">
          <div className="h-2 overflow-hidden rounded-full bg-[#EFE8DD]">
            <div className="h-full bg-[#1B4332] transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="text-xs text-[#6B6358]">
            {running
              ? `Reading pages… ${done} of ${found}`
              : job.status === "done"
                ? `Finished: ${job.pages_done} pages added${job.pages_failed ? `, ${job.pages_failed} failed` : ""}.`
                : job.status === "failed"
                  ? `Scan failed${job.error ? `: ${job.error}` : "."}`
                  : "Scan cancelled."}
          </p>
        </div>
      )}


      </>)}

      {job && job.status === "done" && job.products_available > 0 && (
        <div className="rounded-lg border border-[#E2D9CE] bg-[#FAF6EF] p-3 text-xs text-[#1F1C18]">
          {job.products_available > status!.products_read ? (
            <>
              <p>
                We found <strong>{job.products_available} products</strong> on your website. Your{" "}
                <strong className="capitalize">{status!.plan_tier}</strong> plan reads {limit} pages, so we
                added your key pages and <strong>{status!.products_read} products</strong>.
                {status!.next_tier_label && status!.next_tier_page_limit
                  ? ` Upgrade to ${status!.next_tier_label} (${status!.next_tier_page_limit} pages) to read more.`
                  : " Add the rest from the Products tab."}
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
              All <strong>{job.products_available} products</strong> from your website were added.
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
          {showPages && (
            <>
              <input
                type="search"
                value={pageFilter}
                onChange={(e) => setPageFilter(e.target.value)}
                placeholder="Filter pages by title or URL"
                className="w-full rounded-md border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs"
              />
              <ul className="max-h-80 divide-y divide-[#EFE8DD] overflow-y-auto rounded-lg border border-[#E2D9CE] bg-white">
          {status.pages
            .filter((p) => {
              const q = pageFilter.trim().toLowerCase();
              return !q || `${p.title ?? ""} ${p.url}`.toLowerCase().includes(q);
            })
            .map((p) => {
            const excluded = p.status === "excluded";
            return (
              <li key={p.id} className="flex items-center gap-3 px-3 py-2 text-xs">
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-[#1F1C18]">{p.title || p.url}</p>
                  <p className="truncate text-[#6B6358]">{p.url}</p>
                  {p.error && <p className="truncate text-red-700">{p.error}</p>}
                </div>
                <span className="shrink-0 text-[#6B6358]">
                  {STATUS_LABEL[p.status] ?? p.status}
                  {p.status === "done" && p.chunks_count ? ` · ${p.chunks_count} chunks` : ""}
                  {p.products_count ? ` · ${p.products_count} products` : ""}
                </span>
                <button
                  type="button"
                  role="switch"
                  aria-checked={!excluded}
                  aria-label={excluded ? "Include page" : "Exclude page"}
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
            </>
          )}
        </div>
      )}
    </div>
  );
}
