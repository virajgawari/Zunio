"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { ErrorBox } from "@/components/admin";
import { api, ApiError } from "@/lib/api";

const TABS = [
  { href: "/admin", label: "Overview" },
  { href: "/admin/tenants", label: "Businesses" },
  { href: "/admin/costs", label: "Costs" },
  { href: "/admin/health", label: "Health" },
  { href: "/admin/audit", label: "Audit log" },
];

export default function AdminLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const pathnameRef = useRef(pathname);
  pathnameRef.current = pathname;
  const router = useRouter();
  const [state, setState] = useState<"checking" | "ok" | "forbidden" | "error">("checking");

  // The backend enforces admin access; this probe only decides what to render.
  const isLogin = pathname === "/admin/login";

  const probe = useCallback(() => {
    setState("checking");
    api
      .adminHealth()
      .then(() => setState("ok"))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          router.replace(`/admin/login?next=${encodeURIComponent(pathnameRef.current)}`);
        } else if (err instanceof ApiError && err.status === 403) {
          setState("forbidden");
        } else {
          setState("error");
        }
      });
  }, [router]);

  useEffect(() => {
    if (isLogin) return;
    probe();
  }, [isLogin, probe]);

  async function logout() {
    try {
      await api.logout();
    } finally {
      router.replace("/admin/login");
    }
  }

  if (isLogin) return <>{children}</>;

  const active = (href: string) => (href === "/admin" ? pathname === href : pathname.startsWith(href));

  return (
    <main className="mx-auto max-w-6xl px-5 py-8 sm:px-8">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[#E6DFD5] pb-5">
        <div className="flex items-center gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#1B4332] text-white shadow-xs">
            <svg className="h-4 w-4" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
              <path
                d="M10 2.5C6.5 2.5 3.5 5.5 3.5 9c0 4.5 6.5 8.5 6.5 8.5s6.5-4 6.5-8.5c0-3.5-3-6.5-6.5-6.5z"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              <circle cx="10" cy="9" r="2.2" fill="currentColor" stroke="none" />
            </svg>
          </span>
          <div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-[#C25934]">
              ZeroLeak Platform
            </p>
            <h1 className="font-display text-xl font-semibold tracking-tight text-[#1F1C18]">
              Founder Console
            </h1>
          </div>
        </div>
        {state === "ok" && (
          <nav
            aria-label="Admin"
            className="flex flex-wrap items-center gap-1 rounded-full border border-[#E6DFD5] bg-[#ECE6DC] p-1"
          >
            {TABS.map((t) => (
              <Link
                key={t.href}
                href={t.href}
                aria-current={active(t.href) ? "page" : undefined}
                className={`inline-flex min-h-9 items-center rounded-full px-4 py-1.5 text-xs transition-all ${
                  active(t.href)
                    ? "bg-white font-semibold text-[#1B4332] shadow-[0_1px_2px_rgba(31,28,24,0.06)]"
                    : "font-medium text-[#5C554D] hover:text-[#1F1C18]"
                }`}
              >
                {t.label}
              </Link>
            ))}
          </nav>
        )}
        <button
          type="button"
          onClick={() => void logout()}
          className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] transition-all hover:border-[#CFC4B5] hover:bg-[#FAF8F5] active:scale-[0.98]"
        >
          Log out
        </button>
      </div>
      <div className="mt-6">
        {state === "ok" ? (
          children
        ) : state === "forbidden" ? (
          <div className="space-y-3">
            <ErrorBox message="Founder admin access required for this account." />
            <div className="flex flex-wrap gap-2">
              <Link
                href="/dashboard"
                className="inline-flex min-h-10 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-2 text-xs font-semibold text-[#1F1C18] hover:bg-[#FAF8F5]"
              >
                Back to dashboard
              </Link>
              <Link
                href="/admin/login"
                className="inline-flex min-h-10 items-center rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
              >
                Log in as admin
              </Link>
            </div>
          </div>
        ) : state === "error" ? (
          <ErrorBox message="Could not reach the backend API." onRetry={probe} />
        ) : (
          <div role="status" className="space-y-4">
            <p className="text-xs font-medium text-[#6B645C]">Checking access…</p>
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="h-20 animate-pulse rounded-2xl bg-[#EAE4DA]" />
              <div className="h-20 animate-pulse rounded-2xl bg-[#EAE4DA]" />
              <div className="h-20 animate-pulse rounded-2xl bg-[#EAE4DA]" />
              <div className="h-20 animate-pulse rounded-2xl bg-[#EAE4DA]" />
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
