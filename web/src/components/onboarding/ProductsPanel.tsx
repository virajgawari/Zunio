"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, type Product } from "@/lib/api";

const TEMPLATE_CSV =
  "name,description,price,currency,url,image_url,sku\n" +
  "Cotton Kurta,Handloom cotton kurta,1299,INR,https://example.com/kurta,https://example.com/kurta.jpg,KUR-001\n";

function toBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  bytes.forEach((b) => (bin += String.fromCharCode(b)));
  return btoa(bin);
}

const SOURCE_STYLE: Record<Product["source"], string> = {
  crawl: "bg-[#E8F0F8] text-[#1F4E79]",
  csv: "bg-[#E8F3EC] text-[#1B4332]",
  manual: "bg-[#F5EDE0] text-[#7A5A1E]",
};

const SOURCE_LABEL: Record<Product["source"], string> = {
  crawl: "Website",
  csv: "CSV",
  manual: "Added",
};

/** Product catalogue: CSV upload + template, table with source badge, active toggle, delete. */
export function ProductsPanel({ tenantId, refreshKey = 0 }: { tenantId: string; refreshKey?: number }) {
  const [products, setProducts] = useState<Product[]>([]);
  const [total, setTotal] = useState(0);
  const [limit, setLimit] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await api.listProducts(tenantId);
      setProducts(r.products);
      setTotal(r.total);
      setLimit(r.limit);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load products.");
    } finally {
      setLoading(false);
    }
  }, [tenantId]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  async function onFile(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const r = await api.uploadProductsCsv(tenantId, toBase64(await file.text()));
      setNotice(
        `Imported ${r.imported} product${r.imported === 1 ? "" : "s"}` +
          (r.errors.length ? `; ${r.errors.length} row(s) skipped: ${r.errors.slice(0, 3).join("; ")}` : ".")
      );
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Upload failed.");
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function toggleActive(p: Product) {
    setError(null);
    try {
      const updated = await api.updateProduct(tenantId, p.id, { is_active: !p.is_active });
      setProducts((prev) => prev.map((x) => (x.id === p.id ? updated : x)));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not update the product.");
    }
  }

  async function remove(p: Product) {
    setError(null);
    try {
      await api.deleteProduct(tenantId, p.id);
      setProducts((prev) => prev.filter((x) => x.id !== p.id));
      setTotal((t) => Math.max(0, t - 1));
      setConfirmDeleteId(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not delete the product.");
    }
  }

  function downloadTemplate() {
    const blob = new Blob([TEMPLATE_CSV], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "products-template.csv";
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <div className="space-y-3">
      <p className="text-xs text-[#6B6358]">
        Products from your website scan appear here automatically. You can also upload a CSV
        (name, description, price, url, image_url…).
        {limit > 0 && ` ${total} of ${limit} used.`}
      </p>
      {products.length > 0 && !showImport && (
        <button
          type="button"
          onClick={() => setShowImport(true)}
          className="text-xs font-medium text-[#1B4332] underline-offset-2 hover:underline"
        >
          Import more from CSV
        </button>
      )}
      <div className={`flex flex-wrap gap-2 ${products.length > 0 && !showImport ? "hidden" : ""}`}>
        <input
          ref={fileRef}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          onChange={(e) => onFile(e.target.files?.[0])}
        />
        <button
          type="button"
          disabled={busy}
          onClick={() => fileRef.current?.click()}
          className="rounded-md bg-[#1B4332] px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {busy ? "Uploading…" : "Upload CSV"}
        </button>
        <button
          type="button"
          onClick={downloadTemplate}
          className="rounded-md border border-[#E2D9CE] bg-white px-4 py-2 text-sm text-[#3D3833]"
        >
          Download template
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-3 py-2 text-xs text-[#9A3412]"
        >
          <span>{error}</span>
          {products.length === 0 && (
            <button
              type="button"
              onClick={() => void load()}
              className="rounded-full bg-white px-3 py-1 font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
            >
              Retry
            </button>
          )}
        </div>
      )}
      {notice && (
        <p role="status" aria-live="polite" className="text-xs text-[#1B4332]">
          {notice}
        </p>
      )}

      {loading && products.length === 0 ? (
        <p className="text-xs text-[#6B645C]">Loading products...</p>
      ) : products.length > 0 ? (
        <div className="max-h-96 overflow-auto rounded-lg border border-[#E2D9CE] bg-white">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-[#F7F2EA] text-[#6B645C]">
              <tr>
                <th className="px-3 py-2">Product</th>
                <th className="whitespace-nowrap px-3 py-2">Price</th>
                <th className="px-3 py-2">Source</th>
                <th className="px-3 py-2">Active</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-[#EFE8DD]">
              {products.map((p) => (
                <tr key={p.id} className={p.is_active ? "" : "opacity-50"}>
                  <td className="max-w-[16rem] truncate px-3 py-2 font-medium text-[#1F1C18]">
                    {p.name}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-[#3D3833]">
                    {p.price != null && p.price !== "" ? `${p.currency} ${p.price}` : "—"}
                  </td>
                  <td className="px-3 py-2">
                    <span className={`rounded-full px-2 py-0.5 ${SOURCE_STYLE[p.source]}`}>
                      {SOURCE_LABEL[p.source] ?? p.source}
                    </span>
                  </td>
                  <td className="px-3 py-2">
                    <input
                      type="checkbox"
                      checked={p.is_active}
                      onChange={() => toggleActive(p)}
                      aria-label={`Show ${p.name} in chat`}
                    />
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right">
                    {confirmDeleteId === p.id ? (
                      <span className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void remove(p)}
                          className="font-semibold text-[#9A3412] hover:underline"
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="text-[#6B645C] hover:text-[#1F1C18]"
                        >
                          Cancel
                        </button>
                      </span>
                    ) : (
                      <button
                        type="button"
                        aria-label={`Delete ${p.name}`}
                        onClick={() => setConfirmDeleteId(p.id)}
                        className="text-[#C25934] hover:underline"
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-xs text-[#6B645C]">No products yet.</p>
      )}
    </div>
  );
}
