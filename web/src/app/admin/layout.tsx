"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";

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
  const router = useRouter();
  const [state, setState] = useState<"checking" | "ok" | "forbidden" | "error">("checking");

  // The backend enforces admin access; this probe only decides what to render.
  const isLogin = pathname === "/admin/login";
  useEffect(() => {
    if (isLogin) return;
    api
      .adminHealth()
      .then(() => setState("ok"))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) router.replace(`/admin/login?next=${encodeURIComponent(pathname)}`);
        else if (err instanceof ApiError && err.status === 403) setState("forbidden");
        else setState("error");
      });
  }, [pathname, router, isLogin]);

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
    <main className="mx-auto max-w-6xl px-6 py-8">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E5E7EB] pb-4">
        <h1 className="text-xl font-semibold tracking-tight text-[#111827]">Founder console</h1>
        <nav aria-label="Admin" className="flex flex-wrap gap-1">
          {TABS.map((t) => (
            <Link
              key={t.href}
              href={t.href}
              className={`rounded-full px-3.5 py-1.5 text-xs font-medium ${
                active(t.href) ? "bg-[#1B4332] text-white" : "text-[#5C554D] hover:bg-[#ECE6DC]"
              }`}
            >
              {t.label}
            </Link>
          ))}
        </nav>
        <button
          type="button"
          onClick={() => void logout()}
          className="rounded-full border border-[#E2D9CE] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1F1C18]"
        >
          Log out
        </button>
      </div>
      <div className="mt-6">
        {state === "ok" ? (
          children
        ) : state === "forbidden" ? (
          <ErrorBox message="Founder admin access required for this account." />
        ) : state === "error" ? (
          <ErrorBox message="Could not reach the backend API." />
        ) : (
          <p className="text-sm text-[#6B7280]">Checking access…</p>
        )}
      </div>
    </main>
  );
}
