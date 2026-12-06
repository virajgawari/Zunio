"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { ErrorBox, Table, errMsg, when } from "@/components/admin";
import { api, type AdminAuditRow } from "@/lib/api";

export default function AdminAudit() {
  const [rows, setRows] = useState<AdminAuditRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.adminAudit().then(setRows).catch((e) => setError(errMsg(e)));
  }, []);
  if (error) return <ErrorBox message={error} />;
  return (
    <Table head={["When", "Admin", "Action", "Business", "Details"]}>
      {!rows ? (
        <tr><td colSpan={5} className="px-4 py-8 text-center text-xs text-[#6B7280]">Loading…</td></tr>
      ) : rows.length === 0 ? (
        <tr><td colSpan={5} className="px-4 py-8 text-center text-sm text-[#6B7280]">No admin actions yet.</td></tr>
      ) : (
        rows.map((r) => (
          <tr key={r.id}>
            <td className="px-4 py-2.5 text-xs text-[#6B7280]">{when(r.created_at)}</td>
            <td className="px-4 py-2.5 text-xs">{r.admin_email}</td>
            <td className="px-4 py-2.5 text-xs font-medium">{r.action}</td>
            <td className="px-4 py-2.5 text-xs">
              {r.tenant_id ? <Link href={`/admin/tenants/${r.tenant_id}`} className="underline">{r.tenant_id.slice(0, 8)}</Link> : "—"}
            </td>
            <td className="px-4 py-2.5 font-mono text-[11px] text-[#6B7280]">{JSON.stringify(r.details)}</td>
          </tr>
        ))
      )}
    </Table>
  );
}
