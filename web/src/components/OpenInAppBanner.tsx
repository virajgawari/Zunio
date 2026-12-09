"use client";

import { useEffect, useState } from "react";
import {
  CUSTOMER_APK_URL,
  buildCustomerAppDeepLink,
  dismissAppPrompt,
} from "@/lib/mobileApp";

export interface OpenInAppBannerProps {
  deepLinkPath: string;
  deepLinkParams?: Record<string, string | null | undefined>;
  variant?: "card" | "bar";
  title?: string;
  subtitle?: string;
  onDismiss: () => void;
  testId?: string;
}

export function OpenInAppBanner({
  deepLinkPath,
  deepLinkParams,
  variant = "bar",
  title,
  subtitle,
  onDismiss,
  testId,
}: OpenInAppBannerProps) {
  const [openInAppHref, setOpenInAppHref] = useState<string>("#");

  const serializedParams = JSON.stringify(deepLinkParams ?? {});

  useEffect(() => {
    const parsedParams = JSON.parse(serializedParams) as Record<
      string,
      string | null | undefined
    >;
    setOpenInAppHref(buildCustomerAppDeepLink(deepLinkPath, parsedParams));
  }, [deepLinkPath, serializedParams]);

  const handleContinueInBrowser = () => {
    dismissAppPrompt();
    onDismiss();
  };

  if (variant === "card") {
    return (
      <div
        data-testid={testId ?? "qr-app-download-prompt"}
        className="rounded-2xl border border-[#D4E2D9] bg-[#F4F8F5] p-4"
      >
        <p className="text-xs font-semibold text-[#1B4332]">
          {title ?? "Open in the ZeroLeak App?"}
        </p>
        <p className="mt-0.5 text-[11px] text-[#4E4842]">
          {subtitle ??
            "Continue this business chat or live token in the ZeroLeak app, or stay in your browser."}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <a
            href={openInAppHref}
            data-testid="open-in-app-btn"
            className="inline-flex min-h-9 flex-1 items-center justify-center rounded-xl bg-[#1B4332] px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-[#143326]"
          >
            Open in App
          </a>
          <button
            type="button"
            data-testid="continue-in-browser-btn"
            onClick={handleContinueInBrowser}
            className="inline-flex min-h-9 flex-1 items-center justify-center rounded-xl border border-[#D4E2D9] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1C18] transition-colors hover:bg-[#FAF9F6]"
          >
            Continue in Browser
          </button>
        </div>
        <p className="mt-2.5 text-center text-[11px] text-[#575049]">
          Don&apos;t have the app yet?{" "}
          <a
            href={CUSTOMER_APK_URL}
            download
            data-testid="download-apk-link"
            className="font-semibold text-[#1B4332] underline underline-offset-2 hover:text-[#143326]"
          >
            Download Android APK
          </a>
        </p>
      </div>
    );
  }

  return (
    <div
      data-testid={testId ?? "open-in-app-bar"}
      className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#D4E2D9] bg-[#F4F8F5] px-3.5 py-2.5 text-xs"
    >
      <div className="min-w-40 flex-1">
        <p className="font-semibold text-[#1B4332]">
          {title ?? "Open in ZeroLeak App"}
        </p>
        {subtitle && (
          <p className="hidden text-[11px] text-[#4E4842] sm:block">{subtitle}</p>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <a
          href={openInAppHref}
          data-testid="open-in-app-btn"
          className="rounded-full bg-[#1B4332] px-3 py-1 font-semibold text-white transition-colors hover:bg-[#143326]"
        >
          Open in App
        </a>
        <button
          type="button"
          data-testid="continue-in-browser-btn"
          onClick={handleContinueInBrowser}
          className="rounded-full border border-[#D4E2D9] bg-white px-2.5 py-1 font-medium text-[#575049] transition-colors hover:bg-[#FAF9F6]"
        >
          Continue in Browser
        </button>
        <a
          href={CUSTOMER_APK_URL}
          download
          data-testid="download-apk-link"
          className="px-1.5 py-1 text-[11px] font-semibold text-[#1B4332] underline-offset-2 hover:underline"
        >
          Get APK
        </a>
      </div>
    </div>
  );
}
