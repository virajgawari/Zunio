"use client";

import dynamic from "next/dynamic";
import { useState } from "react";
import { api, ApiError, type BusinessType, type Tenant } from "@/lib/api";

const LocationPicker = dynamic(
  () => import("./LocationPicker").then((m) => m.LocationPicker),
  { ssr: false }
);

export const BUSINESS_TYPE_OPTIONS: ReadonlyArray<{
  value: BusinessType;
  label: string;
  hint: string;
  booking: boolean;
  products: boolean;
}> = [
  { value: "services", label: "Services", hint: "Clinic, salon, consultant…", booking: true, products: false },
  { value: "ecommerce", label: "Online store", hint: "Sells products online", booking: false, products: true },
  { value: "restaurant", label: "Restaurant / cafe", hint: "Menu and reservations", booking: true, products: true },
  { value: "retail", label: "Shop", hint: "Physical store with products", booking: false, products: true },
  { value: "other", label: "Something else", hint: "Anything local", booking: true, products: false },
];

const CATEGORY_SUGGESTIONS = [
  "clinic", "salon", "spa", "consultant", "gym", "restaurant", "cafe", "boutique",
  "electronics store", "grocery", "tutor", "photographer", "repair shop",
];

const inputClass =
  "mt-1.5 block w-full rounded-md border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none";

/** Step 1 (create): type cards + free-text category. */
export function BusinessTypeFields({
  businessType,
  category,
  onType,
  onCategory,
}: {
  businessType: BusinessType;
  category: string;
  onType: (t: BusinessType) => void;
  onCategory: (c: string) => void;
}) {
  return (
    <div className="space-y-4 sm:col-span-2">
      <div>
        <span className="text-xs font-medium text-[#3D3833]">What does your business do?</span>
        <div className="mt-1.5 grid grid-cols-2 gap-2 sm:grid-cols-5">
          {BUSINESS_TYPE_OPTIONS.map((o) => (
            <button
              key={o.value}
              type="button"
              onClick={() => onType(o.value)}
              className={`rounded-xl border px-3 py-2 text-left text-xs transition-colors ${
                businessType === o.value
                  ? "border-[#1B4332] bg-[#E8F3EC] text-[#1B4332]"
                  : "border-[#E2D9CE] bg-white text-[#3D3833] hover:border-[#1B4332]"
              }`}
            >
              <span className="block font-semibold">{o.label}</span>
              <span className="block text-[10px] text-[#6B645C]">{o.hint}</span>
            </button>
          ))}
        </div>
      </div>
      <label className="block">
        <span className="text-xs font-medium text-[#3D3833]">Category (type your own)</span>
        <input
          required
          maxLength={64}
          list="business-category-suggestions"
          value={category}
          onChange={(e) => onCategory(e.target.value)}
          placeholder="e.g. dental clinic, bakery, mobile shop"
          className={inputClass}
        />
        <datalist id="business-category-suggestions">
          {CATEGORY_SUGGESTIONS.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </label>
    </div>
  );
}

/** Step 2 (edit): full profile card with toggles, website, address and map pin. */
export function BusinessProfileCard({
  tenant,
  onSaved,
}: {
  tenant: Tenant;
  onSaved: (t: Tenant) => void;
}) {
  const [type, setType] = useState<BusinessType>(tenant.business_type ?? "services");
  const [category, setCategory] = useState(tenant.business_category);
  const [booking, setBooking] = useState(tenant.booking_enabled !== false);
  const [products, setProducts] = useState(tenant.products_enabled === true);
  const [location, setLocation] = useState(tenant.location_enabled !== false);
  const [website, setWebsite] = useState(tenant.website_url ?? "");
  const [address, setAddress] = useState(tenant.address ?? "");
  const [lat, setLat] = useState<number | null>(tenant.latitude ?? null);
  const [lon, setLon] = useState<number | null>(tenant.longitude ?? null);
  const [pinTouched, setPinTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const pickType = (t: BusinessType) => {
    const o = BUSINESS_TYPE_OPTIONS.find((x) => x.value === t)!;
    setType(t);
    setBooking(o.booking);
    setProducts(o.products);
  };

  const save = async (opts: { geocode: boolean }) => {
    setBusy(true);
    setMsg(null);
    try {
      const payload: Parameters<typeof api.updateProfile>[1] = {
        business_type: type,
        business_category: category.trim() || tenant.business_category,
        booking_enabled: booking,
        products_enabled: products,
        location_enabled: location,
        website_url: website.trim() || null,
        address: address.trim() || null,
      };
      if (pinTouched && !opts.geocode && lat != null && lon != null) {
        payload.latitude = lat;
        payload.longitude = lon;
      }
      const res = await api.updateProfile(tenant.id, payload);
      onSaved(res.tenant);
      setLat(res.tenant.latitude ?? null);
      setLon(res.tenant.longitude ?? null);
      setPinTouched(false);
      setMsg({
        ok: res.geocode_status !== "not_found",
        text:
          res.geocode_status === "not_found"
            ? "Saved, but we couldn't find that address. Click the map to place the pin."
            : "Profile saved.",
      });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Could not save profile." });
    } finally {
      setBusy(false);
    }
  };

  const toggle = (label: string, value: boolean, set: (v: boolean) => void) => (
    <label className="flex items-center gap-2 text-xs text-[#3D3833]">
      <input type="checkbox" checked={value} onChange={(e) => set(e.target.checked)} />
      {label}
    </label>
  );

  return (
    <div className="space-y-4 rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6] p-5">
      <h3 className="text-sm font-semibold text-[#1F1C18]">Business profile</h3>
      <div className="grid gap-4 sm:grid-cols-2">
        <BusinessTypeFields
          businessType={type}
          category={category}
          onType={pickType}
          onCategory={setCategory}
        />
      </div>
      <div className="flex flex-wrap gap-4">
        {toggle("Take bookings", booking, setBooking)}
        {toggle("Sell products (product cards)", products, setProducts)}
        {toggle("Show location & map", location, setLocation)}
      </div>
      <label className="block">
        <span className="text-xs font-medium text-[#3D3833]">Website</span>
        <input
          type="url"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          placeholder="https://yourbusiness.in"
          className={inputClass}
        />
      </label>
      {location && (
        <div className="space-y-2">
          <label className="block">
            <span className="text-xs font-medium text-[#3D3833]">Address</span>
            <input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              maxLength={300}
              placeholder="Shop 4, MG Road, Pune 411001"
              className={inputClass}
            />
          </label>
          <LocationPicker
            latitude={lat}
            longitude={lon}
            onPick={(a, o) => {
              setLat(a);
              setLon(o);
              setPinTouched(true);
            }}
          />
          <p className="text-[11px] text-[#6B645C]">
            Saving a changed address finds the pin automatically. Click the map or drag the pin to
            adjust, then use “Save pin”.
          </p>
          <button
            type="button"
            disabled={busy || !pinTouched}
            onClick={() => void save({ geocode: false })}
            className="rounded-full border border-[#1B4332] px-4 py-1.5 text-xs font-semibold text-[#1B4332] disabled:opacity-40"
          >
            Save pin
          </button>
        </div>
      )}
      <div className="flex items-center gap-3">
        <button
          type="button"
          disabled={busy}
          onClick={() => void save({ geocode: true })}
          className="rounded-full bg-[#1B4332] px-5 py-2 text-sm font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
        >
          {busy ? "Saving..." : "Save profile"}
        </button>
        {msg && (
          <span className={`text-xs ${msg.ok ? "text-[#1B4332]" : "text-[#C25934]"}`}>{msg.text}</span>
        )}
      </div>
    </div>
  );
}
