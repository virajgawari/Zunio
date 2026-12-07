"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { api, ApiError, type BusinessType, type StructuredAddress, type Tenant } from "@/lib/api";
import { safeUrl } from "@/lib/safeUrl";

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
  "mt-1.5 block w-full rounded-md border border-[#E2D9CE] bg-white px-3 py-2 text-sm text-[#1F1C18] focus:border-[#1B4332] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30";

const KNOWN_COUNTRIES = new Set([
  "india",
  "united states",
  "usa",
  "united kingdom",
  "uk",
  "uae",
  "united arab emirates",
  "singapore",
  "australia",
  "canada",
  "germany",
]);

export function formatAddress(parts: StructuredAddress): string {
  return [
    parts.building_or_unit,
    parts.street,
    parts.landmark,
    parts.city,
    parts.state,
    parts.postal_code,
    parts.country,
  ]
    .map((p) => p.trim())
    .filter(Boolean)
    .join(", ");
}

export function parseAddress(raw: string | null | undefined): StructuredAddress {
  const empty: StructuredAddress = {
    building_or_unit: "",
    street: "",
    landmark: "",
    city: "",
    state: "",
    postal_code: "",
    country: "India",
  };
  const trimmed = (raw ?? "").trim();
  if (!trimmed) return empty;

  const segments = trimmed
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  if (segments.length === 0) return empty;

  let country = "";
  if (segments.length > 1 && KNOWN_COUNTRIES.has(segments[segments.length - 1].toLowerCase())) {
    country = segments.pop()!;
  }

  let postal_code = "";
  if (segments.length > 1 && /^(?=.*\d)[A-Za-z0-9 -]{4,10}$/.test(segments[segments.length - 1])) {
    postal_code = segments.pop()!;
  }

  const out: StructuredAddress = {
    building_or_unit: "",
    street: "",
    landmark: "",
    city: "",
    state: "",
    postal_code,
    country: country || "India",
  };

  if (segments.length === 1) {
    out.street = segments[0];
  } else if (segments.length === 2) {
    out.street = segments[0];
    out.city = segments[1];
  } else if (segments.length === 3) {
    out.building_or_unit = segments[0];
    out.street = segments[1];
    out.city = segments[2];
  } else if (segments.length === 4) {
    out.building_or_unit = segments[0];
    out.street = segments[1];
    out.city = segments[2];
    out.state = segments[3];
  } else {
    out.building_or_unit = segments[0];
    out.street = segments[1];
    out.landmark = segments.slice(2, segments.length - 2).join(", ");
    out.city = segments[segments.length - 2];
    out.state = segments[segments.length - 1];
  }
  return out;
}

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
        <div className="mt-1.5 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
          {BUSINESS_TYPE_OPTIONS.map((o) => (
            <button
              key={o.value}
              type="button"
              aria-pressed={businessType === o.value}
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
  const [addressParts, setAddressParts] = useState<StructuredAddress>(() => parseAddress(tenant.address));
  const [lat, setLat] = useState<number | null>(tenant.latitude ?? null);
  const [lon, setLon] = useState<number | null>(tenant.longitude ?? null);
  const [continueOnNoContext, setContinueOnNoContext] = useState(
    tenant.continue_chat_on_no_context !== false
  );
  const [contactName, setContactName] = useState(tenant.escalation_contact_name ?? "");
  const [contactPhone, setContactPhone] = useState(tenant.escalation_contact_phone ?? "");
  const [contactEmail, setContactEmail] = useState(tenant.escalation_contact_email ?? "");
  const [pinTouched, setPinTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [geocoding, setGeocoding] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    setWebsite(tenant.website_url ?? "");
  }, [tenant.website_url]);

  const updateAddressField = (field: keyof StructuredAddress, value: string) => {
    setAddressParts((prev) => ({ ...prev, [field]: value }));
    setPinTouched(false);
  };

  const formattedAddress = formatAddress(addressParts);
  const hasAddressDetails = Boolean(
    addressParts.building_or_unit.trim() ||
      addressParts.street.trim() ||
      addressParts.landmark.trim() ||
      addressParts.city.trim() ||
      addressParts.state.trim() ||
      addressParts.postal_code.trim()
  );

  const pickType = (t: BusinessType) => {
    const o = BUSINESS_TYPE_OPTIONS.find((x) => x.value === t)!;
    setType(t);
    setBooking(o.booking);
    setProducts(o.products);
  };

  const findOnMap = async () => {
    if (!hasAddressDetails) {
      setMsg({ ok: false, text: "Enter at least a street, city, or PIN code before finding on map." });
      return;
    }
    setGeocoding(true);
    setMsg(null);
    try {
      const res = await api.geocodeAddress(tenant.id, { address_parts: addressParts });
      if (res.found && res.latitude != null && res.longitude != null) {
        setLat(res.latitude);
        setLon(res.longitude);
        setPinTouched(true);
        setMsg({
          ok: true,
          text: "Pin found on map — drag to fine-tune, then click Save profile.",
        });
      } else {
        setMsg({
          ok: false,
          text: "Couldn't find that address automatically. Click the map to place your pin.",
        });
      }
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "Could not look up address." });
    } finally {
      setGeocoding(false);
    }
  };

  const save = async (opts: { geocode: boolean }) => {
    const trimmedWebsite = website.trim();
    if (trimmedWebsite && !safeUrl(trimmedWebsite)) {
      setMsg({ ok: false, text: "Enter a full website URL starting with http:// or https://" });
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const nextAddress = hasAddressDetails ? formattedAddress : "";
      const payload: Parameters<typeof api.updateProfile>[1] = {
        business_type: type,
        business_category: category.trim() || tenant.business_category,
        booking_enabled: booking,
        products_enabled: products,
        location_enabled: location,
        website_url: trimmedWebsite || null,
        address: nextAddress || null,
        escalation_contact_name: contactName.trim() || null,
        escalation_contact_phone: contactPhone.trim() || null,
        escalation_contact_email: contactEmail.trim() || null,
        continue_chat_on_no_context: continueOnNoContext,
        address_parts: hasAddressDetails
          ? addressParts
          : {
              building_or_unit: "",
              street: "",
              landmark: "",
              city: "",
              state: "",
              postal_code: "",
              country: "",
            },
      };
      if ((pinTouched || !opts.geocode) && lat != null && lon != null) {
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
        {toggle("Sell products & catalogue", products, setProducts)}
        {toggle("Show location & map", location, setLocation)}
      </div>
      <label className="block">
        <span className="text-xs font-medium text-[#3D3833]">Website</span>
        <input
          id="business-website-input"
          type="url"
          value={website}
          onChange={(e) => setWebsite(e.target.value)}
          placeholder="https://yourbusiness.in"
          className={inputClass}
        />
      </label>
      {location && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#1F1C18]">Business address</span>
            <button
              type="button"
              disabled={busy || geocoding || !hasAddressDetails}
              onClick={() => void findOnMap()}
              className="rounded-full border border-[#1B4332] bg-white px-3.5 py-1 text-xs font-semibold text-[#1B4332] hover:bg-[#E8F3EC] disabled:opacity-40"
            >
              {geocoding ? "Finding…" : "Find on map"}
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">
                Shop / Building / Floor (optional)
              </span>
              <input
                value={addressParts.building_or_unit}
                onChange={(e) => updateAddressField("building_or_unit", e.target.value)}
                maxLength={100}
                placeholder="Shop 4, Ground Floor"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">Street / Road / Area</span>
              <input
                value={addressParts.street}
                onChange={(e) => updateAddressField("street", e.target.value)}
                maxLength={120}
                placeholder="MG Road"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">Landmark (optional)</span>
              <input
                value={addressParts.landmark}
                onChange={(e) => updateAddressField("landmark", e.target.value)}
                maxLength={100}
                placeholder="Near Central Mall"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">City</span>
              <input
                value={addressParts.city}
                onChange={(e) => updateAddressField("city", e.target.value)}
                maxLength={80}
                placeholder="Bengaluru"
                className={inputClass}
              />
            </label>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">State / Province</span>
              <input
                value={addressParts.state}
                onChange={(e) => updateAddressField("state", e.target.value)}
                maxLength={80}
                placeholder="Karnataka"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">PIN / Postal Code</span>
              <input
                value={addressParts.postal_code}
                onChange={(e) => updateAddressField("postal_code", e.target.value)}
                maxLength={20}
                placeholder="560001"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="text-[11px] font-medium text-[#575049]">Country</span>
              <input
                value={addressParts.country}
                onChange={(e) => updateAddressField("country", e.target.value)}
                maxLength={60}
                placeholder="India"
                className={inputClass}
              />
            </label>
          </div>
          {hasAddressDetails && (
            <p className="rounded-lg border border-[#E6DFD5] bg-white px-3 py-2 text-xs text-[#3D3833]">
              <span className="font-medium text-[#6B645C]">Formatted address: </span>
              <span>{formattedAddress}</span>
            </p>
          )}
          <LocationPicker
            latitude={lat}
            longitude={lon}
            onPick={(a, o) => {
              setLat(a);
              setLon(o);
              setPinTouched(true);
            }}
          />
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#6B645C]">
            <span>
              Click &ldquo;Find on map&rdquo; or click/drag the pin directly, then save.
            </span>
            {lat != null && lon != null && (
              <span className="flex items-center gap-2 font-mono text-[#1F1C18]">
                <span>
                  {lat.toFixed(5)}, {lon.toFixed(5)}
                </span>
                <a
                  href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=17/${lat}/${lon}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-sans font-semibold text-[#1B4332] underline underline-offset-2"
                >
                  Verify on OpenStreetMap ↗
                </a>
              </span>
            )}
          </div>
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
      <div className="space-y-3 rounded-xl border border-[#E6DFD5] bg-white p-4">
        <div>
          <h4 className="text-xs font-semibold text-[#1F1C18]">
            Fallback contact (when AI lacks info)
          </h4>
          <p className="mt-0.5 text-[11px] text-[#6B645C]">
            When the AI doesn&apos;t have enough data to answer a question, it shares this
            person&apos;s contact details (defaults to the business owner if left blank).
          </p>
        </div>
        {toggle(
          "Keep chat open when AI doesn't have enough info (share contact details and keep answering other questions)",
          continueOnNoContext,
          setContinueOnNoContext
        )}
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="block">
            <span className="text-[11px] font-medium text-[#575049]">Contact person name</span>
            <input
              value={contactName}
              onChange={(e) => setContactName(e.target.value)}
              maxLength={120}
              placeholder="e.g. Front Desk / Rahul (defaults to owner)"
              className={inputClass}
            />
          </label>
          <label className="block">
            <span className="text-[11px] font-medium text-[#575049]">Contact phone / WhatsApp</span>
            <input
              value={contactPhone}
              onChange={(e) => setContactPhone(e.target.value)}
              maxLength={32}
              placeholder="e.g. +91 98765 43210 (defaults to owner)"
              className={inputClass}
            />
          </label>
          <label className="block">
            <span className="text-[11px] font-medium text-[#575049]">Contact email (optional)</span>
            <input
              type="email"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              maxLength={255}
              placeholder="desk@yourbusiness.in"
              className={inputClass}
            />
          </label>
        </div>
      </div>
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
          <span
            role={msg.ok ? "status" : "alert"}
            aria-live="polite"
            className={`text-xs ${msg.ok ? "text-[#1B4332]" : "text-[#9A3412]"}`}
          >
            {msg.text}
          </span>
        )}
      </div>
    </div>
  );
}
