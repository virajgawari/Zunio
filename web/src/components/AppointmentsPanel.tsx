"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type AppointmentKind, type OwnerAppointmentItem } from "@/lib/api";

const DURATIONS = [15, 30, 45, 60, 90, 120, 180];

function dayKey(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(iso));
}

function formatTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    hour: "numeric",
    minute: "2-digit",
  }).format(new Date(iso));
}

function formatDay(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    weekday: "short",
    day: "numeric",
    month: "short",
  }).format(new Date(iso));
}

/** "YYYY-MM-DDTHH:mm" in the tenant's timezone, for a datetime-local input. */
function toLocalInput(iso: string, timeZone: string): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(iso));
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
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!tenantId) return;
    setLoading(true);
    try {
      const res = await api.listAppointments(tenantId, { days: 30 });
      setItems(res.items);
      setTimeZone(res.timezone);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load appointments.");
    } finally {
      setLoading(false);
    }
  }, [tenantId]);

  useEffect(() => {
    void load();
  }, [load]);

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

  const handleCancel = async (item: OwnerAppointmentItem) => {
    const what = item.kind === "block" ? "remove this blocked time" : "cancel this appointment";
    if (!window.confirm(`Are you sure you want to ${what}?`)) return;
    setBusyId(item.id);
    setError(null);
    try {
      await api.cancelAppointment(tenantId, item.id);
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

  const todayKey = dayKey(new Date().toISOString(), timeZone);
  const today = items.filter((i) => dayKey(i.start_time, timeZone) === todayKey);
  const upcoming = items.filter((i) => dayKey(i.start_time, timeZone) > todayKey);

  const inputCls =
    "w-full rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none";

  const renderItem = (item: OwnerAppointmentItem, showDay: boolean) => {
    const badge = sourceBadge(item);
    const cancelled = item.status === "cancelled";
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
              <p className="text-[11px] font-medium text-[#7A7268]">
                {formatDay(item.start_time, timeZone)}
              </p>
            )}
            <p className="text-sm font-semibold tabular text-[#1F1C18]">
              {formatTime(item.start_time, timeZone)}
            </p>
            <p className="text-[11px] tabular text-[#7A7268]">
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
                <span className="rounded-full bg-[#FBEAEA] px-2 py-0.5 text-[10px] font-semibold text-[#9B2C2C]">
                  Cancelled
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
                  value={reschedStart}
                  onChange={(e) => setReschedStart(e.target.value)}
                  className="rounded-xl border border-[#E2D9CE] px-2 py-1.5 text-xs"
                />
                <button
                  type="button"
                  disabled={busyId === item.id || !reschedStart}
                  onClick={() => void handleReschedule(item)}
                  className="rounded-full bg-[#1B4332] px-3.5 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => setReschedId(null)}
                  className="rounded-full px-3 py-1.5 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
                >
                  Back
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setReschedId(item.id);
                    setReschedStart(toLocalInput(item.start_time, timeZone));
                  }}
                  className="rounded-full bg-white px-3.5 py-1.5 text-xs font-medium text-[#3D3832] ring-1 ring-inset ring-[#E6DFD5] hover:bg-[#FCFBF9]"
                >
                  Move
                </button>
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={() => void handleCancel(item)}
                  className="rounded-full bg-white px-3.5 py-1.5 text-xs font-medium text-[#9B2C2C] ring-1 ring-inset ring-[#F0D5D5] hover:bg-[#FDF6F6] disabled:opacity-50"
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
        <div className="flex gap-2">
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
            Start
            <input
              type="datetime-local"
              required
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
        <p role="alert" className="mt-4 rounded-2xl bg-[#FBEAEA] px-4 py-3 text-xs text-[#9B2C2C]">
          {error}
        </p>
      )}

      {loading && items.length === 0 ? (
        <p className="py-12 text-center text-xs text-[#7A7268]">Loading appointments...</p>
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
                <p className="px-5 py-8 text-center text-xs text-[#7A7268]">Nothing scheduled.</p>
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
