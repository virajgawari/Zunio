"use client";

export const CUSTOMER_APK_URL =
  process.env.NEXT_PUBLIC_CUSTOMER_APK_URL || "/downloads/zeroleak-customer.apk";

export const RECEPTION_APK_URL =
  process.env.NEXT_PUBLIC_RECEPTION_APK_URL || "/downloads/zeroleak-reception.apk";

export const CUSTOMER_APP_PACKAGE = "com.zeroleak.customer";

const APP_MODE_KEY = "zl_app_mode";
const SAVED_BUSINESSES_KEY = "zeroleak_saved_businesses_v1";
const APP_PROMPT_DISMISSED_KEY = "zl_app_prompt_dismissed";

export interface SavedBusiness {
  slug: string;
  business_name: string;
  business_category: string;
  booking_enabled?: boolean;
  booking_mode?: string;
  last_message?: string;
  updated_at: number;
}

function readAppModeFromQueryOrStorage(): "customer" | "reception" | null {
  if (typeof window === "undefined") return null;
  try {
    const params = new URLSearchParams(window.location.search);
    const param = params.get("app");
    if (param === "customer" || param === "reception") {
      window.sessionStorage.setItem(APP_MODE_KEY, param);
      return param;
    }
    const stored = window.sessionStorage.getItem(APP_MODE_KEY);
    if (stored === "customer" || stored === "reception") {
      return stored;
    }
  } catch {
    // Ignore storage restrictions inside sandboxed iframes
  }
  return null;
}

export function isCustomerApp(): boolean {
  if (typeof window === "undefined") return false;
  if (typeof navigator !== "undefined" && navigator.userAgent.includes("ZeroLeakCustomerApp")) {
    return true;
  }
  return readAppModeFromQueryOrStorage() === "customer";
}

export function isReceptionApp(): boolean {
  if (typeof window === "undefined") return false;
  if (typeof navigator !== "undefined" && navigator.userAgent.includes("ZeroLeakReceptionApp")) {
    return true;
  }
  return readAppModeFromQueryOrStorage() === "reception";
}

export function isIOS(): boolean {
  if (typeof navigator === "undefined") return false;
  return (
    /iPhone|iPad|iPod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
  );
}

export function isAndroid(): boolean {
  if (typeof navigator === "undefined") return false;
  return /Android/i.test(navigator.userAgent);
}

export function buildCustomerAppDeepLink(
  path: string,
  params?: Record<string, string | null | undefined>,
  fallbackUrl?: string
): string {
  const cleanPath = path.replace(/^\/+/, "");
  const search = new URLSearchParams();
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== null && value !== undefined && value !== "") {
        search.set(key, value);
      }
    }
  }
  const qs = search.toString();
  const target = `${cleanPath}${qs ? `?${qs}` : ""}`;

  if (isAndroid()) {
    const fallback =
      fallbackUrl ||
      (typeof window !== "undefined"
        ? new URL(CUSTOMER_APK_URL, window.location.origin).toString()
        : CUSTOMER_APK_URL);
    return `intent://${target}#Intent;scheme=zeroleak;package=${CUSTOMER_APP_PACKAGE};S.browser_fallback_url=${encodeURIComponent(fallback)};end`;
  }

  return `zeroleak://${target}`;
}

export function isStandalonePwa(): boolean {
  if (typeof window === "undefined") return false;
  const nav = window.navigator as { standalone?: boolean };
  return (
    window.matchMedia?.("(display-mode: standalone)").matches === true ||
    nav.standalone === true
  );
}

export function shouldShowApkDownloadPrompt(): boolean {
  return !isCustomerApp() && !isIOS() && !isStandalonePwa() && !isAppPromptDismissed();
}

export function isAppPromptDismissed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.sessionStorage.getItem(APP_PROMPT_DISMISSED_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissAppPrompt(): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.setItem(APP_PROMPT_DISMISSED_KEY, "1");
  } catch {
    // Ignore storage restrictions
  }
}

export function loadSavedBusinesses(): SavedBusiness[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(SAVED_BUSINESSES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is SavedBusiness => Boolean(item && typeof item.slug === "string"))
      .sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));
  } catch {
    return [];
  }
}

export function upsertSavedBusiness(entry: {
  slug: string;
  business_name: string;
  business_category: string;
  booking_enabled?: boolean;
  booking_mode?: string;
  last_message?: string;
}): SavedBusiness[] {
  const current = loadSavedBusinesses();
  const idx = current.findIndex((b) => b.slug === entry.slug);
  const existing = idx >= 0 ? current[idx] : undefined;
  const nextItem: SavedBusiness = {
    slug: entry.slug,
    business_name: entry.business_name,
    business_category: entry.business_category,
    booking_enabled: entry.booking_enabled ?? existing?.booking_enabled,
    booking_mode: entry.booking_mode ?? existing?.booking_mode,
    last_message: entry.last_message ?? existing?.last_message,
    updated_at: Date.now(),
  };
  const updated = [nextItem, ...current.filter((b) => b.slug !== entry.slug)].slice(0, 50);
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(SAVED_BUSINESSES_KEY, JSON.stringify(updated));
    } catch {
      // Ignore storage quota / iframe restrictions
    }
  }
  return updated;
}

export function removeSavedBusiness(slug: string): SavedBusiness[] {
  const updated = loadSavedBusinesses().filter((b) => b.slug !== slug);
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(SAVED_BUSINESSES_KEY, JSON.stringify(updated));
    } catch {
      // Ignore storage restrictions
    }
  }
  return updated;
}
