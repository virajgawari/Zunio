"use client";

import MarketingHome from "@/components/home/marketing/MarketingHome";
import TenantLauncher from "@/components/home/TenantLauncher";
import { useSession } from "@/lib/useSession";

export default function HomePage() {
  const { tenant, loading } = useSession({ required: false });
  if (loading) {
    return (
      <main className="mx-auto max-w-6xl px-5 py-16 sm:px-8" aria-busy="true">
        <div className="h-8 w-48 animate-pulse rounded-full bg-[#EFEAE2]" />
        <div className="mt-6 h-64 animate-pulse rounded-3xl bg-[#EFEAE2]" />
      </main>
    );
  }
  return tenant ? <TenantLauncher /> : <MarketingHome />;
}
