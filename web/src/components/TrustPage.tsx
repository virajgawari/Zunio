import type { ReactNode } from "react";
import { SITE } from "@/lib/site";

export function TrustPage({
  title,
  intro,
  maxWidthClass = "max-w-3xl",
  showLastUpdated = true,
  children,
}: {
  title: string;
  intro?: ReactNode;
  maxWidthClass?: string;
  showLastUpdated?: boolean;
  children: ReactNode;
}) {
  return (
    <main className={`mx-auto ${maxWidthClass} px-5 py-10 sm:px-8 sm:py-14`}>
      <h1 className="font-display text-3xl font-semibold tracking-tight text-[#1F1C18]">{title}</h1>
      {showLastUpdated && (
        <p className="mt-2 text-xs text-[#6B645C]">Last updated: {SITE.lastUpdated}</p>
      )}
      {intro && <div className="mt-4 text-sm leading-relaxed text-[#3D3832]">{intro}</div>}
      <div className="mt-8 space-y-8 text-sm leading-relaxed text-[#3D3832]">
        {children}
      </div>
    </main>
  );
}

export function TrustSection({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-base font-semibold text-[#1F1C18]">{heading}</h2>
      <div className="mt-2 space-y-2">{children}</div>
    </section>
  );
}

export function DraftNotice() {
  return (
    <p className="rounded-md border border-[#E9C46A] bg-[#FDF6E3] px-3 py-2 text-xs text-[#6B4F00]">
      Draft template. Items in [square brackets] must be filled in by the business owner, and
      this page should be reviewed by a lawyer before launch.
    </p>
  );
}
