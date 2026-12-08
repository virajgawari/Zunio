"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { api, ApiError, type Tenant } from "@/lib/api";

function parseOriginLabel(rawUri: string): string | null {
  try {
    const u = new URL(rawUri);
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    return u.origin;
  } catch {
    return null;
  }
}

function ZeroLeakMark() {
  return (
    <span className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[#1B4332] text-white shadow-xs">
      <svg className="h-5 w-5" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
        <path
          d="M10 2.5C6.5 2.5 3.5 5.5 3.5 9c0 4.5 6.5 8.5 6.5 8.5s6.5-4 6.5-8.5c0-3.5-3-6.5-6.5-6.5z"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="10" cy="9" r="2.2" fill="currentColor" stroke="none" />
      </svg>
    </span>
  );
}

function ConnectContent() {
  const searchParams = useSearchParams();
  const redirectUri = (searchParams.get("redirect_uri") ?? "").trim();
  const codeChallenge = (searchParams.get("code_challenge") ?? "").trim();
  const method = (searchParams.get("code_challenge_method") ?? "S256").trim();
  const siteNameParam = (searchParams.get("site_name") ?? "").trim();
  const state = (searchParams.get("state") ?? "").trim();

  const origin = useMemo(() => parseOriginLabel(redirectUri), [redirectUri]);
  const paramsValid =
    Boolean(origin) && codeChallenge.length >= 43 && method === "S256";

  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    api
      .me()
      .then((res) => {
        if (!active) return;
        setTenant(res);
      })
      .catch(() => {
        if (!active) return;
        setTenant(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const currentUrl =
    typeof window !== "undefined"
      ? `${window.location.pathname}${window.location.search}`
      : "/connect";

  const handleApprove = async () => {
    if (!paramsValid || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.authorizeOAuth({
        redirect_uri: redirectUri,
        code_challenge: codeChallenge,
        code_challenge_method: "S256",
        site_name: siteNameParam || undefined,
        state: state || undefined,
      });
      window.location.assign(res.redirect_to);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Could not authorize website connection."
      );
      setSubmitting(false);
    }
  };

  return (
    <main className="relative flex min-h-[75vh] items-center justify-center overflow-hidden bg-[#F6F3EE] px-4 py-12 text-[#1F1C18]">
      <div aria-hidden="true" className="pointer-events-none absolute -left-24 -top-24 h-72 w-72 sm:h-96 sm:w-96">
        <div className="blob-drift h-full w-full rounded-full bg-[#74C69D]/20 blur-3xl" />
      </div>
      <div aria-hidden="true" className="pointer-events-none absolute -bottom-24 -right-24 h-64 w-64 sm:h-96 sm:w-96">
        <div className="blob-drift-b h-full w-full rounded-full bg-[#C25934]/15 blur-3xl" />
      </div>

      <section className="card-elevated relative w-full max-w-md rounded-3xl p-6 sm:p-8">
        <div className="flex items-center gap-3">
          <ZeroLeakMark />
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-[#C25934]">
              Connect ZeroLeak · OAuth 2.1
            </p>
            <h1 className="font-display text-xl font-semibold tracking-tight text-[#1F1C18]">
              Authorize Website Integration
            </h1>
          </div>
        </div>

        {!paramsValid ? (
          <div className="mt-6 rounded-2xl border border-[#F2D0C4] bg-[#FDF2EE] p-4 text-xs leading-relaxed text-[#9E3F1E]">
            <p className="font-semibold">Invalid connection request</p>
            <p className="mt-1.5">
              This link is missing a valid <code className="rounded bg-white/80 px-1 py-0.5 font-mono text-[11px]">redirect_uri</code> or PKCE{" "}
              <code className="rounded bg-white/80 px-1 py-0.5 font-mono text-[11px]">code_challenge</code> (S256). Start the connection from your
              website&apos;s Connect ZeroLeak button.
            </p>
          </div>
        ) : loading ? (
          <div role="status" className="mt-6 rounded-2xl border border-[#EFE9E0] bg-[#FAF8F5] p-6 text-center text-xs text-[#6B645C]">
            Checking your ZeroLeak business session…
          </div>
        ) : !tenant ? (
          <div className="mt-6 space-y-4">
            <div className="rounded-2xl border border-[#E6DFD5] bg-[#FAF8F5] p-4 text-xs text-[#575049]">
              <p className="font-semibold text-[#1F1C18]">
                Website requesting access:
              </p>
              <p className="mt-1.5 break-all font-mono text-[11px] font-medium text-[#1B4332]">
                {siteNameParam ? `${siteNameParam} (${origin})` : origin}
              </p>
              <p className="mt-2.5 leading-relaxed">
                Sign in with your ZeroLeak business account to connect this
                website seamlessly.
              </p>
            </div>
            <div className="flex flex-col gap-2.5">
              <Link
                href={`/login?next=${encodeURIComponent(currentUrl)}`}
                className="inline-flex h-11 items-center justify-center rounded-xl bg-[#1B4332] px-4 text-sm font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98]"
              >
                Sign in to ZeroLeak
              </Link>
              <Link
                href="/onboarding"
                className="inline-flex h-11 items-center justify-center rounded-xl border border-[#E2D9CE] bg-white px-4 text-sm font-semibold text-[#1F1C18] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
              >
                Register a new business
              </Link>
            </div>
          </div>
        ) : (
          <div className="mt-6 space-y-5">
            <div className="divide-y divide-[#EFE9E0] rounded-2xl border border-[#E6DFD5] bg-[#FAF8F5] px-4 text-xs">
              <div className="flex items-center justify-between gap-3 py-3">
                <span className="text-[#6B645C]">Business</span>
                <span className="font-semibold text-[#1F1C18]">
                  {tenant.business_name}
                </span>
              </div>
              <div className="flex items-center justify-between gap-3 py-3">
                <span className="shrink-0 text-[#6B645C]">Website</span>
                <span className="truncate font-mono text-[11px] font-semibold text-[#1B4332]">
                  {siteNameParam ? `${siteNameParam} (${origin})` : origin}
                </span>
              </div>
            </div>

            <ul className="space-y-2.5 text-xs leading-relaxed text-[#575049]">
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#E8F3EC] text-[10px] font-bold text-[#1B4332]">
                  ✓
                </span>
                <span>
                  Visitors can book appointments or request queue tokens right
                  on <strong className="text-[#1F1C18]">{siteNameParam || origin}</strong>.
                </span>
              </li>
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#E8F3EC] text-[10px] font-bold text-[#1B4332]">
                  ✓
                </span>
                <span>
                  Full details, live queue tracking, and AI chat open on ZeroLeak.
                </span>
              </li>
              <li className="flex items-start gap-2.5">
                <span className="mt-0.5 inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#E8F3EC] text-[10px] font-bold text-[#1B4332]">
                  ✓
                </span>
                <span>
                  Your reception and owner dashboard on ZeroLeak receive every
                  booking automatically.
                </span>
              </li>
            </ul>

            {error && (
              <div role="alert" className="rounded-xl border border-[#F2D0C4] bg-[#FDF2EE] px-3.5 py-2.5 text-xs font-medium text-[#9E3F1E]">
                {error}
              </div>
            )}

            <div className="flex gap-2.5 pt-1">
              <a
                href={origin ?? "/dashboard"}
                className="inline-flex h-11 flex-1 items-center justify-center rounded-xl border border-[#E2D9CE] bg-white px-4 text-sm font-semibold text-[#575049] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
              >
                Cancel
              </a>
              <button
                type="button"
                disabled={submitting}
                onClick={handleApprove}
                className="inline-flex h-11 flex-1 items-center justify-center rounded-xl bg-[#1B4332] px-4 text-sm font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98] disabled:opacity-60"
              >
                {submitting ? "Connecting…" : "Connect Website"}
              </button>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

export default function ConnectPage() {
  return (
    <Suspense
      fallback={
        <main className="flex min-h-[75vh] items-center justify-center bg-[#F6F3EE] px-4 py-12 text-center text-xs text-[#6B645C]">
          Loading…
        </main>
      }
    >
      <ConnectContent />
    </Suspense>
  );
}
