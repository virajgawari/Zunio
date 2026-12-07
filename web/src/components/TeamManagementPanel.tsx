"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type StaffMember, type StaffRole } from "@/lib/api";

export function TeamManagementPanel({ tenantId }: { tenantId: string }) {
  const [members, setMembers] = useState<StaffMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<StaffRole>("receptionist");
  const [inviting, setInviting] = useState(false);

  const [lastInvite, setLastInvite] = useState<{
    name: string;
    email: string;
    invite_url: string;
    email_sent: boolean;
    kind: "invite" | "reset";
  } | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadStaff = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.listStaff(tenantId);
      setMembers(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load team members.");
    } finally {
      setLoading(false);
    }
  }, [tenantId]);

  useEffect(() => {
    void loadStaff();
  }, [loadStaff]);

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setInviting(true);
    setError(null);
    try {
      const res = await api.inviteStaff(tenantId, {
        name: name.trim(),
        email: email.trim(),
        role,
      });
      setMembers((prev) => [...prev, res.staff]);
      setLastInvite({
        name: res.staff.name,
        email: res.staff.email,
        invite_url: res.invite_url,
        email_sent: res.email_sent,
        kind: "invite",
      });
      setName("");
      setEmail("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not invite staff member.");
    } finally {
      setInviting(false);
    }
  };

  const handleResend = async (member: StaffMember) => {
    setBusyId(member.id);
    setError(null);
    try {
      const res = await api.resendStaffInvite(tenantId, member.id);
      setLastInvite({
        name: member.name,
        email: member.email,
        invite_url: res.invite_url,
        email_sent: res.email_sent,
        kind: member.status === "pending" ? "invite" : "reset",
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not resend invite.");
    } finally {
      setBusyId(null);
    }
  };

  const handleRoleChange = async (member: StaffMember, nextRole: StaffRole) => {
    setBusyId(member.id);
    setError(null);
    try {
      const updated = await api.updateStaff(tenantId, member.id, { role: nextRole });
      setMembers((prev) => prev.map((m) => (m.id === member.id ? updated : m)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update role.");
    } finally {
      setBusyId(null);
    }
  };

  const handleToggleActive = async (member: StaffMember) => {
    setBusyId(member.id);
    setError(null);
    try {
      const updated = await api.updateStaff(tenantId, member.id, { is_active: !member.is_active });
      setMembers((prev) => prev.map((m) => (m.id === member.id ? updated : m)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update status.");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (member: StaffMember) => {
    if (!window.confirm(`Remove ${member.name} (${member.email}) from your team?`)) return;
    setBusyId(member.id);
    setError(null);
    try {
      await api.deleteStaff(tenantId, member.id);
      setMembers((prev) => prev.filter((m) => m.id !== member.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not remove staff member.");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="mt-5 space-y-5">
      <section className="rounded-3xl border border-[#E6DFD5] bg-white p-5 shadow-2xs sm:p-6">
        <h2 className="font-display text-base font-semibold text-[#1F1C18]">
          Invite Team Member
        </h2>
        <p className="mt-1 text-xs text-[#6B645C]">
          Receptionists get access only to ZeroLeak Desk (`/desk`). Admins get access to this
          Business Dashboard (`/dashboard`). Each person sets their own password via a single-use
          email invite link.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-4 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-xs text-[#9A3412]"
          >
            {error}
          </div>
        )}

        {lastInvite && (
          <div className="mt-4 rounded-2xl border border-[#BFD8C8] bg-[#F0F7F3] p-4 text-xs text-[#1B4332]">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-semibold">
                {lastInvite.kind === "reset" ? "Password reset link ready for" : "Invite ready for"}{" "}
                {lastInvite.name} ({lastInvite.email}) ·{" "}
                {lastInvite.email_sent
                  ? "Email sent"
                  : "Email not delivered — share link manually"}
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    void navigator.clipboard?.writeText(lastInvite.invite_url);
                    setCopiedId("latest");
                    setTimeout(() => setCopiedId(null), 2000);
                  }}
                  className="rounded-lg bg-white px-3 py-1 font-semibold text-[#1B4332] ring-1 ring-[#BFD8C8] hover:bg-[#FAF8F5]"
                >
                  {copiedId === "latest"
                    ? "Copied!"
                    : lastInvite.kind === "reset"
                      ? "Copy reset link"
                      : "Copy invite link"}
                </button>
                <button
                  type="button"
                  onClick={() => setLastInvite(null)}
                  className="text-[11px] underline"
                >
                  Dismiss
                </button>
              </div>
            </div>
          </div>
        )}

        <form onSubmit={handleInvite} className="mt-4 grid gap-3 sm:grid-cols-[1fr_1.3fr_150px_auto]">
          <input
            type="text"
            required
            minLength={2}
            placeholder="Full name (e.g. Priya)"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:bg-white focus:outline-none"
          />
          <input
            type="email"
            required
            placeholder="priya@business.in"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:bg-white focus:outline-none"
          />
          <select
            value={role}
            aria-label="Staff role"
            onChange={(e) => setRole(e.target.value as StaffRole)}
            className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:bg-white focus:outline-none"
          >
            <option value="receptionist">Receptionist</option>
            <option value="admin">Admin</option>
          </select>
          <button
            type="submit"
            disabled={inviting}
            className="rounded-xl bg-[#1B4332] px-5 py-2 text-sm font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
          >
            {inviting ? "Inviting…" : "Send Invite"}
          </button>
        </form>
      </section>

      <section className="rounded-3xl border border-[#E6DFD5] bg-white p-5 shadow-2xs sm:p-6">
        <div className="flex items-center justify-between">
          <h3 className="font-display text-sm font-semibold text-[#1F1C18]">
            Team Accounts ({members.length})
          </h3>
          <button
            type="button"
            onClick={() => void loadStaff()}
            className="text-xs font-medium text-[#1B4332] hover:underline"
          >
            Refresh
          </button>
        </div>

        {loading ? (
          <p className="mt-4 text-xs text-[#6B645C]">Loading team…</p>
        ) : members.length === 0 ? (
          <p className="mt-4 text-xs text-[#6B645C]">
            No staff accounts yet. Invite a receptionist above so they can sign in to ZeroLeak Desk
            with their own email.
          </p>
        ) : (
          <ul className="mt-4 divide-y divide-[#EFEAE2]">
            {members.map((m) => (
              <li
                key={m.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-semibold text-[#1F1C18]">{m.name}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        m.status === "active"
                          ? "bg-[#E8F3EC] text-[#1B4332]"
                          : "bg-[#FFFBEB] text-[#92400E]"
                      }`}
                    >
                      {m.status === "active" ? "Active" : "Pending invite"}
                    </span>
                    {!m.is_active && (
                      <span className="rounded-full bg-[#FDF2EE] px-2 py-0.5 text-[11px] font-semibold text-[#9A3412]">
                        Disabled
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-[#6B645C]">{m.email}</p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={m.role}
                    disabled={busyId === m.id}
                    aria-label={`Role for ${m.name}`}
                    onChange={(e) => void handleRoleChange(m, e.target.value as StaffRole)}
                    className="rounded-lg border border-[#E2D9CE] bg-white px-2.5 py-1 text-xs text-[#1F1C18]"
                  >
                    <option value="receptionist">Receptionist</option>
                    <option value="admin">Admin</option>
                  </select>

                  {m.is_active && (
                    <button
                      type="button"
                      disabled={busyId === m.id}
                      onClick={() => void handleResend(m)}
                      className="rounded-lg border border-[#E2D9CE] bg-white px-2.5 py-1 text-xs font-medium text-[#1B4332] hover:bg-[#FAF8F5] disabled:opacity-50"
                    >
                      {m.status === "pending" ? "Resend invite" : "Reset password"}
                    </button>
                  )}

                  <button
                    type="button"
                    disabled={busyId === m.id}
                    onClick={() => void handleToggleActive(m)}
                    className="rounded-lg border border-[#E2D9CE] bg-white px-2.5 py-1 text-xs font-medium text-[#575049] hover:bg-[#FAF8F5] disabled:opacity-50"
                  >
                    {m.is_active ? "Disable" : "Enable"}
                  </button>

                  <button
                    type="button"
                    disabled={busyId === m.id}
                    onClick={() => void handleDelete(m)}
                    className="rounded-lg px-2.5 py-1 text-xs font-medium text-[#9A3412] hover:bg-[#FDF2EE] disabled:opacity-50"
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
