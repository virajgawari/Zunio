"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { api, ApiError, type Tenant } from "@/lib/api";

function formatCategory(category: string): string {
  switch (category.toLowerCase()) {
    case "clinic":
      return "Dental & Medical Clinic";
    case "salon":
      return "Hair & Beauty Salon";
    case "spa":
      return "Wellness Spa";
    case "consultant":
      return "Independent Consultant";
    default:
      return category.trim().replace(/\b\w/g, (c) => c.toUpperCase());
  }
}

function businessInitials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

export default function TenantLauncher() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadTenants = useCallback(async () => {
    setLoadError(null);
    setLoaded(false);
    try {
      const list = await api.listTenants();
      setTenants(list);
    } catch (err) {
      setTenants([]);
      setLoadError(
        err instanceof ApiError ? err.message : "Could not load your businesses. Please try again."
      );
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void loadTenants();
  }, [loadTenants]);

  const reduce = useReducedMotion();
  const primaryTenant = tenants[0] ?? null;
  const otherTenants = tenants.slice(1);

  return (
    <motion.main
      initial={reduce ? false : { opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5, ease: "easeOut" }}
      className="mx-auto max-w-6xl px-5 py-9 sm:px-8"
    >
      {/* Clean Airy Greeting Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-[#C25934]">
            Front Desk Concierge
          </p>
          <h1 className="font-display mt-1 text-3xl font-semibold tracking-tight text-[#1F1C18] sm:text-4xl">
            Good to see you.
          </h1>
          <p className="mt-1.5 text-sm text-[#6B645C]">
            Your AI receptionist replies in seconds, quotes only verified prices, and books slots
            24/7.
          </p>
        </div>
        {primaryTenant && (
          <Link
            href={`/dashboard?tenant=${primaryTenant.id}`}
            className="rounded-full bg-[#1B4332] px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326]"
          >
            Open Customer Inbox &rarr;
          </Link>
        )}
      </div>

      {/* Asymmetric Bento Grid (7 + 5) */}
      <div className="mt-8 grid gap-5 lg:grid-cols-12">
        {/* Primary Feature Bento Card (7 cols) */}
        <section className="relative flex flex-col justify-between overflow-hidden rounded-3xl bg-[#1B4332] p-7 text-white shadow-[0_20px_44px_-26px_rgba(27,67,50,0.7)] lg:col-span-7">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-16 -top-16 h-64 w-64 rounded-full bg-[#2D6A4F]/60 blur-3xl"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-20 left-1/3 h-48 w-48 rounded-full bg-[#C25934]/25 blur-3xl"
          />

          {!loaded ? (
            <div className="relative py-12 text-sm text-[#D8F3DC]/80">Loading your front desk…</div>
          ) : loadError ? (
            <div role="alert" className="relative flex flex-col justify-between py-2">
              <div>
                <span className="inline-flex items-center gap-2 rounded-full bg-white/12 px-3 py-1 text-xs font-medium text-[#F5C2B4]">
                  Connection issue
                </span>
                <h2 className="font-display mt-4 text-2xl font-semibold text-white">
                  Could not load your front desk
                </h2>
                <p className="mt-2 max-w-md text-sm leading-relaxed text-[#D8F3DC]/85">
                  {loadError}
                </p>
              </div>
              <div className="mt-7 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => void loadTenants()}
                  className="inline-flex min-h-11 items-center rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-[#1B4332] hover:bg-[#F6F3EE]"
                >
                  Retry
                </button>
              </div>
            </div>
          ) : primaryTenant ? (
            <>
              <div className="relative">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="inline-flex items-center gap-2 rounded-full bg-white/12 px-3 py-1 text-xs font-medium text-[#D8F3DC] ring-1 ring-inset ring-white/15">
                    <span className="h-1.5 w-1.5 rounded-full bg-[#74C69D]" />
                    {primaryTenant.automation_mode === "autopilot"
                      ? "Auto-Reply Active"
                      : "Draft Mode (Review Before Sending)"}
                  </span>
                  <span className="text-xs text-[#D8F3DC]/75">
                    {formatCategory(primaryTenant.business_category)}
                  </span>
                </div>

                <div className="mt-6 flex items-center gap-4">
                  <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-white/15 font-display text-lg font-semibold text-white ring-1 ring-inset ring-white/20">
                    {businessInitials(primaryTenant.business_name)}
                  </div>
                  <div className="min-w-0">
                    <h2 className="font-display text-xl font-semibold leading-snug text-white sm:text-2xl">
                      {primaryTenant.business_name}
                    </h2>
                    {primaryTenant.public_slug && (
                      <p className="mt-0.5 truncate font-mono text-xs text-[#B7E4C7]">
                        Booking link: /b/{primaryTenant.public_slug}
                      </p>
                    )}
                  </div>
                </div>
              </div>

              <div className="relative mt-8 flex flex-wrap items-center gap-2.5 pt-6 border-t border-white/12">
                <Link
                  href={`/dashboard?tenant=${primaryTenant.id}`}
                  className="rounded-full bg-white px-5 py-2 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#F6F3EE]"
                >
                  Customer Inbox
                </Link>
                <Link
                  href={`/chat?tenant=${primaryTenant.id}`}
                  className="rounded-full bg-white/12 px-4 py-2 text-xs font-semibold text-white ring-1 ring-inset ring-white/20 transition-colors hover:bg-white/20"
                >
                  Test Chat
                </Link>
                {primaryTenant.public_slug && (
                  <Link
                    href={`/b/${primaryTenant.public_slug}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded-full bg-white/12 px-4 py-2 text-xs font-semibold text-[#D8F3DC] ring-1 ring-inset ring-white/20 transition-colors hover:bg-white/20"
                  >
                    Customer Booking Page ↗
                  </Link>
                )}
              </div>
            </>
          ) : (
            <div className="relative flex flex-col justify-between py-2">
              <div>
                <span className="inline-flex items-center gap-2 rounded-full bg-white/12 px-3 py-1 text-xs font-medium text-[#D8F3DC]">
                  3-Minute Setup
                </span>
                <h2 className="font-display mt-4 text-2xl font-semibold text-white">
                  Set up your clinic, salon, or studio
                </h2>
                <p className="mt-2 max-w-md text-sm leading-relaxed text-[#D8F3DC]/85">
                  Add your open hours and price list once to get a live booking page and printable
                  reception QR standee.
                </p>
              </div>
              <div className="mt-7 flex flex-wrap items-center gap-3">
                <Link
                  href="/onboarding"
                  className="inline-flex min-h-11 items-center rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-[#1B4332] hover:bg-[#F6F3EE]"
                >
                  Start Setup &rarr;
                </Link>
              </div>
            </div>
          )}
        </section>

        {/* Right Quick-Launch Checklist Bento Card (5 cols) */}
        <section className="card-elevated flex flex-col justify-between rounded-3xl p-6 lg:col-span-5">
          <div>
            <h2 className="font-display text-lg font-semibold text-[#1F1C18]">
              Quick Start Checklist
            </h2>
            <p className="mt-0.5 text-xs text-[#6B645C]">
              Everything you need to start taking bookings today.
            </p>

            <ol className="mt-5 divide-y divide-[#EFEAE2]">
              <li className="py-3 first:pt-0">
                <Link
                  href={primaryTenant ? `/onboarding?tenant=${primaryTenant.id}` : "/onboarding"}
                  className="group flex items-start justify-between gap-3"
                >
                  <div>
                    <p className="flex items-center gap-2 text-xs font-semibold text-[#1F1C18] group-hover:text-[#1B4332]">
                      <span>1. Add prices &amp; open hours</span>
                      {primaryTenant && (
                        <span className="rounded-full bg-[#E8F3EC] px-2 py-0.5 text-[10px] font-semibold text-[#1B4332]">
                          ✓ Done
                        </span>
                      )}
                    </p>
                    <p className="mt-0.5 text-xs text-[#6B645C]">
                      Paste or upload your rate card so prices are always verified.
                    </p>
                  </div>
                  <span className="mt-0.5 text-xs font-semibold text-[#1B4332]">&rarr;</span>
                </Link>
              </li>

              <li className="py-3">
                <Link
                  href={primaryTenant ? `/chat?tenant=${primaryTenant.id}` : "/chat"}
                  className="group flex items-start justify-between gap-3"
                >
                  <div>
                    <p className="text-xs font-semibold text-[#1F1C18] group-hover:text-[#1B4332]">
                      2. Preview your AI receptionist
                    </p>
                    <p className="mt-0.5 text-xs text-[#6B645C]">
                      Ask a price or booking question in English, Hindi, or Marathi.
                    </p>
                  </div>
                  <span className="mt-0.5 text-xs font-semibold text-[#1B4332]">&rarr;</span>
                </Link>
              </li>

              <li className="py-3 last:pb-0">
                <Link
                  href={primaryTenant ? `/dashboard?tenant=${primaryTenant.id}` : "/dashboard"}
                  className="group flex items-start justify-between gap-3"
                >
                  <div>
                    <p className="flex items-center gap-2 text-xs font-semibold text-[#1F1C18] group-hover:text-[#1B4332]">
                      <span>3. Print QR standee &amp; share link</span>
                      {primaryTenant?.public_slug && (
                        <span className="rounded-full bg-[#E8F3EC] px-2 py-0.5 text-[10px] font-semibold text-[#1B4332]">
                          ✓ Done
                        </span>
                      )}
                    </p>
                    <p className="mt-0.5 text-xs text-[#6B645C]">
                      Open Customer Inbox to grab your counter QR &amp; Instagram bio link.
                    </p>
                  </div>
                  <span className="mt-0.5 text-xs font-semibold text-[#1B4332]">&rarr;</span>
                </Link>
              </li>
            </ol>
          </div>
        </section>
      </div>

      {/* Additional Businesses (only shown if > 1) */}
      {otherTenants.length > 0 && (
        <section className="mt-6">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-[#6B645C]">
            Other Businesses ({otherTenants.length})
          </h2>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {otherTenants.map((t) => (
              <div
                key={t.id}
                className="card-elevated flex flex-wrap items-center justify-between gap-4 rounded-2xl px-5 py-4"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="truncate text-sm font-semibold text-[#1F1C18]">{t.business_name}</p>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        t.automation_mode === "autopilot"
                          ? "bg-[#E8F3EC] text-[#1B4332]"
                          : "bg-[#EFEAE2] text-[#6B645C]"
                      }`}
                    >
                      {t.automation_mode === "autopilot" ? "Auto-Pilot" : "Draft"}
                    </span>
                  </div>
                  <p className="text-xs text-[#6B645C]">{formatCategory(t.business_category)}</p>
                  {t.public_slug && (
                    <Link
                      href={`/b/${t.public_slug}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="mt-0.5 inline-block truncate font-mono text-[11px] text-[#1B4332] hover:underline"
                    >
                      /b/{t.public_slug} ↗
                    </Link>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Link
                    href={`/dashboard?tenant=${t.id}`}
                    className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#143326]"
                  >
                    Inbox
                  </Link>
                  <Link
                    href={`/chat?tenant=${t.id}`}
                    className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-1.5 text-xs font-medium text-[#3D3832] hover:bg-[#F3EEE6]"
                  >
                    Test Chat
                  </Link>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Calm 3-Column Feature Strip */}
      <section className="mt-6 grid gap-5 sm:grid-cols-3">
        <div className="card-elevated rounded-2xl p-5">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#E8F3EC] text-xs font-semibold text-[#1B4332]">
            ✓
          </span>
          <h3 className="mt-3 text-sm font-semibold text-[#1F1C18]">Verified Prices Only</h3>
          <p className="mt-1 text-xs leading-relaxed text-[#6B645C]">
            Every quote is checked against your uploaded rate card. Discount requests are routed to
            you immediately.
          </p>
        </div>

        <div className="card-elevated rounded-2xl p-5">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#FDF2EE] text-xs font-semibold text-[#C25934]">
            अ
          </span>
          <h3 className="mt-3 text-sm font-semibold text-[#1F1C18]">Local Language Fluent</h3>
          <p className="mt-1 text-xs leading-relaxed text-[#6B645C]">
            Understands and replies naturally in English, Hindi, Marathi, and Hinglish without any
            setup.
          </p>
        </div>

        <div className="card-elevated rounded-2xl p-5">
          <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-[#EFEAE2] text-xs font-semibold text-[#1F1C18]">
            ◷
          </span>
          <h3 className="mt-3 text-sm font-semibold text-[#1F1C18]">After-Hours Bookings</h3>
          <p className="mt-1 text-xs leading-relaxed text-[#6B645C]">
            Captures late-night inquiries and locks in open appointment slots so you wake up to
            confirmed visits.
          </p>
        </div>
      </section>
    </motion.main>
  );
}
