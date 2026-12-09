"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { SITE } from "@/lib/site";

const NAV_LINKS = [
  { href: "/", label: "Home" },
  { href: "/pricing", label: "Pricing" },
  { href: "/onboarding", label: "Business Setup" },
];

const LEGAL_LINKS = [
  { href: "/privacy", label: "Privacy" },
  { href: "/terms", label: "Terms" },
];

export function SiteFooter() {
  const pathname = usePathname();
  // The embeddable widget and standalone booking view have no footer.
  if (
    pathname.startsWith("/embed/") ||
    pathname.startsWith("/b/") ||
    pathname.startsWith("/q/") ||
    pathname === "/app" ||
    pathname.startsWith("/app/")
  )
    return null;

  return (
    <footer className="border-t border-[#E6DFD5] bg-[#F2EEE7]/70">
      <div className="mx-auto max-w-6xl px-5 py-7 sm:px-8">
        <div className="flex flex-col justify-between gap-6 sm:flex-row sm:items-center">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#1B4332] text-white shadow-2xs">
              <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
                <path
                  d="M10 2.5C6.5 2.5 3.5 5.5 3.5 9c0 4.5 6.5 8.5 6.5 8.5s6.5-4 6.5-8.5c0-3.5-3-6.5-6.5-6.5z"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <circle cx="10" cy="9" r="2.2" fill="currentColor" stroke="none" />
              </svg>
            </span>
            <div>
              <span className="font-display block text-sm font-semibold tracking-tight text-[#1F1C18]">
                {SITE.productName}
              </span>
              <p className="mt-0.5 text-xs text-[#6B645C]">
                Instant verified answers and 24/7 bookings for local businesses.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-[#6B645C]">
            <nav aria-label="Product" className="flex flex-wrap items-center gap-1">
              {NAV_LINKS.map((l) => (
                <Link
                  key={l.href}
                  href={l.href}
                  className="inline-flex min-h-9 items-center rounded-full px-2.5 py-1 font-medium transition-colors hover:bg-[#E8E2D7]/70 hover:text-[#1F1C18]"
                >
                  {l.label}
                </Link>
              ))}
            </nav>
            <span aria-hidden="true" className="hidden h-3.5 w-px bg-[#DFD7CA] sm:inline-block" />
            <nav aria-label="Legal" className="flex flex-wrap items-center gap-1">
              {LEGAL_LINKS.map((l) => (
                <Link
                  key={l.href}
                  href={l.href}
                  className="inline-flex min-h-9 items-center rounded-full px-2.5 py-1 transition-colors hover:bg-[#E8E2D7]/70 hover:text-[#1F1C18]"
                >
                  {l.label}
                </Link>
              ))}
            </nav>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-[#E6DFD5]/80 pt-4 text-[11px] text-[#7D756B]">
          <p>
            © {new Date().getFullYear()} {SITE.legalName} (Udyam: {SITE.udyamNumber}). All rights
            reserved.
          </p>
          <p>
            {SITE.address} · {SITE.supportEmail} · {SITE.supportPhone}
          </p>
        </div>
      </div>
    </footer>
  );
}
