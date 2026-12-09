"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type PublicQueueResponse } from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";
import {
  isCustomerApp,
  shouldShowApkDownloadPrompt,
  upsertSavedBusiness,
} from "@/lib/mobileApp";
import { OpenInAppBanner } from "@/components/OpenInAppBanner";

function formatHhmm12h(hhmm: string): string {
  const parts = hhmm.trim().split(":");
  if (parts.length < 2) return hhmm;
  const hour = Number(parts[0]);
  const minute = Number(parts[1]);
  if (!Number.isInteger(hour) || !Number.isInteger(minute) || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return hhmm;
  }
  const suffix = hour < 12 ? "AM" : "PM";
  const hour12 = hour % 12 || 12;
  return `${hour12}:${String(minute).padStart(2, "0")} ${suffix}`;
}

export default function PublicQueueTrackerPage() {
  const params = useParams<{ slug: string }>();
  const slug = typeof params?.slug === "string" ? params.slug : "";

  const [sessionKey, setSessionKey] = useState<string>("");
  const [phone, setPhone] = useState<string>("");
  const [name, setName] = useState<string>("");
  const [notes, setNotes] = useState<string>("");
  const [data, setData] = useState<PublicQueueResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inCustomerApp, setInCustomerApp] = useState(false);
  const [showAppPrompt, setShowAppPrompt] = useState(false);
  const [verifiedReturn, setVerifiedReturn] = useState<{
    url: string;
    siteName: string | null;
  } | null>(null);
  const [entrySource, setEntrySource] = useState<"whatsapp" | "web" | null>(null);

  useEffect(() => {
    const appMode = isCustomerApp();
    setInCustomerApp(appMode);
    setShowAppPrompt(shouldShowApkDownloadPrompt());

    if (typeof window === "undefined") return;
    try {
      const urlParams = new URLSearchParams(window.location.search);
      const handoffSession = urlParams.get("session")?.trim();
      const handoffPhone = urlParams.get("phone")?.trim();
      const handoffFrom = urlParams.get("from")?.trim().toLowerCase();
      const returnUrl = urlParams.get("return_url")?.trim();
      if (handoffFrom === "whatsapp" || handoffFrom === "web") {
        setEntrySource(handoffFrom);
        if (slug) {
          window.sessionStorage.setItem(`zl_queue_source_${slug}`, handoffFrom);
        }
      } else if (slug) {
        const savedSource = window.sessionStorage.getItem(`zl_queue_source_${slug}`);
        if (savedSource === "whatsapp" || savedSource === "web") {
          setEntrySource(savedSource);
        }
      }
      if (returnUrl && slug) {
        void api
          .validateReturnUrl(slug, returnUrl)
          .then((res) => {
            if (res.allowed && res.url) {
              setVerifiedReturn({ url: res.url, siteName: res.site_name });
            }
          })
          .catch(() => {
            // Ignore invalid return_url
          });
      }
      if (handoffSession) {
        setSessionKey(handoffSession);
      }
      if (handoffPhone) {
        if (slug) {
          window.localStorage.setItem(`zl_queue_phone_${slug}`, handoffPhone);
        }
        setPhone(handoffPhone);
        urlParams.delete("phone");
        const qs = urlParams.toString();
        const cleanUrl = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash}`;
        window.history.replaceState(null, "", cleanUrl);
      }
    } catch {
      // Ignore URL/storage restrictions
    }
  }, [slug]);

  useEffect(() => {
    if (!slug || typeof window === "undefined") return;
    const saved = window.localStorage.getItem(`zl_queue_phone_${slug}`);
    if (saved) setPhone(saved);
  }, [slug]);

  const load = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!slug) return;
      if (!opts?.silent) setLoading(true);
      try {
        let handoffPhone: string | undefined;
        let handoffSession: string | undefined;
        if (typeof window !== "undefined") {
          const urlParams = new URLSearchParams(window.location.search);
          handoffPhone = urlParams.get("phone")?.trim() || undefined;
          handoffSession = urlParams.get("session")?.trim() || undefined;
        }
        const savedPhone =
          handoffPhone ||
          (typeof window !== "undefined"
            ? window.localStorage.getItem(`zl_queue_phone_${slug}`) || undefined
            : undefined);
        const res = await api.getPublicQueue(slug, {
          session_key: sessionKey || handoffSession || undefined,
          phone: savedPhone,
        });
        setData(res);
        setSessionKey((prev) => prev || res.session_key);
        setError(null);
        upsertSavedBusiness({
          slug,
          business_name: res.business_name,
          business_category: "business",
          booking_enabled: true,
        });
      } catch (err) {
        if (!opts?.silent) {
          setError(err instanceof ApiError ? err.message : "Could not load live queue.");
        }
      } finally {
        if (!opts?.silent) setLoading(false);
      }
    },
    [slug, sessionKey]
  );

  useEffect(() => {
    void load();
  }, [load]);

  usePolling(() => load({ silent: true }), 8000, !!slug && !submitting);

  const handleRequestToken = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!slug || submitting || !name.trim() || !phone.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      await api.requestPublicToken(slug, {
        customer_name: name.trim(),
        customer_phone: phone.trim(),
        session_key: sessionKey || data?.session_key,
        notes: notes.trim() || undefined,
      });
      if (typeof window !== "undefined") {
        window.localStorage.setItem(`zl_queue_phone_${slug}`, phone.trim());
      }
      await load({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not request token.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading && !data) {
    return (
      <div className="mx-auto max-w-md px-4 py-16 text-center text-sm text-[#6B645C]">
        Loading live queue…
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="mx-auto max-w-md px-4 py-16 text-center">
        <p className="text-sm text-[#A33D1E]">{error}</p>
        {slug && (
          <Link
            href={`/b/${encodeURIComponent(slug)}?mode=chat`}
            className="mt-4 inline-flex items-center rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#143326]"
          >
            Open Assistant Chat
          </Link>
        )}
      </div>
    );
  }

  if (!data) return null;

  const isFromWhatsApp =
    entrySource === "whatsapp" ||
    (entrySource === null && data.my_token?.source === "whatsapp");
  const whatsappChatUrl = data.whatsapp_chat_url || null;

  return (
    <div className="mx-auto max-w-md px-4 py-8">
      {!inCustomerApp && showAppPrompt && (
        <div className="mb-4">
          <OpenInAppBanner
            variant="bar"
            deepLinkPath={`/q/${encodeURIComponent(slug)}`}
            deepLinkParams={{
              session: sessionKey || data.session_key || undefined,
              phone: phone.trim() || undefined,
            }}
            onDismiss={() => setShowAppPrompt(false)}
          />
        </div>
      )}

      <div className="mb-4 text-center">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-[#1B4332]">
          Live Queue
        </p>
        <h1 className="font-display text-2xl font-semibold text-[#1F1C18]">
          {data.business_name}
        </h1>
        <p className="mt-1 text-xs text-[#6B645C]">
          {data.session_label} · {data.queue_date}
        </p>
        <div className="mt-2 flex flex-wrap items-center justify-center gap-2">
          {verifiedReturn && (
            <a
              href={verifiedReturn.url}
              className="inline-flex items-center rounded-full border border-[#E5DEC9] bg-white px-3 py-1 text-xs font-medium text-[#1B4332] transition hover:bg-[#F8FBF9]"
            >
              ← Back to {verifiedReturn.siteName || "website"}
            </a>
          )}
          {inCustomerApp && (
            <Link
              href="/app"
              className="inline-flex items-center rounded-full border border-[#E5DEC9] bg-white px-3 py-1 text-xs font-medium text-[#1B4332] transition hover:bg-[#F8FBF9]"
            >
              ← All Businesses
            </Link>
          )}
          {isFromWhatsApp && whatsappChatUrl ? (
            <a
              href={whatsappChatUrl}
              className="inline-flex items-center rounded-full border border-[#E5DEC9] bg-white px-3 py-1 text-xs font-medium text-[#1B4332] transition hover:bg-[#F8FBF9]"
            >
              ← Open WhatsApp Chat
            </a>
          ) : (
            <Link
              href={`/b/${encodeURIComponent(slug)}?mode=chat`}
              className="inline-flex items-center rounded-full border border-[#E5DEC9] bg-white px-3 py-1 text-xs font-medium text-[#1B4332] transition hover:bg-[#F8FBF9]"
            >
              ← Open Assistant Chat
            </Link>
          )}
        </div>
      </div>

      {/* Session Picker */}
      {data.sessions.length > 1 && (
        <div className="mb-4 flex flex-wrap justify-center gap-1.5">
          {data.sessions.map((s) => (
            <button
              key={s.key}
              type="button"
              onClick={() => setSessionKey(s.key)}
              className={`rounded-full px-3 py-1 text-xs font-medium transition ${
                data.session_key === s.key
                  ? "bg-[#1B4332] text-white"
                  : "border border-[#E5DEC9] bg-white text-[#575049]"
              }`}
            >
              {s.label} ({formatHhmm12h(s.start)}–{formatHhmm12h(s.end)})
            </button>
          ))}
        </div>
      )}

      {/* Live Counter Card */}
      <div className="rounded-3xl border border-[#D4E2D9] bg-[#1B4332] p-6 text-center text-white shadow-sm">
        <p className="text-xs font-medium uppercase tracking-wider text-[#B7D7C5]">
          Now Serving Token
        </p>
        <div className="mt-2 font-mono text-5xl font-bold">
          {data.now_serving_number !== null ? `#${data.now_serving_number}` : "—"}
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2 rounded-2xl bg-[#143326] p-3 text-xs">
          <div>
            <p className="text-[#B7D7C5]">Waiting</p>
            <p className="mt-0.5 text-base font-semibold">{data.waiting_count}</p>
          </div>
          <div>
            <p className="text-[#B7D7C5]">Est. Wait</p>
            <p className="mt-0.5 text-base font-semibold">~{data.est_wait_minutes} min</p>
          </div>
        </div>
        {data.queue_paused && (
          <p className="mt-3 rounded-xl bg-[#C25934] px-3 py-1.5 text-xs font-medium">
            Queue is temporarily paused by reception
          </p>
        )}
      </div>

      {error && (
        <div className="mt-4 rounded-xl border border-[#F2C6B8] bg-[#FDF2EE] px-4 py-2.5 text-xs text-[#A33D1E]">
          {error}
        </div>
      )}

      {/* Patient's Own Token Status */}
      {data.my_token && (
        <div className="mt-4 rounded-2xl border border-[#D4E2D9] bg-white p-5 shadow-sm">
          {data.my_token.status === "pending_approval" ? (
            <div className="text-center">
              <span className="inline-block rounded-full bg-[#FEF6E6] px-3 py-1 text-xs font-semibold text-[#9A6312]">
                Pending Reception Approval
              </span>
              <p className="mt-2 text-sm text-[#1F1C18]">
                Your request is with reception. Your token number will appear here automatically
                once accepted.
              </p>
            </div>
          ) : data.my_token.status === "called" ? (
            <div className="text-center">
              <span className="inline-block rounded-full bg-[#E8F3EC] px-3 py-1 text-xs font-semibold text-[#1B4332]">
                It&apos;s Your Turn!
              </span>
              <p className="mt-2 font-mono text-3xl font-bold text-[#1B4332]">
                Token #{data.my_token.token_number}
              </p>
              <p className="mt-1 text-xs text-[#6B645C]">Please proceed to reception now.</p>
            </div>
          ) : data.my_token.status === "waiting" ? (
            <div className="text-center">
              <p className="text-xs font-medium uppercase tracking-wider text-[#6B645C]">
                Your Confirmed Token
              </p>
              <p className="mt-1 font-mono text-3xl font-bold text-[#1B4332]">
                #{data.my_token.token_number}
              </p>
              <p className="mt-2 text-sm font-medium text-[#1F1C18]">
                {data.my_token.people_ahead === 0
                  ? "You are next!"
                  : `${data.my_token.people_ahead} ${data.my_token.people_ahead === 1 ? "person" : "people"} ahead · ~${data.my_token.est_wait_minutes} min`}
              </p>
            </div>
          ) : (
            <div className="text-center text-xs text-[#6B645C]">
              Token #{data.my_token.token_number ?? "—"} status: {data.my_token.status}
            </div>
          )}
          {(data.my_token.customer_name || data.my_token.notes || data.my_token.duration_minutes) && (
            <div className="mt-4 border-t border-[#EFECE6] pt-3 text-left text-xs text-[#4A453E]">
              {data.my_token.customer_name && (
                <p>
                  <span className="font-semibold text-[#1F1C18]">Name:</span>{" "}
                  {data.my_token.customer_name}
                </p>
              )}
              {data.my_token.duration_minutes &&
                !(data.my_token.notes || "").toLowerCase().includes("duration") && (
                  <p className="mt-1">
                    <span className="font-semibold text-[#1F1C18]">Duration:</span>{" "}
                    {data.my_token.duration_minutes} min
                  </p>
                )}
              {data.my_token.notes && (
                <p className="mt-1 whitespace-pre-line">{data.my_token.notes}</p>
              )}
            </div>
          )}
        </div>
      )}

      {/* Request Token Form */}
      {(!data.my_token ||
        ["served", "skipped", "cancelled"].includes(data.my_token.status)) && (
        <form
          onSubmit={handleRequestToken}
          className="mt-4 space-y-3 rounded-2xl border border-[#E5DEC9] bg-white p-5 shadow-sm"
        >
          <h2 className="text-sm font-semibold text-[#1F1C18]">Book a Token from Home</h2>
          <p className="text-xs text-[#6B645C]">
            Enter your name and mobile number. Reception will approve and send your token number.
          </p>
          <input
            type="text"
            required
            placeholder="Your full name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-xl border border-[#E5DEC9] px-3 py-2.5 text-sm"
          />
          <input
            type="tel"
            required
            placeholder="10-digit WhatsApp / mobile number"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            className="w-full rounded-xl border border-[#E5DEC9] px-3 py-2.5 text-sm"
          />
          <input
            type="text"
            placeholder="Reason / visit note (optional)"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="w-full rounded-xl border border-[#E5DEC9] px-3 py-2.5 text-sm"
          />
          <button
            type="submit"
            disabled={submitting || data.queue_paused}
            className="w-full rounded-xl bg-[#1B4332] py-3 text-sm font-semibold text-white transition hover:bg-[#143326] disabled:opacity-50"
          >
            {submitting ? "Requesting…" : "Request Token"}
          </button>
        </form>
      )}
    </div>
  );
}
