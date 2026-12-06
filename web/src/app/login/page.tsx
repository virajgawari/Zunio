"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { api, ApiError } from "@/lib/api";

const inputClass =
  "mt-1.5 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2.5 text-sm text-[#1F1C18] placeholder:text-[#9A9186] focus:border-[#1B4332] focus:bg-white focus:outline-none transition-colors";

/** Only allow same-site relative paths as the post-login destination. */
function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/login")) {
    return "/dashboard";
  }
  return raw;
}

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login({ email: email.trim(), password });
      router.replace(next);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError("Wrong email or password.");
      } else {
        setError(err instanceof ApiError ? err.message : "Could not log in. Please try again.");
      }
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-5 py-12">
      <Link href="/" className="mb-6 text-center">
        <span className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18]">
          ZeroLeak
        </span>
      </Link>

      <section className="card-elevated rounded-3xl p-6 sm:p-8">
        <h1 className="font-display text-xl font-semibold tracking-tight text-[#1F1C18]">
          Log in to your business
        </h1>
        <p className="mt-1 text-sm text-[#6B645C]">See your customer inbox, bookings and prices.</p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <label className="block">
            <span className="text-xs font-medium text-[#374151]">Owner email</span>
            <input
              required
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="ananya@smilecare.in"
              className={inputClass}
            />
          </label>
          <label className="block">
            <span className="flex items-center justify-between text-xs font-medium text-[#374151]">
              Password
              <Link
                href="/forgot-password"
                className="font-semibold text-[#1B4332] hover:underline"
              >
                Forgot password?
              </Link>
            </span>
            <input
              required
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={inputClass}
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326] disabled:opacity-50"
          >
            {busy ? "Logging in..." : "Log in"}
          </button>
        </form>

        <p className="mt-5 text-center text-sm text-[#6B645C]">
          New here?{" "}
          <Link href="/onboarding" className="font-semibold text-[#1B4332] hover:underline">
            Set up your business
          </Link>
        </p>
      </section>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
