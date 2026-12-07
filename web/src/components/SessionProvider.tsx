"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { usePathname, useRouter } from "next/navigation";

import { api, ApiError, type Tenant } from "@/lib/api";

interface SessionContextValue {
  tenant: Tenant | null;
  loading: boolean;
  initialized: boolean;
  error: string | null;
  refresh: () => Promise<Tenant | null>;
  setTenant: (t: Tenant | null) => void;
  logout: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

function isPublicNoSessionProbePath(pathname: string): boolean {
  return (
    pathname.startsWith("/b/") ||
    pathname.startsWith("/embed/") ||
    pathname === "/admin" ||
    pathname.startsWith("/admin/") ||
    pathname === "/login" ||
    pathname.startsWith("/login/") ||
    pathname === "/forgot-password" ||
    pathname === "/reset-password" ||
    pathname === "/accept-invite"
  );
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [tenant, setTenant] = useState<Tenant | null>(null);
  const [loading, setLoading] = useState<boolean>(() => !isPublicNoSessionProbePath(pathname));
  const [initialized, setInitialized] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const inFlightRef = useRef<Promise<Tenant | null> | null>(null);

  const refresh = useCallback(async (): Promise<Tenant | null> => {
    if (inFlightRef.current) return inFlightRef.current;

    const req = (async () => {
      setLoading(true);
      setError(null);
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 15000);
      try {
        const me = await api.me({ signal: controller.signal });
        setTenant(me);
        setInitialized(true);
        return me;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          setTenant(null);
          setError(null);
        } else if (err instanceof Error && err.name === "AbortError") {
          setError("Server is taking too long to respond. Please retry.");
        } else {
          setError(err instanceof Error ? err.message : "Could not check session.");
        }
        setInitialized(true);
        return null;
      } finally {
        clearTimeout(timer);
        setLoading(false);
        inFlightRef.current = null;
      }
    })();

    inFlightRef.current = req;
    return req;
  }, []);

  useEffect(() => {
    if (initialized) return;
    if (isPublicNoSessionProbePath(pathname)) {
      setLoading(false);
      return;
    }
    void refresh();
  }, [initialized, pathname, refresh]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      setTenant(null);
      setError(null);
      setInitialized(true);
      router.replace("/login");
    }
  }, [router]);

  return (
    <SessionContext.Provider
      value={{ tenant, loading, initialized, error, refresh, setTenant, logout }}
    >
      {children}
    </SessionContext.Provider>
  );
}

export function useSessionContext(): SessionContextValue {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error("useSessionContext must be used inside SessionProvider");
  }
  return ctx;
}
