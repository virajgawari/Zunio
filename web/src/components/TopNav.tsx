"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, useReducedMotion } from "motion/react";

import { api } from "@/lib/api";
import { useSession } from "@/lib/useSession";

function BrandMark() {
  return (
    <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#1B4332] text-white shadow-xs transition-transform duration-150 group-hover:scale-[1.03]">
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

const AUTH_NAV_ITEMS = [
  { href: "/dashboard", label: "Inbox & Bookings", mobileLabel: "Inbox" },
  { href: "/onboarding", label: "Business Setup", mobileLabel: "Setup" },
];

const RECEPTIONIST_NAV_ITEMS = [
  { href: "/desk", label: "Reception Desk", mobileLabel: "Desk" },
];

const PUBLIC_NAV_ITEMS = [
  { href: "/", label: "Home", mobileLabel: "Home" },
  { href: "/pricing", label: "Pricing", mobileLabel: "Pricing" },
  { href: "/#how-it-works", label: "How it works", mobileLabel: "How it works" },
];

export function TopNav() {
  const pathname = usePathname();

  if (
    pathname.startsWith("/b/") ||
    pathname.startsWith("/q/") ||
    pathname.startsWith("/embed/") ||
    pathname === "/app" ||
    pathname.startsWith("/app/") ||
    pathname === "/desk" ||
    pathname.startsWith("/desk/") ||
    pathname === "/admin" ||
    pathname.startsWith("/admin/") ||
    pathname === "/login" ||
    pathname.startsWith("/login/") ||
    pathname === "/forgot-password" ||
    pathname === "/reset-password" ||
    pathname === "/accept-invite"
  ) {
    return null;
  }

  return <TopNavBar pathname={pathname} />;
}

function TopNavBar({ pathname }: { pathname: string }) {
  // Pages that need a session redirect on their own; the nav only reflects it.
  const { tenant, loading, logout } = useSession({ required: false });
  const reduce = useReducedMotion();
  const navItems = tenant
    ? tenant.staff_role === "receptionist"
      ? RECEPTIONIST_NAV_ITEMS
      : AUTH_NAV_ITEMS
    : PUBLIC_NAV_ITEMS;

  const isActive = (href: string) =>
    href === "/"
      ? pathname === "/"
      : href.startsWith("/#")
        ? false
        : pathname === href || pathname.startsWith(`${href}/`);

  async function stopImpersonating() {
    try {
      await api.stopImpersonation();
    } finally {
      window.location.assign("/admin");
    }
  }

  return (
    <header className="sticky top-0 z-30 border-b border-[#E6DFD5] bg-[#F6F3EE]/90 shadow-[0_1px_0_rgba(31,28,24,0.04)] backdrop-blur-md">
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
        <Link href="/" className="group inline-flex min-h-11 shrink-0 items-center gap-2.5">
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
          {navItems.map((item) => {
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`relative inline-flex min-h-10 items-center rounded-full px-4 py-1.5 text-[13px] transition-colors ${
                  active
                    ? "font-semibold text-[#1B4332]"
                    : "font-medium text-[#5C554D] hover:text-[#1F1C18]"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId={reduce ? undefined : "nav-active-pill"}
                    transition={{ type: "spring", stiffness: 420, damping: 32 }}
                    className="absolute inset-0 rounded-full bg-white shadow-[0_1px_2px_rgba(31,28,24,0.06)]"
                  />
                )}
                <span className="relative z-10">{item.label}</span>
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
                className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
              >
                Log out
              </button>
            </>
          ) : loading ? null : (
            <>
              <Link
                href="/login"
                className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
              >
                Log in
              </Link>
              <Link
                href="/onboarding"
                className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98]"
              >
                + Add Business
              </Link>
            </>
          )}
        </div>
      </div>

      {tenant && (
        <div className="flex items-center justify-center border-t border-[#EAE3D9] bg-[#FBF9F6] px-4 py-1 sm:hidden">
          <span className="inline-flex max-w-full items-center gap-1.5 truncate text-[11px] font-semibold text-[#1B4332]">
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#2D6A4F]" />
            <span className="truncate">{tenant.business_name}</span>
          </span>
        </div>
      )}

      {/* Mobile Pill Bar */}
      <nav
        aria-label="Mobile Primary"
        className="flex items-center justify-between gap-1 border-t border-[#EAE3D9] px-3 py-1.5 md:hidden"
      >
        {navItems.map((item) => {
          const active = isActive(item.href);
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={`inline-flex min-h-10 flex-1 items-center justify-center rounded-full px-2 py-1.5 text-center text-xs font-medium transition-colors ${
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
