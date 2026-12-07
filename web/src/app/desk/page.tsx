"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type BookingMode,
  type QueueSnapshotResponse,
  type Tenant,
} from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";
import { loginHref, useSession } from "@/lib/useSession";
import { isReceptionApp } from "@/lib/mobileApp";

export default function ReceptionistDeskPage() {
  const router = useRouter();
  const { tenant, loading: sessionLoading, error: sessionError, refresh: refreshSession, logout } = useSession();
  const [inReceptionApp, setInReceptionApp] = useState(false);

  useEffect(() => {
    setInReceptionApp(isReceptionApp());
  }, []);

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState<string>("");
  const [sessionKey, setSessionKey] = useState<string>("");
  const [snap, setSnap] = useState<QueueSnapshotResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [toast, setToast] = useState<string | null>(null);
  const [walkinName, setWalkinName] = useState("");
  const [walkinPhone, setWalkinPhone] = useState("");
  const [walkinNotes, setWalkinNotes] = useState("");
  const [showWalkin, setShowWalkin] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [avgMinutes, setAvgMinutes] = useState(10);
  const [bookingMode, setBookingMode] = useState<BookingMode>("token_queue");
  const [copiedLink, setCopiedLink] = useState(false);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 4000);
  }, []);

  useEffect(() => {
    if (sessionLoading) return;
    if (!tenant) {
      router.replace(loginHref("/desk"));
      return;
    }
    if (tenant.staff_role && tenant.staff_role !== "receptionist") {
      setLoading(false);
      return;
    }
    setTenantId((prev) => prev || tenant.id);
    setTenants((prev) => (prev.length ? prev : [tenant]));
    let active = true;
    (async () => {
      try {
        const list = await api.listTenants();
        if (!active) return;
        if (list.length > 0) {
          setTenants(list);
          setTenantId((prev) => prev || list[0].id);
        }
      } catch {
        // Fall back to the active session tenant if multi-business list fails.
      }
    })();
    return () => {
      active = false;
    };
  }, [sessionLoading, tenant, router]);

  const loadQueue = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!tenantId) return;
      if (!opts?.silent) setLoading(true);
      try {
        const data = await api.getDeskQueue(
          tenantId,
          sessionKey ? { session_key: sessionKey } : undefined
        );
        setSnap(data);
        setSessionKey((prev) => prev || data.session_key);
        setAvgMinutes(data.avg_token_minutes);
        setBookingMode((data.booking_mode as BookingMode) || "token_queue");
        setError(null);
      } catch (err) {
        if (!opts?.silent) {
          setError(err instanceof ApiError ? err.message : "Could not load queue.");
        }
      } finally {
        if (!opts?.silent) setLoading(false);
      }
    },
    [tenantId, sessionKey]
  );

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  usePolling(() => loadQueue({ silent: true }), 8000, !!tenantId && !busy);

  const handleNext = async () => {
    if (!tenantId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.advanceDeskQueue(tenantId, {
        session_key: sessionKey || snap?.session_key,
      });
      setSnap(res.snapshot);
      if (res.snapshot.now_serving) {
        showToast(
          `Now serving Token #${res.snapshot.now_serving.token_number} (${res.snapshot.now_serving.customer_name})`
        );
      } else {
        showToast("Completed current customer.");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to advance queue.");
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async (tokenId: string) => {
    if (!tenantId || busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.approveDeskToken(tenantId, tokenId);
      showToast(
        `Accepted — Token #${res.token.token_number} assigned (customer's screen updated live)`
      );
      await loadQueue({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to approve token.");
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async (tokenId: string) => {
    if (!tenantId || busy) return;
    setBusy(true);
    try {
      await api.rejectDeskToken(tenantId, tokenId);
      showToast("Request declined.");
      await loadQueue({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to decline request.");
    } finally {
      setBusy(false);
    }
  };

  const handleSkip = async (tokenId: string) => {
    if (!tenantId || busy) return;
    setBusy(true);
    try {
      await api.skipDeskToken(tenantId, tokenId);
      showToast("Token skipped.");
      await loadQueue({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to skip token.");
    } finally {
      setBusy(false);
    }
  };

  const handleWalkin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || busy || !walkinName.trim() || !walkinPhone.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.createDeskWalkin(tenantId, {
        customer_name: walkinName.trim(),
        customer_phone: walkinPhone.trim(),
        notes: walkinNotes.trim() || undefined,
        session_key: sessionKey || snap?.session_key,
      });
      setWalkinName("");
      setWalkinPhone("");
      setWalkinNotes("");
      setShowWalkin(false);
      showToast(`Walk-in added — Token #${res.token.token_number}`);
      await loadQueue({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add walk-in.");
    } finally {
      setBusy(false);
    }
  };

  const handleTogglePause = async () => {
    if (!tenantId || !snap || busy) return;
    setBusy(true);
    try {
      const updated = await api.updateDeskConfig(tenantId, {
        queue_paused: !snap.queue_paused,
      });
      setSnap(updated);
      showToast(updated.queue_paused ? "Queue paused." : "Queue resumed.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update pause state.");
    } finally {
      setBusy(false);
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantId || busy) return;
    setBusy(true);
    try {
      const updated = await api.updateDeskConfig(tenantId, {
        booking_mode: bookingMode,
        avg_token_minutes: avgMinutes,
      });
      setSnap(updated);
      setShowSettings(false);
      showToast("Queue settings saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings.");
    } finally {
      setBusy(false);
    }
  };

  const chatUrl =
    typeof window !== "undefined" && snap?.public_slug
      ? `${window.location.origin}/b/${snap.public_slug}`
      : "";

  const copyCustomerLink = () => {
    if (!chatUrl) return;
    void navigator.clipboard.writeText(chatUrl);
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2000);
  };

  if (!sessionLoading && sessionError) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#FAF9F6] px-4">
        <div className="w-full max-w-sm rounded-2xl border border-[#F2C6B8] bg-white p-6 text-center shadow-2xs">
          <p className="text-sm font-semibold text-[#1F1C18]">Could not connect to server</p>
          <p className="mt-1.5 text-xs text-[#6B645C]">{sessionError}</p>
          <div className="mt-4 flex items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => void refreshSession()}
              className="rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
            >
              Retry
            </button>
            <Link
              href={loginHref("/desk")}
              className="rounded-xl border border-[#E2D9CE] bg-white px-4 py-2 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5]"
            >
              Sign in
            </Link>
          </div>
        </div>
      </div>
    );
  }

  if (!sessionLoading && !tenant) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-[#FAF9F6] px-4 text-center">
        <p className="text-sm text-[#6B645C]">Redirecting to sign in…</p>
        <Link
          href={loginHref("/desk")}
          className="rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
        >
          Sign in
        </Link>
      </div>
    );
  }

  if (!sessionLoading && tenant && tenant.staff_role && tenant.staff_role !== "receptionist") {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#FAF9F6] px-4">
        <div className="w-full max-w-sm rounded-2xl border border-[#F2C6B8] bg-white p-6 text-center shadow-2xs">
          <p className="text-sm font-semibold text-[#1F1C18]">Receptionist Account Required</p>
          <p className="mt-1.5 text-xs text-[#6B645C]">
            You&apos;re signed in as a business {tenant.staff_role}. ZeroLeak Desk only allows
            Receptionist accounts.
          </p>
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => void logout()}
              className="rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
            >
              Sign out &amp; switch account
            </button>
            {!inReceptionApp && (
              <Link
                href="/dashboard"
                className="rounded-xl border border-[#E2D9CE] bg-white px-4 py-2 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5]"
              >
                Open Dashboard
              </Link>
            )}
          </div>
        </div>
      </div>
    );
  }

  if (!loading && !snap && error) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#FAF9F6] px-4">
        <div className="w-full max-w-sm rounded-2xl border border-[#F2C6B8] bg-white p-6 text-center shadow-2xs">
          <p className="text-sm font-semibold text-[#1F1C18]">Could not load queue</p>
          <p className="mt-1.5 text-xs text-[#6B645C]">{error}</p>
          <button
            type="button"
            onClick={() => void loadQueue()}
            className="mt-4 rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (sessionLoading || (loading && !snap)) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-[#FAF9F6] text-sm text-[#6B645C]">
        Loading reception desk…
      </div>
    );
  }

  return (
    <div className="min-h-dvh bg-[#FAF9F6] pb-16">
      {/* Standalone Slim Top Bar */}
      <header className="sticky top-0 z-20 border-b border-[#EAE5DC] bg-white">
        <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#2D6A4F]" />
            <div>
              <p className="text-[10px] font-semibold uppercase tracking-wider text-[#1B4332]">
                Reception Desk
              </p>
              <h1 className="font-display text-lg font-semibold leading-tight text-[#1F1C18]">
                {snap?.business_name ?? "Front Desk"}
              </h1>
              {(tenant?.staff_name || tenant?.staff_email) && (
                <p className="text-[11px] text-[#6B645C]">
                  {tenant.staff_name ?? tenant.staff_email}
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {tenants.length > 1 && (
              <select
                value={tenantId}
                onChange={(e) => {
                  setTenantId(e.target.value);
                  setSessionKey("");
                }}
                className="rounded-lg border border-[#E5DEC9] bg-white px-2.5 py-1.5 text-xs text-[#1F1C18]"
              >
                {tenants.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.business_name}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              onClick={() => setShowWalkin((v) => !v)}
              className="rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-[#143326]"
            >
              + Walk-in
            </button>
            {snap && (
              <button
                type="button"
                onClick={handleTogglePause}
                disabled={busy}
                className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
                  snap.queue_paused
                    ? "bg-[#C25934] text-white"
                    : "border border-[#E2D9CE] bg-white text-[#575049] hover:bg-[#FAF8F5]"
                }`}
              >
                {snap.queue_paused ? "Resume" : "Pause"}
              </button>
            )}
            {inReceptionApp ? (
              <button
                type="button"
                onClick={async () => {
                  await logout();
                  router.replace("/login?next=/desk");
                }}
                className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5] hover:text-[#1F1C18]"
              >
                Log out
              </button>
            ) : (
              <Link
                href="/dashboard"
                className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5] hover:text-[#1F1C18]"
              >
                Admin Dashboard ↗
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-3xl space-y-5 px-4 pt-5 sm:px-6">
        {toast && (
          <div
            role="status"
            className="rounded-2xl border border-[#A7F3D0] bg-[#ECFDF5] px-4 py-2.5 text-xs font-medium text-[#065F46] shadow-2xs"
          >
            {toast}
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="rounded-2xl border border-[#F2C6B8] bg-[#FDF2EE] px-4 py-2.5 text-xs text-[#A33D1E]"
          >
            {error}
          </div>
        )}

        {snap && (
          <>
            {/* Session Switcher + Customer Link */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-1.5">
                {snap.sessions.map((s) => (
                  <button
                    key={s.key}
                    type="button"
                    onClick={() => setSessionKey(s.key)}
                    className={`rounded-full px-3.5 py-1.5 text-xs font-medium transition ${
                      snap.session_key === s.key
                        ? "bg-[#1B4332] text-white"
                        : "border border-[#E5DEC9] bg-white text-[#575049] hover:bg-[#FAF8F5]"
                    }`}
                  >
                    {s.label} ({s.start}–{s.end})
                  </button>
                ))}
              </div>
              {chatUrl && (
                <button
                  type="button"
                  onClick={copyCustomerLink}
                  className="rounded-full border border-[#E5DEC9] bg-white px-3 py-1.5 text-xs font-medium text-[#1B4332] hover:bg-[#FAF8F5]"
                >
                  {copiedLink ? "Copied Link ✓" : "Copy Customer Link"}
                </button>
              )}
            </div>

            {/* Walk-in Quick Form */}
            {showWalkin && (
              <form
                onSubmit={handleWalkin}
                className="space-y-3 rounded-2xl border border-[#D4E2D9] bg-white p-4 shadow-2xs"
              >
                <p className="text-xs font-semibold uppercase tracking-wider text-[#1B4332]">
                  Add Walk-in Customer
                </p>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input
                    type="text"
                    required
                    placeholder="Full name"
                    value={walkinName}
                    onChange={(e) => setWalkinName(e.target.value)}
                    className="rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                  />
                  <input
                    type="tel"
                    required
                    placeholder="10-digit mobile"
                    value={walkinPhone}
                    onChange={(e) => setWalkinPhone(e.target.value)}
                    className="rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                  />
                  <input
                    type="text"
                    placeholder="Reason (optional)"
                    value={walkinNotes}
                    onChange={(e) => setWalkinNotes(e.target.value)}
                    className="rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowWalkin(false)}
                    className="rounded-lg px-3 py-1.5 text-xs text-[#6B645C]"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={busy}
                    className="rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white"
                  >
                    Issue Token
                  </button>
                </div>
              </form>
            )}

            {/* HERO: Pending Token Requests */}
            {snap.pending.length > 0 && (
              <section
                aria-label="Pending token requests"
                className="rounded-2xl border-2 border-[#FDE68A] bg-[#FFFDF7] p-4 shadow-sm sm:p-5"
              >
                <div className="mb-3 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-[#D97706] px-2 text-xs font-bold text-white">
                      {snap.pending.length}
                    </span>
                    <h2 className="text-sm font-semibold text-[#1F1C18]">
                      Pending Requests — Tap Accept to Issue Token
                    </h2>
                  </div>
                </div>
                <div className="space-y-2.5">
                  {snap.pending.map((p) => (
                    <div
                      key={p.id}
                      className="flex flex-col justify-between gap-3 rounded-xl border border-[#F3E8C8] bg-white p-3.5 sm:flex-row sm:items-center"
                    >
                      <div className="min-w-0">
                        <p className="text-sm font-semibold text-[#1F1C18]">{p.customer_name}</p>
                        <p className="text-xs text-[#6B645C]">
                          {p.customer_phone} · {p.source}
                        </p>
                        {p.notes && (
                          <p className="mt-1 rounded-lg bg-[#FAF8F4] px-2.5 py-1 text-xs font-medium text-[#3D3832]">
                            {p.notes}
                          </p>
                        )}
                      </div>
                      <div className="flex shrink-0 gap-2">
                        <button
                          type="button"
                          onClick={() => handleApprove(p.id)}
                          disabled={busy}
                          className="min-h-10 rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white transition hover:bg-[#143326] disabled:opacity-50"
                        >
                          Accept &amp; Issue Token
                        </button>
                        <button
                          type="button"
                          onClick={() => handleReject(p.id)}
                          disabled={busy}
                          className="min-h-10 rounded-xl border border-[#E5DEC9] px-3.5 py-2 text-xs font-medium text-[#6B645C] hover:bg-[#F5F1EA] disabled:opacity-50"
                        >
                          Decline
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {/* Now Serving Card */}
            <section className="rounded-2xl border border-[#D4E2D9] bg-[#1B4332] p-5 text-white shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-xs font-medium uppercase tracking-wider text-[#B7D7C5]">
                    Now Serving · {snap.session_label}
                  </p>
                  {snap.now_serving ? (
                    <div className="mt-1">
                      <span className="font-mono text-4xl font-bold">
                        #{snap.now_serving.token_number}
                      </span>
                      <p className="mt-1 text-sm text-[#E8F3EC]">
                        {snap.now_serving.customer_name} · {snap.now_serving.customer_phone}
                      </p>
                      {snap.now_serving.notes && (
                        <p className="mt-1 text-xs text-[#B7D7C5]">{snap.now_serving.notes}</p>
                      )}
                    </div>
                  ) : (
                    <p className="mt-2 text-lg font-medium text-[#E8F3EC]">
                      {snap.waiting.length > 0
                        ? "Ready to call next customer"
                        : "No customers in queue"}
                    </p>
                  )}
                </div>
                <div className="text-right text-xs text-[#B7D7C5]">
                  <div>Waiting: {snap.waiting.length}</div>
                  <div>Served: {snap.served_count}</div>
                  <div>~{snap.avg_token_minutes}m / visit</div>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={handleNext}
                  disabled={busy || (snap.waiting.length === 0 && !snap.now_serving)}
                  className="flex-1 rounded-xl bg-white px-4 py-3 text-sm font-semibold text-[#1B4332] shadow-sm transition hover:bg-[#E8F3EC] disabled:opacity-50"
                >
                  {snap.now_serving && snap.waiting.length === 0
                    ? "Complete Current ✓"
                    : "Call Next →"}
                </button>
                {snap.now_serving && (
                  <button
                    type="button"
                    onClick={() => handleSkip(snap.now_serving!.id)}
                    disabled={busy}
                    className="rounded-xl border border-[#407058] px-4 py-3 text-xs font-medium text-white hover:bg-[#245640]"
                  >
                    Skip
                  </button>
                )}
              </div>
            </section>

            {/* Waiting Queue */}
            <section className="rounded-2xl border border-[#EAE5DC] bg-white p-4 sm:p-5">
              <h2 className="mb-3 text-sm font-semibold text-[#1F1C18]">
                Waiting Queue ({snap.waiting.length})
              </h2>
              {snap.waiting.length === 0 ? (
                <p className="text-xs text-[#6B645C]">No customers waiting right now.</p>
              ) : (
                <div className="space-y-2">
                  {snap.waiting.map((w, idx) => (
                    <div
                      key={w.id}
                      className="flex items-center justify-between gap-3 rounded-xl border border-[#F0EAE0] px-3.5 py-2.5"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <span className="shrink-0 rounded-lg bg-[#E8F3EC] px-2.5 py-1 font-mono text-sm font-bold text-[#1B4332]">
                          #{w.token_number}
                        </span>
                        <div className="min-w-0">
                          <p className="truncate text-sm font-medium text-[#1F1C18]">
                            {w.customer_name}
                          </p>
                          <p className="truncate text-xs text-[#6B645C]">
                            {w.customer_phone} · ~{(idx + 1) * snap.avg_token_minutes} min
                            {w.notes ? ` · ${w.notes}` : ""}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        onClick={() => handleSkip(w.id)}
                        disabled={busy}
                        className="shrink-0 rounded-lg border border-[#E5DEC9] px-2.5 py-1 text-[11px] text-[#6B645C] hover:bg-[#F5F1EA]"
                      >
                        Skip
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Collapsible Queue Settings */}
            <section className="rounded-2xl border border-[#EAE5DC] bg-white p-4">
              <button
                type="button"
                onClick={() => setShowSettings((v) => !v)}
                className="flex w-full items-center justify-between text-xs font-semibold text-[#1F1C18]"
              >
                <span>Queue Settings</span>
                <span className="text-[#6B645C]">{showSettings ? "Hide" : "Edit"}</span>
              </button>
              {showSettings && (
                <form onSubmit={handleSaveSettings} className="mt-3 space-y-3">
                  <div>
                    <label className="block text-xs font-medium text-[#575049]">
                      Booking Mode
                    </label>
                    <select
                      value={bookingMode}
                      onChange={(e) => setBookingMode(e.target.value as BookingMode)}
                      className="mt-1 w-full rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                    >
                      <option value="token_queue">Token Queue (#1, #2, #3…)</option>
                      <option value="time_slots">Time Slots (Day Calendar)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-medium text-[#575049]">
                      Avg Minutes per Visit
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={120}
                      value={avgMinutes}
                      onChange={(e) => setAvgMinutes(Number(e.target.value) || 10)}
                      className="mt-1 w-full rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="rounded-xl bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white"
                  >
                    Save Settings
                  </button>
                </form>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
