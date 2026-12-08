"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

export function ReturnToWebsiteBar({
  slug,
  returnUrl,
}: {
  slug: string;
  returnUrl?: string;
}) {
  const [allowedSite, setAllowedSite] = useState<{
    url: string;
    siteName: string | null;
  } | null>(null);

  useEffect(() => {
    if (!returnUrl || !slug) return;
    let active = true;
    api
      .validateReturnUrl(slug, returnUrl)
      .then((res) => {
        if (active && res.allowed && res.url) {
          setAllowedSite({ url: res.url, siteName: res.site_name });
        }
      })
      .catch(() => {
        // Ignore validation errors
      });
    return () => {
      active = false;
    };
  }, [slug, returnUrl]);

  if (!allowedSite) return null;

  return (
    <div className="mx-auto max-w-3xl px-4 pt-3">
      <a
        href={allowedSite.url}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-[#E2D9CE] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1B4332] shadow-2xs transition-all hover:-translate-y-0.5 hover:border-[#CFC4B5] hover:bg-[#F8FBF9] hover:shadow-xs"
      >
        <span aria-hidden="true">←</span>
        <span>Back to {allowedSite.siteName || "website"}</span>
      </a>
    </div>
  );
}
