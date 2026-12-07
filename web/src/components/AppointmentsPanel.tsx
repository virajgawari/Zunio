"use client";

import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type AppointmentKind,
  type DayCalendarResponse,
  type OwnerAppointmentItem,
} from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";

const DURATIONS = [15, 30, 45, 60, 90, 120, 180];

function isValidMobile(value: string): boolean {
  const digits = value.replace(/\D/g, "");
  return digits.length >= 10 && digits.length <= 15;
}

function parseSafeDate(iso: string): Date | null {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

function dayKey(iso: string, timeZone: string): string {
  const d = parseSafeDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(d);
}

function formatTime(iso: string, timeZone: string): string {
  const d = parseSafeDate(iso);
  if (!d) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  }).format(d);
}

function formatDay(iso: string, timeZone: string): string {
  const d = parseSafeDate(iso);
  if (!d) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(d);
}

/** "YYYY-MM-DDTHH:mm" in the tenant's timezone, for a datetime-local input. */
function toLocalInput(iso: string, timeZone: string): string {
  const d = parseSafeDate(iso);
  if (!d) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(d);
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? "00";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

function sourceBadge(item: OwnerAppointmentItem): { label: string; cls: string } {
  if (item.kind === "block") return { label: "Blocked", cls: "bg-[#EFEAE2] text-[#575049]" };
  if (item.source === "manual") return { label: "Manual", cls: "bg-[#E8F0FB] text-[#1E4E8C]" };
  return { label: "AI", cls: "bg-[#E7F2EC] text-[#1B4332]" };
}

export function AppointmentsPanel({ tenantId }: { tenantId: string }) {
  const [items, setItems] = useState<OwnerAppointmentItem[]>([]);
  const [timeZone, setTimeZone] = useState("Asia/Kolkata");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [formKind, setFormKind] = useState<AppointmentKind | null>(null);
  const [start, setStart] = useState("");
  const [duration, setDuration] = useState(30);
  const [service, setService] = useState("");
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [saving, setSaving] = useState(false);

  const [reschedId, setReschedId] = useState<string | null>(null);
  const [reschedStart, setReschedStart] = useState("");
  const [confirmCancelId, setConfirmCancelId] = useState<string | null>(null);
  const [showCancelled, setShowCancelled] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"day" | "list">("day");
  const [selectedDate, setSelectedDate] = useState<string>(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [dayCal, setDayCal] = useState<DayCalendarResponse | null>(null);

  const load = useCallback(
    async (opts?: { silent?: boolean }) => {
      if (!tenantId) return;
      if (!opts?.silent) setLoading(true);
      try {
        const [res, dayRes] = await Promise.all([
          api.listAppointments(tenantId, { days: 30 }),
          api.getDayCalendar(tenantId, { date: selectedDate, duration_minutes: duration }),
        ]);
        setItems(res.items);
        setTimeZone(res.timezone);
        setDayCal(dayRes);
        setError(null);
      } catch (err) {
        if (!opts?.silent) {
          setError(err instanceof ApiError ? err.message : "Could not load appointments.");
        }
      } finally {
        if (!opts?.silent) setLoading(false);
      }
    },
    [tenantId, selectedDate, duration]
  );

  useEffect(() => {
    void load();
  }, [load]);

  usePolling(
    () => load({ silent: true }),
    10000,
    !!tenantId && !formKind && !reschedId && !busyId
  );

  const resetForm = () => {
    setFormKind(null);
    setStart("");
    setDuration(30);
    setService("");
    setName("");
    setPhone("");
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formKind || !start || saving) return;
    if (formKind === "booking" && !isValidMobile(phone)) {
      setError("Enter a valid 10–15 digit mobile number.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.createAppointment(tenantId, {
        kind: formKind,
        start_iso: start,
        duration_minutes: duration,
        service_name: service.trim() || undefined,
        customer_name: formKind === "booking" ? name.trim() : undefined,
        customer_phone: formKind === "booking" ? phone.trim() : undefined,
      });
      resetForm();
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save.");
    } finally {
      setSaving(false);
    }
  };

  const handleApprove = async (item: OwnerAppointmentItem) => {
    setBusyId(item.id);
    setError(null);
    try {
      await api.approveAppointment(tenantId, item.id);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not approve.");
    } finally {
      setBusyId(null);
    }
  };

  const shiftSelectedDate = (deltaDays: number) => {
    const d = new Date(`${selectedDate}T00:00:00Z`);
    d.setUTCDate(d.getUTCDate() + deltaDays);
    setSelectedDate(d.toISOString().slice(0, 10));
  };

  const handleCancel = async (item: OwnerAppointmentItem) => {
    setBusyId(item.id);
    setError(null);
    try {
      await api.cancelAppointment(tenantId, item.id);
      setConfirmCancelId(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel.");
    } finally {
      setBusyId(null);
    }
  };

  const handleReschedule = async (item: OwnerAppointmentItem) => {
    if (!reschedStart) return;
    setBusyId(item.id);
    setError(null);
    try {
      await api.rescheduleAppointment(tenantId, item.id, { start_iso: reschedStart });
      setReschedId(null);
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reschedule.");
    } finally {
      setBusyId(null);
    }
  };

  const minDateTime = toLocalInput(new Date().toISOString(), timeZone);
  const cancelledCount = items.filter((i) => i.status === "cancelled").length;
  const visibleItems = showCancelled ? items : items.filter((i) => i.status !== "cancelled");
  const todayKey = dayKey(new Date().toISOString(), timeZone);
  const today = visibleItems.filter((i) => dayKey(i.start_time, timeZone) === todayKey);
  const upcoming = visibleItems.filter((i) => dayKey(i.start_time, timeZone) > todayKey);

  const inputCls =
    "w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none";

  const renderItem = (item: OwnerAppointmentItem, showDay: boolean) => {
    const badge = sourceBadge(item);
    const cancelled = item.status === "cancelled";
    const pending = item.status === "pending_approval";
    return (
      <li
        key={item.id}
        data-testid="appointment-row"
        className={`flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between ${
          cancelled ? "opacity-60" : ""
        }`}
      >
        <div className="flex items-start gap-4">
          <div className="w-24 shrink-0">
            {showDay && (
              <p className="text-[11px] font-medium text-[#6B645C]">
                {formatDay(item.start_time, timeZone)}
              </p>
            )}
            <p className="text-sm font-semibold tabular text-[#1F1C18]">
              {formatTime(item.start_time, timeZone)}
            </p>
            <p className="text-[11px] tabular text-[#6B645C]">
              to {formatTime(item.end_time, timeZone)}
            </p>
          </div>
          <div>
            <p className={`text-sm font-semibold text-[#1F1C18] ${cancelled ? "line-through" : ""}`}>
              {item.kind === "block" ? item.service_name : item.customer_name || "Customer"}
            </p>
            {item.kind === "booking" && (
              <p className="text-xs text-[#6B645C]">
                {item.service_name}
                {item.customer_phone ? ` · ${item.customer_phone}` : ""}
              </p>
            )}
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                {badge.label}
              </span>
              {cancelled && (
                <span className="rounded-full bg-[#FDF2EE] px-2 py-0.5 text-[10px] font-semibold text-[#9A3412]">
                  Cancelled
                </span>
              )}
              {pending && (
                <span className="rounded-full bg-[#FEF6E6] px-2 py-0.5 text-[10px] font-semibold text-[#9A6312]">
                  Pending Approval
                </span>
              )}
            </div>
          </div>
        </div>

        {!cancelled && (
          <div className="flex flex-wrap items-center gap-2 sm:justify-end">
            {reschedId === item.id ? (
              <>
                <input
                  type="datetime-local"
                  aria-label="New start time"
                  min={minDateTime}
                  value={reschedStart}
                  onChange={(e) => setReschedStart(e.target.value)}
                  className="min-h-11 rounded-xl border border-[#E2D9CE] px-2.5 py-1.5 text-xs sm:min-h-0"
                />
                <button
                  type="button"
                  disabled={busyId === item.id || !reschedStart}
                  onClick={() => void handleReschedule(item)}
                  className="min-h-11 rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white disabled:opacity-50 sm:min-h-0"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => setReschedId(null)}
                  className="min-h-11 rounded-full px-3 py-1.5 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18] sm:min-h-0"
                >
                  Back
                </button>
              </>
            ) : confirmCancelId === item.id ? (
              <>
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={() => void handleCancel(item)}
                  className="min-h-11 rounded-full bg-[#9A3412] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#7C2D12] disabled:opacity-50 sm:min-h-0"
                >
                  {busyId === item.id ? "Cancelling..." : "Confirm cancel?"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmCancelId(null)}
                  className="min-h-11 rounded-full border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs font-medium text-[#3D3832] hover:bg-[#FCFBF9] sm:min-h-0"
                >
                  Keep
                </button>
              </>
            ) : (
              <>
                {pending && (
                  <button
                    type="button"
                    disabled={busyId === item.id}
                    onClick={() => void handleApprove(item)}
                    className="min-h-11 rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50 sm:min-h-0"
                  >
                    Approve
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setConfirmCancelId(null);
                    setReschedId(item.id);
                    setReschedStart(toLocalInput(item.start_time, timeZone));
                  }}
                  className="min-h-11 rounded-full bg-white px-3.5 py-1.5 text-xs font-medium text-[#3D3832] ring-1 ring-inset ring-[#E6DFD5] hover:bg-[#FCFBF9] sm:min-h-0"
                >
                  Move
                </button>
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={() => {
                    setReschedId(null);
                    setConfirmCancelId(item.id);
                  }}
                  className="min-h-11 rounded-full bg-white px-3.5 py-1.5 text-xs font-medium text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FDF2EE] disabled:opacity-50 sm:min-h-0"
                >
                  {item.kind === "block" ? "Remove" : "Cancel"}
                </button>
              </>
            )}
          </div>
        )}
      </li>
    );
  };

  return (
    <section className="mt-4" data-testid="appointments-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-[#6B645C]">
          Times shown in {timeZone}. Walk-ins and blocked time are hidden from the AI&apos;s free slots.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-full border border-[#E6DFD5] bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setViewMode("day")}
              className={`rounded-full px-3 py-1 font-medium transition ${
                viewMode === "day" ? "bg-[#1B4332] text-white" : "text-[#6B645C]"
              }`}
            >
              Day Calendar
            </button>
            <button
              type="button"
              onClick={() => setViewMode("list")}
              className={`rounded-full px-3 py-1 font-medium transition ${
                viewMode === "list" ? "bg-[#1B4332] text-white" : "text-[#6B645C]"
              }`}
            >
              Upcoming List
            </button>
          </div>
          {cancelledCount > 0 && (
            <button
              type="button"
              onClick={() => setShowCancelled((v) => !v)}
              className="rounded-full bg-white px-3.5 py-1.5 text-xs font-medium text-[#6B645C] ring-1 ring-inset ring-[#E6DFD5] hover:text-[#1F1C18]"
            >
              {showCancelled ? "Hide cancelled" : `Show cancelled (${cancelledCount})`}
            </button>
          )}
          <button
            type="button"
            onClick={() => setFormKind(formKind === "booking" ? null : "booking")}
            className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326]"
          >
            + Add walk-in
          </button>
          <button
            type="button"
            onClick={() => setFormKind(formKind === "block" ? null : "block")}
            className="rounded-full bg-white px-4 py-1.5 text-xs font-semibold text-[#3D3832] ring-1 ring-inset ring-[#E6DFD5] hover:bg-[#FCFBF9]"
          >
            Block time
          </button>
        </div>
      </div>

      {formKind && (
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="card-elevated mt-4 grid gap-3 rounded-3xl bg-white p-5 sm:grid-cols-2"
        >
          <p className="text-sm font-semibold text-[#1F1C18] sm:col-span-2">
            {formKind === "booking" ? "New walk-in / phone booking" : "Block time (no bookings)"}
          </p>
          <label className="text-xs font-medium text-[#575049]">
            Start ({timeZone})
            <input
              type="datetime-local"
              required
              min={minDateTime}
              value={start}
              onChange={(e) => setStart(e.target.value)}
              className={`${inputCls} mt-1`}
            />
          </label>
          <label className="text-xs font-medium text-[#575049]">
            Length
            <select
              value={duration}
              onChange={(e) => setDuration(Number(e.target.value))}
              className={`${inputCls} mt-1`}
            >
              {DURATIONS.map((d) => (
                <option key={d} value={d}>
                  {d < 60 ? `${d} min` : `${d / 60} hr${d > 60 ? "s" : ""}`}
                </option>
              ))}
            </select>
          </label>
          {formKind === "booking" && (
            <>
              <label className="text-xs font-medium text-[#575049]">
                Customer name
                <input
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className={`${inputCls} mt-1`}
                />
              </label>
              <label className="text-xs font-medium text-[#575049]">
                Mobile number
                <input
                  required
                  type="tel"
                  inputMode="tel"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  className={`${inputCls} mt-1`}
                />
              </label>
            </>
          )}
          <label className="text-xs font-medium text-[#575049] sm:col-span-2">
            {formKind === "booking" ? "Service (optional)" : "Reason (optional)"}
            <input
              value={service}
              onChange={(e) => setService(e.target.value)}
              placeholder={formKind === "booking" ? "e.g. Haircut" : "e.g. Lunch break"}
              className={`${inputCls} mt-1`}
            />
          </label>
          <div className="flex gap-2 sm:col-span-2">
            <button
              type="submit"
              disabled={saving}
              className="rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save"}
            </button>
            <button
              type="button"
              onClick={resetForm}
              className="rounded-full px-4 py-2 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {error && (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-xs text-[#9A3412]"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-full bg-white px-3 py-1 font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
          >
            Retry
          </button>
        </div>
      )}

      {loading && items.length === 0 ? (
        <p className="py-12 text-center text-xs text-[#6B645C]">Loading appointments...</p>
      ) : viewMode === "day" && dayCal ? (
        <div className="mt-4 space-y-4">
          {/* Day Picker Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[#E6DFD5] bg-white px-4 py-3">
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => shiftSelectedDate(-1)}
                className="rounded-lg border border-[#E6DFD5] px-2.5 py-1 text-xs font-medium text-[#3D3832] hover:bg-[#F5F1EA]"
              >
                ← Prev
              </button>
              <button
                type="button"
                onClick={() => setSelectedDate(todayKey || new Date().toISOString().slice(0, 10))}
                className="rounded-lg border border-[#E6DFD5] px-2.5 py-1 text-xs font-medium text-[#3D3832] hover:bg-[#F5F1EA]"
              >
                Today
              </button>
              <button
                type="button"
                onClick={() => shiftSelectedDate(1)}
                className="rounded-lg border border-[#E6DFD5] px-2.5 py-1 text-xs font-medium text-[#3D3832] hover:bg-[#F5F1EA]"
              >
                Next →
              </button>
            </div>
            <div className="flex items-center gap-3">
              <input
                type="date"
                value={selectedDate}
                onChange={(e) => e.target.value && setSelectedDate(e.target.value)}
                className="rounded-lg border border-[#E2D9CE] px-2.5 py-1 text-xs text-[#1F1C18]"
              />
              <span className="text-xs text-[#6B645C]">
                {dayCal.working_window
                  ? `Hours: ${dayCal.working_window[0]}–${dayCal.working_window[1]}`
                  : "Closed"}
              </span>
            </div>
          </div>

          {/* Day's Booked / Pending / Blocked Appointments */}
          <div className="card-elevated overflow-hidden rounded-3xl bg-white">
            <div className="border-b border-[#F3EEE6] px-5 py-3.5">
              <p className="text-xs font-semibold text-[#6B645C]">
                Scheduled for {dayCal.date} (
                {
                  dayCal.appointments.filter((a) => showCancelled || a.status !== "cancelled")
                    .length
                }
                )
              </p>
            </div>
            {dayCal.appointments.filter((a) => showCancelled || a.status !== "cancelled").length ===
            0 ? (
              <p className="px-5 py-6 text-center text-xs text-[#6B645C]">
                No appointments booked for this day yet.
              </p>
            ) : (
              <ul className="divide-y divide-[#F3EEE6]">
                {dayCal.appointments
                  .filter((a) => showCancelled || a.status !== "cancelled")
                  .map((r) => renderItem(r, false))}
              </ul>
            )}
          </div>

          {/* Open AI-Bookable Slots */}
          <div className="card-elevated overflow-hidden rounded-3xl bg-white p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-xs font-semibold text-[#1F1C18]">
                  Available Time Slots ({dayCal.open_slots.length})
                </p>
                <p className="text-[11px] text-[#6B645C]">
                  Exact open slots the AI assistant offers customers. Click any slot to book a walk-in.
                </p>
              </div>
            </div>
            {dayCal.open_slots.length === 0 ? (
              <p className="text-xs text-[#6B645C]">No open slots remaining on {dayCal.date}.</p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {dayCal.open_slots.map((slot) => (
                  <button
                    key={slot.start_iso}
                    type="button"
                    onClick={() => {
                      setFormKind("booking");
                      setStart(toLocalInput(slot.start_iso, timeZone));
                    }}
                    className="rounded-xl border border-[#D4E2D9] bg-[#F3F8F5] px-3 py-1.5 text-xs font-medium text-[#1B4332] transition hover:bg-[#E4EFE8]"
                  >
                    {formatTime(slot.start_iso, timeZone)}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="mt-4 grid gap-4">
          {[
            { title: "Today", rows: today, showDay: false },
            { title: "Upcoming", rows: upcoming, showDay: true },
          ].map((group) => (
            <div key={group.title} className="card-elevated overflow-hidden rounded-3xl bg-white">
              <div className="border-b border-[#F3EEE6] px-5 py-3.5">
                <p className="text-xs font-semibold text-[#6B645C]">
                  {group.title} ({group.rows.length})
                </p>
              </div>
              {group.rows.length === 0 ? (
                <p className="px-5 py-8 text-center text-xs text-[#6B645C]">Nothing scheduled.</p>
              ) : (
                <ul className="divide-y divide-[#F3EEE6]">
                  {group.rows.map((r) => renderItem(r, group.showDay))}
                </ul>
              )}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
