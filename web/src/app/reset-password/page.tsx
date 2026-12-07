"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { api, ApiError } from "@/lib/api";

const inputClass =
  "w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] py-2.5 pl-3.5 pr-16 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 transition-colors";

function ResetForm() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [errorKind, setErrorKind] = useState<"validation" | "server" | null>(null);

  const mismatch = confirm.length > 0 && password !== confirm;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      setErrorKind("validation");
      return;
    }
    setBusy(true);
    setError(null);
    setErrorKind(null);
    try {
      await api.resetPassword({ token, new_password: password });
      setDone(true);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not reset the password. Please try again.",
      );
      setErrorKind("server");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-full max-w-md flex-col justify-center px-5 py-12">
      <Link href="/" className="mb-6 text-center">
        <span className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18]">
          ZeroLeak
        </span>
      </Link>

      <section className="card-elevated rounded-3xl p-6 sm:p-8">
        <h1 className="font-display text-xl font-semibold tracking-tight text-[#1F1C18]">
          Choose a new password
        </h1>

        {!token ? (
          <div
            role="alert"
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            This reset link is missing its token.{" "}
            <Link href="/forgot-password" className="font-semibold underline">
              Request a new link
            </Link>
          </div>
        ) : done ? (
          <div className="mt-5 space-y-4">
            <div
              role="status"
              className="rounded-2xl border border-[#BFD8C8] bg-[#F0F7F3] px-4 py-3 text-sm text-[#1B4332]"
            >
              Your password has been updated.
            </div>
            <Link
              href="/login"
              className="flex min-h-11 w-full items-center justify-center rounded-full bg-[#1B4332] px-6 py-2.5 text-center text-sm font-semibold text-white hover:bg-[#143326]"
            >
              Log in
            </Link>
          </div>
        ) : (
          <>
            {error && (
              <div
                role="alert"
                className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
              >
                {error}
                {errorKind === "server" && (
                  <>
                    {" "}
                    <Link href="/forgot-password" className="font-semibold underline">
                      Request a new link
                    </Link>
                  </>
                )}
              </div>
            )}
            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <label htmlFor="reset-password" className="block text-xs font-medium text-[#3D3832]">
                  New password (at least 8 characters)
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="reset-password"
                    required
                    minLength={8}
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (error) {
                        setError(null);
                        setErrorKind(null);
                      }
                    }}
                    className={inputClass}
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? "Hide new password" : "Show new password"}
                    aria-pressed={showPassword}
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
                  >
                    {showPassword ? "Hide" : "Show"}
                  </button>
                </div>
              </div>
              <div>
                <label htmlFor="reset-confirm" className="block text-xs font-medium text-[#3D3832]">
                  Confirm new password
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="reset-confirm"
                    required
                    minLength={8}
                    type={showConfirm ? "text" : "password"}
                    autoComplete="new-password"
                    value={confirm}
                    aria-invalid={mismatch}
                    aria-describedby={mismatch ? "reset-password-mismatch" : undefined}
                    onChange={(e) => {
                      setConfirm(e.target.value);
                      if (error) {
                        setError(null);
                        setErrorKind(null);
                      }
                    }}
                    className={inputClass}
                  />
                  <button
                    type="button"
                    aria-label={showConfirm ? "Hide confirmation password" : "Show confirmation password"}
                    aria-pressed={showConfirm}
                    onClick={() => setShowConfirm((v) => !v)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg px-2 py-1 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
                  >
                    {showConfirm ? "Hide" : "Show"}
                  </button>
                </div>
                {mismatch && (
                  <p id="reset-password-mismatch" className="mt-1 text-xs text-[#9A3412]">
                    Passwords do not match.
                  </p>
                )}
              </div>
              <button
                type="submit"
                disabled={busy}
                className="min-h-11 w-full rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326] disabled:opacity-50"
              >
                {busy ? "Saving..." : "Set new password"}
              </button>
            </form>
          </>
        )}
      </section>
    </main>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense
      fallback={
        <main className="mx-auto flex min-h-full max-w-md flex-col justify-center px-5 py-12 text-center text-sm text-[#6B645C]">
          Loading…
        </main>
      }
    >
      <ResetForm />
    </Suspense>
  );
}
