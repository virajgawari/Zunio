"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";

import { useSessionContext } from "@/components/SessionProvider";

export function loginHref(next: string): string {
  return `/login?next=${encodeURIComponent(next)}`;
}

/**
 * Loads the logged-in vendor from the shared session context.
 * With `required` (the default), a 401 sends the user to /login?next=<current path>.
 */
export function useSession({ required = true }: { required?: boolean } = {}) {
  const router = useRouter();
  const pathname = usePathname();
  const { tenant, loading, initialized, error, refresh, logout } = useSessionContext();

  useEffect(() => {
    if (!initialized && !loading) {
      void refresh();
    }
  }, [initialized, loading, refresh]);

  useEffect(() => {
    if (required && initialized && !loading && !tenant && !error) {
      router.replace(loginHref(pathname));
    }
  }, [required, initialized, loading, tenant, error, pathname, router]);

  return { tenant, loading, error, refresh, logout };
}
