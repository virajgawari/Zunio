"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { api } from "@/lib/api";
import { useSession } from "@/lib/useSession";

function BrandMark() {
  return (
    <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#1B4332] text-white shadow-xs">
      <svg className="h-4 w-4" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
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

const NAV_ITEMS = [
  { href: "/", label: "Home", mobileLabel: "Home" },
  { href: "/dashboard", label: "Customer Inbox", mobileLabel: "Inbox" },
  { href: "/chat", label: "Test Chat", mobileLabel: "Test Chat" },
  { href: "/onboarding", label: "Setup & Prices", mobileLabel: "Setup" },
];

export function TopNav() {
  const pathname = usePathname();

  if (
    pathname.startsWith("/b/") ||
    pathname.startsWith("/embed/") ||
    pathname === "/admin" ||
    pathname.startsWith("/admin/") ||
    pathname === "/login" ||
    pathname.startsWith("/login/")
  ) {
    return null;
  }

  return <TopNavBar pathname={pathname} />;
}

function TopNavBar({ pathname }: { pathname: string }) {
  // Pages that need a session redirect on their own; the nav only reflects it.
  const { tenant, loading, logout } = useSession({ required: false });

  const isActive = (href: string) =>
    href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);

  async function stopImpersonating() {
    try {
      await api.stopImpersonation();
    } finally {
      window.location.assign("/admin");
    }
  }

  return (
    <header className="sticky top-0 z-30 border-b border-[#E6DFD5] bg-[#F6F3EE]/90 backdrop-blur-md">
      {tenant?.impersonated_by ? (
        <div role="status" className="flex flex-wrap items-center justify-center gap-3 bg-[#B91C1C] px-4 py-1.5 text-xs font-medium text-white">
          <span>Impersonating {tenant.business_name} as {tenant.impersonated_by}. Actions are audit-logged.</span>
          <button type="button" onClick={() => void stopImpersonating()} className="rounded-full bg-white px-3 py-0.5 font-semibold text-[#B91C1C]">
            Stop impersonating
          </button>
        </div>
      ) : null}
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-4 px-5 sm:px-8">
        {/* Left: Brand */}
        <Link href="/" className="flex shrink-0 items-center gap-2.5">
          <BrandMark />
          <div className="leading-tight">
            <span className="font-display block text-[17px] font-semibold tracking-tight text-[#1F1C18]">
              ZeroLeak
            </span>
          </div>
        </Link>

        {/* Center: Floating Pill Navigation */}
        <nav
          aria-label="Primary"
          className="hidden items-center gap-1 rounded-full border border-[#E6DFD5] bg-[#ECE6DC] p-1 md:flex"
        >
          {NAV_ITEMS.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`rounded-full px-4 py-1.5 text-[13px] transition-all ${
                  active
                    ? "bg-white font-semibold text-[#1B4332] shadow-[0_1px_2px_rgba(31,28,24,0.06)]"
                    : "font-medium text-[#5C554D] hover:text-[#1F1C18]"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>

        {/* Right: Status + Primary Action */}
        <div className="flex shrink-0 items-center gap-2.5">
          {tenant ? (
            <>
              <span
                data-testid="session-business"
                className="hidden max-w-[180px] items-center gap-1.5 truncate rounded-full bg-[#E8F3EC] px-3 py-1 text-[11px] font-semibold text-[#1B4332] sm:inline-flex"
              >
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#2D6A4F]" />
                <span className="truncate">{tenant.business_name}</span>
              </span>
              <button
                type="button"
                onClick={() => void logout()}
                className="rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] transition-colors hover:border-[#CFC4B5]"
              >
                Log out
              </button>
            </>
          ) : loading ? null : (
            <>
              <Link
                href="/login"
                className="rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] transition-colors hover:border-[#CFC4B5]"
              >
                Log in
              </Link>
              <Link
                href="/onboarding"
                className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white shadow-2xs transition-colors hover:bg-[#143326]"
              >
                + Add Business
              </Link>
            </>
          )}
        </div>
      </div>

      {/* Mobile Pill Bar */}
      <nav
        aria-label="Mobile Primary"
        className="flex items-center justify-between gap-1 border-t border-[#EAE3D9] px-3 py-2 md:hidden"
      >
        {NAV_ITEMS.map((item) => {
          const active = isActive(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex-1 rounded-full py-1.5 text-center text-xs font-medium transition-colors ${
                active ? "bg-[#1B4332] text-white" : "text-[#5C554D] hover:bg-white/70"
              }`}
            >
              {item.mobileLabel}
            </Link>
          );
        })}
      </nav>
    </header>
  );
}
