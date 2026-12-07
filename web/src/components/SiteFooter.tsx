"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { SITE } from "@/lib/site";

const LINKS = [
  { href: "/pricing", label: "Pricing" },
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
  ) return null;

  return (
    <footer className="border-t border-[#E6DFD5] bg-[#F6F3EE]">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-5 py-5 text-xs text-[#6B645C] sm:px-8">
        <p>
          © {new Date().getFullYear()} {SITE.productName}
        </p>
        <nav aria-label="Legal" className="flex flex-wrap gap-2">
          {LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="inline-flex min-h-10 items-center px-2 py-1 hover:text-[#1F1C18] hover:underline"
            >
              {l.label}
            </Link>
          ))}
        </nav>
      </div>
    </footer>
  );
}
