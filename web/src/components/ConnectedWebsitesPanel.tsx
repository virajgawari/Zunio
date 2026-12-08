"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";

interface WebsiteConnection {
  id: string;
  site_name: string;
  origin: string;
  publishable_key_prefix: string;
  is_active: boolean;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

function formatDateLabel(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" }).format(d);
}

export function ConnectedWebsitesPanel({ tenantId }: { tenantId: string }) {
  const [connections, setConnections] = useState<WebsiteConnection[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [siteName, setSiteName] = useState("");
  const [originUrl, setOriginUrl] = useState("");
  const [creating, setCreating] = useState(false);
  const [newKey, setNewKey] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [appOrigin, setAppOrigin] = useState("");

  useEffect(() => {
    if (typeof window !== "undefined") {
      setAppOrigin(window.location.origin);
    }
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listWebsiteConnections(tenantId);
      setConnections(res.connections);
      setError(null);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not load connected websites."
      );
    } finally {
      setLoading(false);
    }
  }, [tenantId]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!siteName.trim() || !originUrl.trim() || creating) return;
    setCreating(true);
    setError(null);
    try {
      const res = await api.createWebsiteConnection(tenantId, {
        site_name: siteName.trim(),
        origin: originUrl.trim(),
      });
      setNewKey(res.publishable_key);
      setSiteName("");
      setOriginUrl("");
      await load();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not connect website."
      );
    } finally {
      setCreating(false);
    }
  };

  const handleRevoke = async (connectionId: string) => {
    setError(null);
    try {
      await api.revokeWebsiteConnection(tenantId, connectionId);
      await load();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not revoke connection."
      );
    }
  };

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((p) => (p === id ? null : p)), 2000);
    } catch {
      // Ignore clipboard failures
    }
  };

  const widgetSnippet = newKey
    ? `<script src="${appOrigin || "https://your-zeroleak-domain"}/booking-widget.js" data-key="${newKey}" async></script>`
    : null;

  return (
    <div className="mt-5 space-y-5">
      <section className="card-elevated rounded-3xl p-5 sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[#E8F3EC] px-2.5 py-0.5 text-[11px] font-semibold text-[#1B4332]">
              Self-Serve Integration
            </span>
            <h2 className="font-display mt-2 text-lg font-semibold text-[#1F1C18]">
              Connect Your Website
            </h2>
            <p className="mt-1 max-w-2xl text-xs leading-relaxed text-[#6B645C]">
              Accept bookings or token requests directly on your own website. Visitors are handed off to ZeroLeak for live queue tracking and AI chat, while reception manages everything here.
            </p>
          </div>
        </div>

        <form
          onSubmit={handleCreate}
          className="mt-5 grid items-end gap-3 sm:grid-cols-[1fr_1.4fr_auto]"
        >
          <div>
            <label htmlFor="website-name-input" className="block text-[11px] font-semibold text-[#575049]">
              Website name
            </label>
            <input
              id="website-name-input"
              type="text"
              value={siteName}
              onChange={(e) => setSiteName(e.target.value)}
              placeholder="Website name (e.g. Clinic Main Site)"
              required
              className="mt-1.5 h-11 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 text-sm text-[#1F1C18] placeholder:text-[#8A8177] transition-colors focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/25"
            />
          </div>
          <div>
            <label htmlFor="website-origin-input" className="block text-[11px] font-semibold text-[#575049]">
              Website origin URL
            </label>
            <input
              id="website-origin-input"
              type="text"
              value={originUrl}
              onChange={(e) => setOriginUrl(e.target.value)}
              placeholder="https://yourclinic.com"
              required
              className="mt-1.5 h-11 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 font-mono text-xs text-[#1F1C18] placeholder:font-sans placeholder:text-sm placeholder:text-[#8A8177] transition-colors focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/25"
            />
          </div>
          <button
            type="submit"
            disabled={creating}
            className="inline-flex h-11 items-center justify-center rounded-xl bg-[#1B4332] px-5 text-xs font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98] disabled:opacity-60"
          >
            {creating ? "Generating…" : "Generate Key"}
          </button>
        </form>

        {error && (
          <div role="alert" className="mt-4 rounded-xl border border-[#F2D0C4] bg-[#FDF2EE] px-3.5 py-2.5 text-xs font-medium text-[#9E3F1E]">
            {error}
          </div>
        )}

        {newKey && widgetSnippet && (
          <div className="mt-5 rounded-2xl border border-[#CBE4D4] bg-[#F2F9F5] p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold text-[#1B4332]">
                Website connected! Copy your publishable key &amp; booking snippet now (shown once):
              </p>
              <span className="rounded-full bg-white px-2.5 py-0.5 text-[10px] font-semibold text-[#1B4332] ring-1 ring-inset ring-[#CBE4D4]">
                Origin-locked
              </span>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <code className="rounded-lg border border-[#CBE4D4] bg-white px-3 py-1.5 font-mono text-xs text-[#1F1C18]">
                {newKey}
              </code>
              <button
                type="button"
                onClick={() => handleCopy("key", newKey)}
                className="rounded-lg border border-[#CBE4D4] bg-white px-3 py-1.5 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#E8F3EC]"
              >
                {copiedId === "key" ? "Copied ✓" : "Copy Key"}
              </button>
            </div>

            <p className="mt-4 text-[11px] font-medium text-[#575049]">
              Drop-in booking script (paste before <code className="rounded bg-white px-1 py-0.5 font-mono text-[10px]">&lt;/body&gt;</code> or add{" "}
              <code className="rounded bg-white px-1 py-0.5 font-mono text-[10px]">&lt;div data-zeroleak-booking&gt;&lt;/div&gt;</code>):
            </p>
            <div className="mt-1.5 flex items-center justify-between gap-3 rounded-xl bg-[#1F1C18] p-3 text-[#F6F3EE]">
              <code className="scroll-warm overflow-x-auto font-mono text-[11px] leading-relaxed">
                {widgetSnippet}
              </code>
              <button
                type="button"
                onClick={() => handleCopy("snippet", widgetSnippet)}
                className="shrink-0 rounded-lg bg-[#2D6A4F] px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#1B4332]"
              >
                {copiedId === "snippet" ? "Copied ✓" : "Copy"}
              </button>
            </div>
          </div>
        )}
      </section>

      <section className="card-elevated rounded-3xl p-5 sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#EFE9E0] pb-4">
          <div>
            <h3 className="font-display text-base font-semibold text-[#1F1C18]">
              Connected Websites
            </h3>
            <p className="mt-0.5 text-xs text-[#6B645C]">
              Manage active publishable keys or revoke access at any time.
            </p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#E6DFD5] bg-[#FAF8F5] px-3 py-1 text-[11px] text-[#6B645C]">
            <span>OAuth URL:</span>
            <code className="font-mono font-medium text-[#1F1C18]">{appOrigin || ""}/connect</code>
          </span>
        </div>

        {loading ? (
          <div className="mt-4 space-y-3" role="status">
            <div className="h-14 animate-pulse rounded-2xl bg-[#F3EEE6]" />
            <div className="h-14 animate-pulse rounded-2xl bg-[#F3EEE6]/70" />
          </div>
        ) : connections.length === 0 ? (
          <div className="mt-5 rounded-2xl border border-dashed border-[#DFD7CA] bg-[#FCFBF9] p-6 text-center">
            <p className="text-xs font-medium text-[#575049]">
              No websites connected yet.
            </p>
            <p className="mt-1 text-xs text-[#6B645C]">
              Generate a key above or use ZeroLeak&apos;s OAuth Connect flow from your website.
            </p>
          </div>
        ) : (
          <div className="mt-2 divide-y divide-[#EFE9E0]">
            {connections.map((c) => {
              const created = formatDateLabel(c.created_at);
              const lastUsed = formatDateLabel(c.last_used_at);
              return (
                <div
                  key={c.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-3.5 transition-colors"
                >
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-[#1F1C18]">
                        {c.site_name}
                      </span>
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${
                          c.is_active
                            ? "bg-[#E8F3EC] text-[#1B4332]"
                            : "bg-[#F1ECE4] text-[#6B645C]"
                        }`}
                      >
                        <span
                          aria-hidden="true"
                          className={`h-1.5 w-1.5 rounded-full ${
                            c.is_active ? "bg-[#2D6A4F]" : "bg-[#9E9589]"
                          }`}
                        />
                        {c.is_active ? "Active" : "Revoked"}
                      </span>
                    </div>
                    <p className="mt-1 truncate font-mono text-[11px] text-[#575049]">
                      {c.origin} · Key: {c.publishable_key_prefix}…
                    </p>
                    {(created || lastUsed) && (
                      <p className="mt-0.5 text-[11px] text-[#7D756B]">
                        {created ? `Connected ${created}` : ""}
                        {created && lastUsed ? " · " : ""}
                        {lastUsed ? `Last active ${lastUsed}` : ""}
                      </p>
                    )}
                  </div>
                  {c.is_active && (
                    <button
                      type="button"
                      onClick={() => handleRevoke(c.id)}
                      className="inline-flex min-h-9 items-center rounded-xl border border-[#F2D0C4] bg-[#FDF2EE] px-3.5 py-1.5 text-xs font-semibold text-[#9E3F1E] transition-colors hover:bg-[#FBE4DC] active:scale-[0.98]"
                    >
                      Revoke
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
