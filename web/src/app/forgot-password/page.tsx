"use client";

import Link from "next/link";
import { useState } from "react";

import { api, ApiError } from "@/lib/api";

const inputClass =
  "mt-1.5 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2.5 text-sm text-[#1F1C18] placeholder:text-[#9A9186] focus:border-[#1B4332] focus:bg-white focus:outline-none transition-colors";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.forgotPassword({ email: email.trim() });
      setSent(res.message);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not send the reset link. Please try again.",
      );
    } finally {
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
          Reset your password
        </h1>
        <p className="mt-1 text-sm text-[#6B645C]">
          Enter your owner email and we&apos;ll send you a link to choose a new password.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            {error}
          </div>
        )}

        {sent ? (
          <div
            role="status"
            className="mt-5 rounded-2xl border border-[#BFD8C8] bg-[#F0F7F3] px-4 py-3 text-sm text-[#1B4332]"
          >
            {sent} The link is valid for 30 minutes.
          </div>
        ) : (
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
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326] disabled:opacity-50"
            >
              {busy ? "Sending..." : "Send reset link"}
            </button>
          </form>
        )}

        <p className="mt-5 text-center text-sm text-[#6B645C]">
          <Link href="/login" className="font-semibold text-[#1B4332] hover:underline">
            Back to log in
          </Link>
        </p>
      </section>
    </main>
  );
}
