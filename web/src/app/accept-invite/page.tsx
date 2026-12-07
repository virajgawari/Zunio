"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { api, ApiError, type InviteInfoResponse } from "@/lib/api";

const inputClass =
  "w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] py-2.5 pl-3.5 pr-16 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 transition-colors";

function AcceptInviteForm() {
  const params = useSearchParams();
  const token = params.get("token") ?? "";

  const [info, setInfo] = useState<InviteInfoResponse | null>(null);
  const [loadingInfo, setLoadingInfo] = useState(Boolean(token));
  const [infoError, setInfoError] = useState<string | null>(null);

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirm, setShowConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [doneRole, setDoneRole] = useState<"receptionist" | "admin" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) {
      setLoadingInfo(false);
      return;
    }
    let active = true;
    (async () => {
      try {
        const res = await api.getInviteInfo(token);
        if (active) setInfo(res);
      } catch (err) {
        if (active) {
          setInfoError(
            err instanceof ApiError ? err.message : "This invite link is invalid or has expired.",
          );
        }
      } finally {
        if (active) setLoadingInfo(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [token]);

  const isReset = Boolean(info?.is_reset);
  const mismatch = confirm.length > 0 && password !== confirm;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.acceptInvite({ token, new_password: password });
      setDoneRole(res.role);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Could not activate your account. Please try again.",
      );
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
          {isReset ? "Reset your staff password" : "Activate your staff account"}
        </h1>

        {!token ? (
          <div
            role="alert"
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            This invite link is missing its token. Ask your business owner for a fresh invite link.
          </div>
        ) : loadingInfo ? (
          <p className="mt-4 text-sm text-[#6B645C]">Checking your invite…</p>
        ) : infoError ? (
          <div
            role="alert"
            className="mt-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            {infoError}
          </div>
        ) : doneRole ? (
          <div className="mt-5 space-y-4">
            <div
              role="status"
              className="rounded-2xl border border-[#BFD8C8] bg-[#F0F7F3] px-4 py-3 text-sm text-[#1B4332]"
            >
              {isReset
                ? "Your password has been updated!"
                : `Your ${doneRole === "receptionist" ? "Receptionist" : "Admin"} account is active!`}
            </div>
            <Link
              href={doneRole === "receptionist" ? "/login?next=%2Fdesk" : "/login"}
              className="flex min-h-11 w-full items-center justify-center rounded-full bg-[#1B4332] px-6 py-2.5 text-center text-sm font-semibold text-white hover:bg-[#143326]"
            >
              {doneRole === "receptionist" ? "Sign in to ZeroLeak Desk" : "Sign in to Dashboard"}
            </Link>
          </div>
        ) : (
          <>
            {info && (
              <div className="mt-4 rounded-2xl border border-[#E6DFD5] bg-[#FAF8F5] px-4 py-3 text-xs text-[#575049]">
                <p className="font-semibold text-[#1F1C18]">
                  {info.name} ·{" "}
                  <span className="inline-block rounded-full bg-[#E8F3EC] px-2 py-0.5 text-[11px] font-semibold text-[#1B4332]">
                    {info.role === "receptionist" ? "Receptionist" : "Admin"}
                  </span>
                </p>
                <p className="mt-1">
                  Business: <span className="font-medium text-[#1F1C18]">{info.business_name}</span>
                </p>
                <p className="mt-0.5">Email: {info.email}</p>
              </div>
            )}

            {error && (
              <div
                role="alert"
                className="mt-4 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
              >
                {error}
              </div>
            )}

            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <label htmlFor="invite-password" className="block text-xs font-medium text-[#3D3832]">
                  {isReset
                    ? "New password (at least 8 characters)"
                    : "Choose a password (at least 8 characters)"}
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="invite-password"
                    required
                    minLength={8}
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      if (error) setError(null);
                    }}
                    className={inputClass}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((v) => !v)}
                    className="absolute inset-y-0 right-0 flex items-center px-3.5 text-xs font-medium text-[#575049] hover:text-[#1F1C18]"
                  >
                    {showPassword ? "Hide" : "Show"}
                  </button>
                </div>
              </div>

              <div>
                <label htmlFor="invite-confirm" className="block text-xs font-medium text-[#3D3832]">
                  Confirm password
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="invite-confirm"
                    required
                    minLength={8}
                    type={showConfirm ? "text" : "password"}
                    autoComplete="new-password"
                    value={confirm}
                    onChange={(e) => {
                      setConfirm(e.target.value);
                      if (error) setError(null);
                    }}
                    className={inputClass}
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirm((v) => !v)}
                    className="absolute inset-y-0 right-0 flex items-center px-3.5 text-xs font-medium text-[#575049] hover:text-[#1F1C18]"
                  >
                    {showConfirm ? "Hide" : "Show"}
                  </button>
                </div>
                {mismatch && (
                  <p className="mt-1.5 text-xs text-[#9A3412]">Passwords don&apos;t match yet.</p>
                )}
              </div>

              <button
                type="submit"
                disabled={busy || mismatch}
                className="min-h-11 w-full rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
              >
                {busy
                  ? isReset
                    ? "Updating…"
                    : "Activating…"
                  : isReset
                    ? "Update password"
                    : "Set password & activate"}
              </button>
            </form>
          </>
        )}
      </section>
    </main>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-full items-center justify-center text-sm text-[#6B645C]">
          Loading…
        </div>
      }
    >
      <AcceptInviteForm />
    </Suspense>
  );
}
