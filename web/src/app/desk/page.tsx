"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type BookingMode,
  type QueueAlertItem,
  type QueueSnapshotResponse,
  type Tenant,
} from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";
import { loginHref, useSession } from "@/lib/useSession";

export default function ReceptionistDeskPage() {
  const router = useRouter();
  const { tenant, loading: sessionLoading } = useSession();

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState<string>("");
  const [sessionKey, setSessionKey] = useState<string>("");
  const [snap, setSnap] = useState<QueueSnapshotResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [alerts, setAlerts] = useState<QueueAlertItem[]>([]);
  const [walkinName, setWalkinName] = useState("");
  const [walkinPhone, setWalkinPhone] = useState("");
  const [showWalkin, setShowWalkin] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [avgMinutes, setAvgMinutes] = useState(10);
  const [bookingMode, setBookingMode] = useState<BookingMode>("token_queue");
  const [copiedLink, setCopiedLink] = useState(false);

  useEffect(() => {
    if (sessionLoading) return;
    if (!tenant) {
      router.replace(loginHref("/desk"));
      return;
    }
    let active = true;
    (async () => {
      try {
        const list = await api.listTenants();
        if (!active) return;
        setTenants(list);
        if (list.length > 0) {
          setTenantId((prev) => prev || list[0].id);
        } else {
          setLoading(false);
        }
      } catch (err) {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Could not load clinics.");
          setLoading(false);
        }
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
      if (res.alerts.length > 0) {
        setAlerts((prev) => [...res.alerts, ...prev].slice(0, 8));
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
      setAlerts((prev) => [res.alert, ...prev].slice(0, 8));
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
      await loadQueue({ silent: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reject token.");
    } finally {
      setBusy(false);
    }
  };

  const handleSkip = async (tokenId: string) => {
    if (!tenantId || busy) return;
    setBusy(true);
    try {
      await api.skipDeskToken(tenantId, tokenId);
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
      await api.createDeskWalkin(tenantId, {
        customer_name: walkinName.trim(),
        customer_phone: walkinPhone.trim(),
        session_key: sessionKey || snap?.session_key,
      });
      setWalkinName("");
      setWalkinPhone("");
      setShowWalkin(false);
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
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings.");
    } finally {
      setBusy(false);
    }
  };

  const trackerUrl =
    typeof window !== "undefined" && snap?.public_slug
      ? `${window.location.origin}/q/${snap.public_slug}`
      : "";

  const copyTrackerUrl = () => {
    if (!trackerUrl) return;
    void navigator.clipboard.writeText(trackerUrl);
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2000);
  };

  if (sessionLoading || (loading && !snap)) {
    return (
      <div className="mx-auto max-w-xl px-4 py-12 text-center text-sm text-[#6B645C]">
        Loading receptionist desk…
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-xl px-4 py-6 pb-20">
      {/* Top Bar */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[#1B4332]">
            Receptionist Token Desk
          </p>
          <h1 className="font-display text-xl font-semibold text-[#1F1C18]">
            {snap?.business_name ?? "Clinic Queue"}
          </h1>
        </div>
        <div className="flex items-center gap-2">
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
          <Link
            href="/dashboard"
            className="rounded-lg border border-[#E5DEC9] bg-white px-3 py-1.5 text-xs font-medium text-[#1F1C18] hover:bg-[#F5F1EA]"
          >
            Dashboard
          </Link>
        </div>
      </div>

      {error && (
        <div className="mb-4 rounded-xl border border-[#F2C6B8] bg-[#FDF2EE] px-4 py-2.5 text-xs text-[#A33D1E]">
          {error}
        </div>
      )}

      {snap && (
        <div className="space-y-4">
          {/* Session Tabs + Share Link + Pause */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E5DEC9] bg-white p-3">
            <div className="flex flex-wrap gap-1.5">
              {snap.sessions.map((s) => (
                <button
                  key={s.key}
                  type="button"
                  onClick={() => setSessionKey(s.key)}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    snap.session_key === s.key
                      ? "bg-[#1B4332] text-white"
                      : "bg-[#F5F1EA] text-[#575049] hover:bg-[#EAE3D5]"
                  }`}
                >
                  {s.label} ({s.start}–{s.end})
                </button>
              ))}
            </div>
            <div className="flex items-center gap-1.5">
              {trackerUrl && (
                <button
                  type="button"
                  onClick={copyTrackerUrl}
                  className="rounded-lg border border-[#E5DEC9] px-2.5 py-1.5 text-xs font-medium text-[#1B4332] hover:bg-[#F5F1EA]"
                >
                  {copiedLink ? "Copied Link!" : "Copy Patient Link"}
                </button>
              )}
              <button
                type="button"
                onClick={handleTogglePause}
                disabled={busy}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                  snap.queue_paused
                    ? "bg-[#C25934] text-white"
                    : "border border-[#E5DEC9] text-[#575049] hover:bg-[#F5F1EA]"
                }`}
              >
                {snap.queue_paused ? "Resume Queue" : "Pause"}
              </button>
            </div>
          </div>

          {/* Big Now Serving Card */}
          <div className="rounded-2xl border border-[#D4E2D9] bg-[#1B4332] p-5 text-white shadow-sm">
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
                  </div>
                ) : (
                  <p className="mt-2 text-lg font-medium text-[#E8F3EC]">
                    {snap.waiting.length > 0 ? "Ready to call first patient" : "No patients in queue"}
                  </p>
                )}
              </div>
              <div className="text-right text-xs text-[#B7D7C5]">
                <div>Waiting: {snap.waiting.length}</div>
                <div>Served: {snap.served_count}</div>
                <div>~{snap.avg_token_minutes}m / patient</div>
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
                  : "Next Patient →"}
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
              <button
                type="button"
                onClick={() => setShowWalkin((v) => !v)}
                className="rounded-xl border border-[#407058] px-4 py-3 text-xs font-medium text-white hover:bg-[#245640]"
              >
                + Walk-in
              </button>
            </div>
          </div>

          {/* 1-Tap WhatsApp Alert Pills (Cloud API + wa.me fallback) */}
          {alerts.length > 0 && (
            <div className="rounded-2xl border border-[#E5DEC9] bg-white p-4">
              <div className="mb-2 flex items-center justify-between">
                <p className="text-xs font-semibold text-[#1F1C18]">
                  WhatsApp Patient Alerts
                </p>
                <button
                  type="button"
                  onClick={() => setAlerts([])}
                  className="text-[11px] text-[#6B645C] hover:underline"
                >
                  Clear
                </button>
              </div>
              <div className="space-y-2">
                {alerts.map((a, i) => (
                  <div
                    key={`${a.token_id}-${a.alert_type}-${i}`}
                    className="flex items-center justify-between gap-2 rounded-xl bg-[#F6F3EE] px-3 py-2 text-xs"
                  >
                    <div className="min-w-0">
                      <span className="font-semibold text-[#1F1C18]">
                        #{a.token_number} {a.customer_name}
                      </span>
                      <span className="ml-2 text-[#6B645C]">
                        {a.sent_via_cloud_api
                          ? "Sent via WhatsApp API ✓"
                          : a.people_ahead === 0
                            ? "Your turn"
                            : `${a.people_ahead} ahead`}
                      </span>
                    </div>
                    {!a.sent_via_cloud_api && (
                      <a
                        href={a.wa_me_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="shrink-0 rounded-lg bg-[#25D366] px-3 py-1.5 font-semibold text-white hover:opacity-90"
                      >
                        Send on WhatsApp ↗
                      </a>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Walk-in Quick Form */}
          {showWalkin && (
            <form
              onSubmit={handleWalkin}
              className="rounded-2xl border border-[#E5DEC9] bg-white p-4 space-y-3"
            >
              <p className="text-xs font-semibold text-[#1F1C18]">Add Walk-in Patient</p>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  required
                  placeholder="Patient name"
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

          {/* Pending Approvals */}
          <div className="rounded-2xl border border-[#E5DEC9] bg-white p-4">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#1F1C18]">
                Pending Approvals ({snap.pending.length})
              </h2>
              <span className="text-[11px] text-[#6B645C]">Tap Approve to assign token #</span>
            </div>
            {snap.pending.length === 0 ? (
              <p className="text-xs text-[#6B645C]">No pending token requests.</p>
            ) : (
              <div className="space-y-2">
                {snap.pending.map((p) => (
                  <div
                    key={p.id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-[#F0EAE0] bg-[#FAF8F5] p-3"
                  >
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-[#1F1C18]">{p.customer_name}</p>
                      <p className="text-xs text-[#6B645C]">
                        {p.customer_phone} · {p.source}
                      </p>
                    </div>
                    <div className="flex shrink-0 gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleApprove(p.id)}
                        disabled={busy}
                        className="rounded-lg bg-[#1B4332] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#143326]"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReject(p.id)}
                        disabled={busy}
                        className="rounded-lg border border-[#E5DEC9] px-2.5 py-1.5 text-xs text-[#6B645C] hover:bg-[#F5F1EA]"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Waiting Queue */}
          <div className="rounded-2xl border border-[#E5DEC9] bg-white p-4">
            <h2 className="mb-2 text-sm font-semibold text-[#1F1C18]">
              Waiting Queue ({snap.waiting.length})
            </h2>
            {snap.waiting.length === 0 ? (
              <p className="text-xs text-[#6B645C]">No patients waiting.</p>
            ) : (
              <div className="space-y-2">
                {snap.waiting.map((w, idx) => (
                  <div
                    key={w.id}
                    className="flex items-center justify-between gap-2 rounded-xl border border-[#F0EAE0] px-3 py-2.5"
                  >
                    <div className="flex items-center gap-3">
                      <span className="rounded-lg bg-[#E8F3EC] px-2.5 py-1 font-mono text-sm font-bold text-[#1B4332]">
                        #{w.token_number}
                      </span>
                      <div>
                        <p className="text-sm font-medium text-[#1F1C18]">{w.customer_name}</p>
                        <p className="text-xs text-[#6B645C]">
                          {w.customer_phone} · ~{(idx + 1) * snap.avg_token_minutes} min
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleSkip(w.id)}
                      disabled={busy}
                      className="rounded-lg border border-[#E5DEC9] px-2.5 py-1 text-[11px] text-[#6B645C] hover:bg-[#F5F1EA]"
                    >
                      Skip
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Collapsible Queue Settings */}
          <div className="rounded-2xl border border-[#E5DEC9] bg-white p-4">
            <button
              type="button"
              onClick={() => setShowSettings((v) => !v)}
              className="flex w-full items-center justify-between text-xs font-semibold text-[#1F1C18]"
            >
              <span>Queue & Booking Mode Settings</span>
              <span>{showSettings ? "Hide" : "Edit"}</span>
            </button>
            {showSettings && (
              <form onSubmit={handleSaveSettings} className="mt-3 space-y-3">
                <div>
                  <label className="block text-xs font-medium text-[#575049]">
                    Clinic Booking Mode
                  </label>
                  <select
                    value={bookingMode}
                    onChange={(e) => setBookingMode(e.target.value as BookingMode)}
                    className="mt-1 w-full rounded-xl border border-[#E5DEC9] px-3 py-2 text-sm"
                  >
                    <option value="token_queue">Token Queue (OPD #1, #2, #3…)</option>
                    <option value="time_slots">Time Slots (Day Calendar)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-[#575049]">
                    Avg Minutes per Patient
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
          </div>
        </div>
      )}
    </div>
  );
}
