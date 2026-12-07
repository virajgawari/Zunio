"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";

import { useSession } from "@/lib/useSession";
import { api, ApiError } from "@/lib/api";
import { isReceptionApp } from "@/lib/mobileApp";
import { PageFadeIn } from "@/components/ui/MotionPrimitives";

const inputClass =
  "mt-1.5 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2.5 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 transition-colors";

/** Only allow same-site relative paths as the post-login destination. */
function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/login")) {
    return "/dashboard";
  }
  return raw;
}

function LoginForm() {
  const reduce = useReducedMotion();
  const router = useRouter();
  const params = useSearchParams();
  const [inReceptionApp, setInReceptionApp] = useState(false);

  useEffect(() => {
    setInReceptionApp(isReceptionApp());
  }, []);

  const rawNext = params.get("next");
  const isDeskLogin =
    inReceptionApp || rawNext === "/desk" || Boolean(rawNext?.startsWith("/desk/"));
  const next = isDeskLogin ? "/desk" : safeNext(rawNext);
  const { tenant, loading: sessionLoading, refresh, logout } = useSession({ required: false });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isReceptionistUser = tenant?.staff_role === "receptionist";
  const roleMismatch =
    !sessionLoading &&
    Boolean(tenant) &&
    ((isDeskLogin && !isReceptionistUser) || (!isDeskLogin && isReceptionistUser));

  useEffect(() => {
    if (sessionLoading || !tenant || roleMismatch) return;
    router.replace(isReceptionistUser ? "/desk" : next);
  }, [sessionLoading, tenant, roleMismatch, isReceptionistUser, router, next]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.login({
        email: email.trim(),
        password,
        portal: isDeskLogin ? "desk" : "business",
      });
      await refresh();
      const target = res.tenant?.staff_role === "receptionist" ? "/desk" : next;
      router.replace(target);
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
    <main className="relative flex min-h-full flex-col justify-center overflow-hidden px-5 py-12">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-24 -top-24 h-72 w-72 sm:h-96 sm:w-96"
      >
        <div className="blob-drift h-full w-full rounded-full bg-[#74C69D]/25 blur-3xl" />
      </div>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 -right-24 h-64 w-64 sm:h-96 sm:w-96"
      >
        <div className="blob-drift-b h-full w-full rounded-full bg-[#C25934]/15 blur-3xl" />
      </div>

      <PageFadeIn className="relative mx-auto w-full max-w-md">
      {inReceptionApp ? (
        <div className="mb-6 text-center">
          <span className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18]">
            ZeroLeak Desk
          </span>
          <p className="mt-1 text-xs text-[#6B645C]">Receptionist Sign-In</p>
        </div>
      ) : (
        <Link href="/" className="mb-6 block text-center">
          <span className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18]">
            ZeroLeak
          </span>
        </Link>
      )}

      <section className="card-elevated rounded-3xl p-6 sm:p-8">
        <h1 className="font-display text-xl font-semibold tracking-tight text-[#1F1C18]">
          {isDeskLogin ? "Receptionist Sign-In" : "Log in to your business"}
        </h1>
        <p className="mt-1 text-sm text-[#6B645C]">
          {isDeskLogin
            ? "Sign in with your receptionist account to manage the live queue."
            : "See your customer inbox, bookings and prices."}
        </p>

        {roleMismatch && (
          <div className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] p-4 text-sm text-[#9A3412]">
            <p className="font-semibold">
              {isDeskLogin
                ? "You're signed in as a business owner/admin."
                : "You're signed in with a receptionist account."}
            </p>
            <p className="mt-1 text-xs">
              {isDeskLogin
                ? "ZeroLeak Desk requires a Receptionist account. Sign out to switch accounts, or open your Business Dashboard."
                : "Receptionist accounts only have access to ZeroLeak Desk."}
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void logout()}
                className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326]"
              >
                Sign out &amp; switch account
              </button>
              {!inReceptionApp && (
                <Link
                  href={isReceptionistUser ? "/desk" : "/dashboard"}
                  className="rounded-full border border-[#E2D9CE] bg-white px-4 py-1.5 text-xs font-semibold text-[#1F1C18] hover:bg-[#FAF8F5]"
                >
                  {isReceptionistUser ? "Open Reception Desk" : "Open Dashboard"}
                </Link>
              )}
            </div>
          </div>
        )}

        <AnimatePresence>
        {error && (
          <motion.div
            role="alert"
            initial={reduce ? false : { opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={reduce ? undefined : { opacity: 0, y: -6 }}
            transition={{ duration: 0.2 }}
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            {error}
          </motion.div>
        )}
        </AnimatePresence>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div>
            <label htmlFor="login-email" className="block text-xs font-medium text-[#3D3832]">
              {isDeskLogin ? "Receptionist email" : "Owner or admin email"}
            </label>
            <input
              id="login-email"
              required
              type="email"
              autoComplete="email"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                if (error) setError(null);
              }}
              placeholder={isDeskLogin ? "reception@smilecare.in" : "ananya@smilecare.in"}
              className={inputClass}
            />
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="login-password" className="text-xs font-medium text-[#3D3832]">
                Password
              </label>
              <Link
                href="/forgot-password"
                className="text-xs font-semibold text-[#1B4332] hover:underline"
              >
                Forgot password?
              </Link>
            </div>
            <div className="relative mt-1.5">
              <input
                id="login-password"
                required
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                value={password}
                onChange={(e) => {
                  setPassword(e.target.value);
                  if (error) setError(null);
                }}
                className="w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] py-2.5 pl-3.5 pr-16 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 transition-colors"
              />
              <button
                type="button"
                aria-label={showPassword ? "Hide password" : "Show password"}
                aria-pressed={showPassword}
                onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
          </div>

          <motion.button
            type="submit"
            disabled={busy}
            whileTap={reduce ? undefined : { scale: 0.985 }}
            className="min-h-11 w-full rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326] disabled:opacity-50"
          >
            {busy ? "Logging in..." : "Log in"}
          </motion.button>
        </form>

        {!inReceptionApp && (
          <p className="mt-5 text-center text-sm text-[#6B645C]">
            New here?{" "}
            <Link href="/onboarding" className="font-semibold text-[#1B4332] hover:underline">
              Set up your business
            </Link>
          </p>
        )}
      </section>
      </PageFadeIn>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <main className="mx-auto flex min-h-full max-w-md flex-col justify-center px-5 py-12 text-center text-sm text-[#6B645C]">
          Loading…
        </main>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
