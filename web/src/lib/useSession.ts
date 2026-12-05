"use client";

import { useCallback, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { api, ApiError, type Tenant } from "./api";

export function loginHref(next: string): string {
  return `/login?next=${encodeURIComponent(next)}`;
}

/**
 * Loads the logged-in vendor from the session cookie.
 * With `required` (the default), a 401 sends the user to /login?next=<current path>.
 */
export function useSession({ required = true }: { required?: boolean } = {}) {
  const router = useRouter();
  const pathname = usePathname();
  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    api
      .me()
      .then((me) => {
        if (!cancelled) setTenant(me);
      })
      .catch((err) => {
        if (cancelled) return;
        setTenant(null);
        if (required && err instanceof ApiError && err.status === 401) {
          router.replace(loginHref(pathname));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [required, pathname, router]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setTenant(null);
      router.replace("/login");
    }
  }, [router]);

  return { tenant, loading, logout };
}
