"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { QrReceptionKit } from "@/components/QrReceptionKit";
import {
  BUSINESS_TYPE_OPTIONS,
  BusinessProfileCard,
  BusinessTypeFields,
} from "@/components/onboarding/BusinessProfileForm";
import { ProductsPanel } from "@/components/onboarding/ProductsPanel";
import { WebsiteCrawlPanel } from "@/components/onboarding/WebsiteCrawlPanel";
import { AnimatedCollapse, PageFadeIn } from "@/components/ui/MotionPrimitives";
import { normalizeTier, PLANS, type PlanTier } from "@/lib/plans";
import { BILLING_LIVE, GCAL_COMING_SOON, WHATSAPP_COMING_SOON } from "@/lib/features";
import {
  api,
  ApiError,
  type BusinessType,
  type InitialStaffInvite,
  type InvitedStaffResult,
  type KnowledgeChunkSummary,
  type ServiceDuration,
  type ServiceIntakeRule,
  type StaffRole,
  type Tenant,
} from "@/lib/api";

const WA_APP_ID = process.env.NEXT_PUBLIC_WHATSAPP_APP_ID ?? "";
const WA_CONFIG_ID = process.env.NEXT_PUBLIC_WHATSAPP_CONFIG_ID ?? "";
const WA_GRAPH_VERSION = process.env.NEXT_PUBLIC_WHATSAPP_API_VERSION ?? "v22.0";
const WA_SIGNUP_CONFIGURED = Boolean(WA_APP_ID && WA_CONFIG_ID);

type FbLoginResponse = { authResponse?: { code?: string } | null };
type FbSdk = {
  init: (opts: Record<string, unknown>) => void;
  login: (cb: (res: FbLoginResponse) => void, opts: Record<string, unknown>) => void;
};

function loadFacebookSdk(): Promise<FbSdk> {
  const w = window as unknown as { FB?: FbSdk; fbAsyncInit?: () => void };
  const init = (fb: FbSdk) => {
    fb.init({ appId: WA_APP_ID, autoLogAppEvents: true, xfbml: false, version: WA_GRAPH_VERSION });
    return fb;
  };
  return new Promise((resolve, reject) => {
    if (w.FB) return resolve(init(w.FB));
    w.fbAsyncInit = () => (w.FB ? resolve(init(w.FB)) : reject(new Error("Facebook SDK missing")));
    const script = document.createElement("script");
    script.src = "https://connect.facebook.net/en_US/sdk.js";
    script.async = true;
    script.onerror = () => reject(new Error("Could not load Facebook. Check your connection or ad blocker."));
    document.body.appendChild(script);
  });
}

const INTAKE_RULE_PRESETS: ReadonlyArray<{ label: string; rule: ServiceIntakeRule }> = [
  {
    label: "+ Clinic: First visit or follow-up?",
    rule: {
      service_keyword: "Consultation",
      question: "Is this your first visit or a follow-up, and do you have any swelling or pain?",
      required: true,
    },
  },
  {
    label: "+ Salon: Any allergies or recent dye?",
    rule: {
      service_keyword: "Keratin",
      question: "Have you had any scalp allergies, henna, or box dye in the last 30 days?",
      required: true,
    },
  },
  {
    label: "+ All Services: Quick pre-visit note",
    rule: {
      service_keyword: "All Services",
      question: "Is this your first visit with us, and are there any allergies we should know about?",
      required: true,
    },
  },
];

const STEPS = [
  { id: 1, num: "1", title: "Business Details", subtitle: "Name & open hours" },
  { id: 2, num: "2", title: "Business Knowledge", subtitle: "Website, info & FAQs" },
  { id: 3, num: "3", title: "Choose Plan", subtitle: "Pick a reply allowance" },
  { id: 4, num: "4", title: "Connect Apps", subtitle: WHATSAPP_COMING_SOON && GCAL_COMING_SOON ? "Coming soon" : "WhatsApp & Calendar" },
] as const;

const KNOWLEDGE_TEMPLATES: ReadonlyArray<{ label: string; title: string; text: string }> = [
  {
    label: "+ Services & Pricing",
    title: "Services & Pricing",
    text: "Consultation: Rs. 500 (30 mins)\nStandard Service: Rs. 1,500 (45 mins)\nTimings: Mon-Sat 10 AM to 7 PM",
  },
  {
    label: "+ Products & Delivery",
    title: "Products & Delivery",
    text: "Signature Item: Rs. 1,299 (In stock)\nDelivery: 2-4 business days\nReturns: 7-day easy exchange",
  },
  {
    label: "+ FAQs & Policies",
    title: "FAQs & Policies",
    text: "Parking: Free customer parking available\nRescheduling: Free up to 4 hours before slot\nPayment: UPI, cards, and cash accepted",
  },
  {
    label: "+ Hours & Location",
    title: "Hours & Location",
    text: "Open: Mon-Sat 10:00 AM to 7:00 PM (Sunday closed)\nWalk-ins welcome, prior booking recommended",
  },
];

const DEFAULT_HOURS: Record<string, string[]> = {
  mon: ["10:00", "19:00"],
  tue: ["10:00", "19:00"],
  wed: ["10:00", "19:00"],
  thu: ["10:00", "19:00"],
  fri: ["10:00", "19:00"],
  sat: ["10:00", "19:00"],
};

/** Accordion card used to keep Step 2 compact and animated. */
function Collapsible({
  title,
  hint,
  badge,
  defaultOpen = false,
  forceOpen = false,
  children,
}: {
  title: string;
  hint?: string;
  badge?: string;
  defaultOpen?: boolean;
  forceOpen?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen || forceOpen);
  const reduce = useReducedMotion();
  useEffect(() => {
    if (forceOpen) setOpen(true);
  }, [forceOpen]);
  return (
    <div className="rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6]">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between gap-3 rounded-2xl px-5 py-3.5 text-left"
      >
        <span className="min-w-0">
          <span className="block text-sm font-semibold text-[#1F1C18]">{title}</span>
          {hint && <span className="mt-0.5 block text-xs text-[#6B645C]">{hint}</span>}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {badge && (
            <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] font-medium text-[#575049] ring-1 ring-inset ring-[#E2D9CE]">
              {badge}
            </span>
          )}
          <motion.svg
            viewBox="0 0 20 20"
            className="h-4 w-4 text-[#6B645C]"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            aria-hidden="true"
            animate={reduce ? undefined : { rotate: open ? 180 : 0 }}
            transition={{ duration: 0.22 }}
          >
            <path d="M5 8l5 5 5-5" strokeLinecap="round" strokeLinejoin="round" />
          </motion.svg>
        </span>
      </button>
      <AnimatedCollapse open={open}>
        <div className="space-y-4 border-t border-[#EFEAE2] px-5 pb-5 pt-4">{children}</div>
      </AnimatedCollapse>
    </div>
  );
}

export default function OnboardingPage() {
  const router = useRouter();
  const reduce = useReducedMotion();
  const [step, setStep] = useState<number>(1);
  const [authChecking, setAuthChecking] = useState(true);
  const [initialStaff, setInitialStaff] = useState<InitialStaffInvite[]>([]);
  const [invitedStaffResults, setInvitedStaffResults] = useState<InvitedStaffResult[]>([]);
  const [copiedInviteIdx, setCopiedInviteIdx] = useState<number | null>(null);
  const [productsRefresh, setProductsRefresh] = useState(0);
  const [servicesDirty, setServicesDirty] = useState(false);
  const [intakeDirty, setIntakeDirty] = useState(false);
  const [qrExpanded, setQrExpanded] = useState(false);
  const [existingTenants, setExistingTenants] = useState<Tenant[]>([]);
  const [activeTenant, setActiveTenant] = useState<Tenant | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Step 1 form
  const [businessName, setBusinessName] = useState("");
  const [category, setCategory] = useState("");
  const [businessType, setBusinessType] = useState<BusinessType>("services");
  const [takesAppointments, setTakesAppointments] = useState<boolean>(true);
  const [timezone, setTimezone] = useState("Asia/Kolkata");
  const [ownerName, setOwnerName] = useState("");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [ownerPhone, setOwnerPhone] = useState("+91");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [openTime, setOpenTime] = useState("10:00");
  const [closeTime, setCloseTime] = useState("19:00");

  // Step 2 knowledge & pre-visit intake rules
  const [ingestTab, setIngestTab] = useState<"text" | "url" | "file">("text");
  const [rateCardLabel, setRateCardLabel] = useState("Business Info & FAQs");
  const [rateCardText, setRateCardText] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [chunks, setChunks] = useState<KnowledgeChunkSummary[]>([]);
  const [chunksError, setChunksError] = useState<string | null>(null);
  const [editingChunkId, setEditingChunkId] = useState<string | null>(null);
  const [editingChunkText, setEditingChunkText] = useState("");
  const [chunkFilter, setChunkFilter] = useState("");
  const [expandedChunks, setExpandedChunks] = useState<Set<string>>(new Set());
  const [intakeRules, setIntakeRules] = useState<ServiceIntakeRule[]>([]);
  const [newRuleService, setNewRuleService] = useState("");
  const [newRuleQuestion, setNewRuleQuestion] = useState("");
  const [newRuleRequired, setNewRuleRequired] = useState(true);
  const [savingIntake, setSavingIntake] = useState(false);
  const [services, setServices] = useState<ServiceDuration[]>([]);
  const [capacity, setCapacity] = useState(1);
  const [capacityText, setCapacityText] = useState("1");
  const [newServiceName, setNewServiceName] = useState("");
  const [newServiceMinutes, setNewServiceMinutes] = useState("30");
  const [savingServices, setSavingServices] = useState(false);

  // Step 3 GCal
  const [gcalAuthUrl, setGcalAuthUrl] = useState<string | null>(null);
  const [gcalConfigured, setGcalConfigured] = useState<boolean>(false);

  // Step 4 WhatsApp v4 & Billing
  const [waWabaId, setWaWabaId] = useState("");
  const [waPhoneId, setWaPhoneId] = useState("");
  const [waDisplayPhone, setWaDisplayPhone] = useState("");
  const [waSignupBusy, setWaSignupBusy] = useState(false);
  const [waToken, setWaToken] = useState("");
  const [billingRegion, setBillingRegion] = useState<"razorpay" | "dodo">("razorpay");
  const [planTier, setPlanTier] = useState<PlanTier>("starter");
  const [planMessage, setPlanMessage] = useState<string | null>(null);

  // A logged-in vendor resumes their own workspace; only admins get the tenant picker.
  useEffect(() => {
    let cancelled = false;
    api
      .me()
      .then((me) => {
        if (cancelled) return;
        if (me.staff_role === "receptionist") {
          router.replace("/desk");
          return;
        }
        setActiveTenant(me);
        setStep(2);
        if (me.role === "admin") {
          api
            .listTenants()
            .then((list) => {
              if (!cancelled) setExistingTenants(list);
            })
            .catch(() => {});
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setAuthChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const goToStep = (next: 1 | 2 | 3 | 4, opts?: { keepNotice?: boolean }) => {
    setStep(next);
    setError(null);
    if (!opts?.keepNotice) setNotice(null);
    if (typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  };

  useEffect(() => {
    if (!activeTenant) return;
    setPlanTier(normalizeTier(activeTenant.plan_tier));
    setBillingRegion(activeTenant.billing_provider === "dodo" ? "dodo" : "razorpay");
    setServicesDirty(false);
    setIntakeDirty(false);
    setChunksError(null);
    api
      .listKnowledge(activeTenant.id)
      .then((list) => {
        setChunks(list);
        setChunksError(null);
      })
      .catch((err) => {
        setChunks([]);
        setChunksError(err instanceof ApiError ? err.message : "Could not load saved entries.");
      });
    setIntakeRules(activeTenant.service_intake_rules ?? []);
    api
      .getIntakeRules(activeTenant.id)
      .then((res) => setIntakeRules(res.rules))
      .catch(() => {});
    const initialCap = activeTenant.capacity ?? 1;
    setServices(activeTenant.service_catalog ?? []);
    setCapacity(initialCap);
    setCapacityText(String(initialCap));
    api
      .getServices(activeTenant.id)
      .then((res) => {
        setServices(res.services);
        setCapacity(res.capacity);
        setCapacityText(String(res.capacity));
      })
      .catch(() => {});
  }, [activeTenant]);

  const handleSelectExisting = (tenantId: string) => {
    const found = existingTenants.find((t) => t.id === tenantId) ?? null;
    setActiveTenant(found);
    setError(null);
    setNotice(found ? `Loaded workspace for ${found.business_name}.` : null);
    if (found) setStep(2);
  };

  const handleCreateTenant = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (ownerPhone.replace(/\D/g, "").length < 10) {
      setError("Enter a valid mobile number with country code.");
      return;
    }
    if (openTime >= closeTime) {
      setError("Closing time must be after opening time.");
      return;
    }
    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }
    setBusy(true);
    try {
      const hours: Record<string, string[]> = {};
      for (const day of Object.keys(DEFAULT_HOURS)) {
        hours[day] = [openTime, closeTime];
      }
      const validStaff = initialStaff
        .map((s) => ({ ...s, name: s.name.trim(), email: s.email.trim().toLowerCase() }))
        .filter((s) => s.name.length >= 2 && s.email.includes("@"));
      const { tenant: created, invited_staff } = await api.register({
        business_name: businessName,
        business_category: category,
        business_type: businessType,
        booking_enabled: takesAppointments,
        timezone,
        owner_name: ownerName,
        owner_email: ownerEmail,
        owner_whatsapp_phone: ownerPhone,
        password,
        working_hours: hours,
        initial_staff: validStaff,
      });
      setPassword("");
      setConfirmPassword("");
      setInitialStaff([]);
      setInvitedStaffResults(invited_staff ?? []);
      setActiveTenant(created);
      setExistingTenants((prev) => [created, ...prev]);
      setNotice(`Workspace created for ${created.business_name} (7-day trial, Draft Mode).`);
      setStep(2);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create business profile.");
    } finally {
      setBusy(false);
    }
  };

  const handleIngest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTenant) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      let res: { chunks_created: number };
      if (ingestTab === "text") {
        res = await api.ingestText(activeTenant.id, {
          source_label: rateCardLabel,
          content: rateCardText,
        });
        setRateCardText("");
      } else {
        if (!selectedFile) {
          setError("Choose a PDF or image rate card first.");
          setBusy(false);
          return;
        }
        const base64 = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => {
            const raw = String(reader.result ?? "");
            const commaIdx = raw.indexOf(",");
            resolve(commaIdx >= 0 ? raw.slice(commaIdx + 1) : raw);
          };
          reader.onerror = () => reject(new Error("Could not read file."));
          reader.readAsDataURL(selectedFile);
        });
        res = await api.uploadRateCard(activeTenant.id, {
          filename: selectedFile.name,
          mime_type: selectedFile.type || "application/pdf",
          content_base64: base64,
        });
        setSelectedFile(null);
      }

      const refreshed = await api.listKnowledge(activeTenant.id);
      setChunks(refreshed);
      setChunksError(null);
      setNotice(
        `Saved ${res.chunks_created} price & FAQ ${res.chunks_created === 1 ? "entry" : "entries"}.`
      );
      setQrExpanded(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Knowledge ingestion failed.");
    } finally {
      setBusy(false);
    }
  };

  const refreshChunks = async (tenantId: string) => {
    try {
      setChunks(await api.listKnowledge(tenantId));
      setChunksError(null);
    } catch (err) {
      setChunksError(err instanceof ApiError ? err.message : "Could not load saved entries.");
    }
  };

  const handleSaveChunkEdit = async (chunkId: string) => {
    if (!activeTenant) return;
    const content = editingChunkText.trim();
    if (!content) {
      setError("Entry text cannot be empty. Use Delete to remove it.");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.updateKnowledge(activeTenant.id, chunkId, { content });
      await refreshChunks(activeTenant.id);
      setEditingChunkId(null);
      setEditingChunkText("");
      setNotice("Entry updated.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not update entry.");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteChunk = async (chunkId: string) => {
    if (!activeTenant) return;
    if (!window.confirm("Delete this entry? The assistant will stop using it.")) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteKnowledge(activeTenant.id, chunkId);
      await refreshChunks(activeTenant.id);
      if (editingChunkId === chunkId) setEditingChunkId(null);
      setNotice("Entry deleted.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not delete entry.");
    } finally {
      setBusy(false);
    }
  };

  const handleReplaceRateCard = async () => {
    if (!activeTenant) return;
    const content = rateCardText.trim();
    const label = rateCardLabel.trim();
    if (!content || !label) {
      setError("Paste the new rate card text and give it a label before replacing.");
      return;
    }
    if (
      !window.confirm(
        "Replace ALL saved prices & FAQs with this text? Old entries will no longer be used."
      )
    )
      return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.replaceKnowledge(activeTenant.id, { content, source_label: label });
      setRateCardText("");
      await refreshChunks(activeTenant.id);
      setNotice(`Rate card replaced (${res.chunks_deactivated} old entr${res.chunks_deactivated === 1 ? "y" : "ies"} retired).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not replace rate card.");
    } finally {
      setBusy(false);
    }
  };

  const handleAddIntakeRule = () => {
    const kw = newRuleService.trim();
    const q = newRuleQuestion.trim();
    if (!kw || q.length < 3) {
      setError("Enter both a service keyword and a pre-visit question (at least 3 characters).");
      return;
    }
    setError(null);
    setIntakeRules((prev) => [...prev, { service_keyword: kw, question: q, required: newRuleRequired }]);
    setIntakeDirty(true);
    setNewRuleService("");
    setNewRuleQuestion("");
    setNewRuleRequired(true);
  };

  const handleApplyIntakePreset = (preset: ServiceIntakeRule) => {
    setError(null);
    setIntakeRules((prev) => {
      const exists = prev.some(
        (r) =>
          r.service_keyword.toLowerCase() === preset.service_keyword.toLowerCase() &&
          r.question.toLowerCase() === preset.question.toLowerCase()
      );
      if (!exists) setIntakeDirty(true);
      return exists ? prev : [...prev, { ...preset }];
    });
  };

  const handleRemoveIntakeRule = (index: number) => {
    setIntakeRules((prev) => prev.filter((_, idx) => idx !== index));
    setIntakeDirty(true);
  };

  const handleSaveIntakeRules = async () => {
    if (!activeTenant) return;
    setSavingIntake(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.updateIntakeRules(activeTenant.id, intakeRules);
      setIntakeRules(res.rules);
      const updatedTenant: Tenant = { ...activeTenant, service_intake_rules: res.rules };
      setActiveTenant(updatedTenant);
      setExistingTenants((prev) =>
        prev.map((t) => (t.id === updatedTenant.id ? updatedTenant : t))
      );
      setNotice(
        `Saved ${res.rules.length} pre-visit safety & intake rule(s) for ${activeTenant.business_name}.`
      );
      setIntakeDirty(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save pre-visit intake rules.");
    } finally {
      setSavingIntake(false);
    }
  };

  const handleAddService = () => {
    const name = newServiceName.trim();
    const minutes = Number.parseInt(newServiceMinutes, 10);
    if (!name || !Number.isFinite(minutes) || minutes < 5 || minutes > 720) {
      setError("Enter a service name and how long it takes (5 to 720 minutes).");
      return;
    }
    setError(null);
    setServices((prev) => [
      ...prev.filter((s) => s.service_keyword.toLowerCase() !== name.toLowerCase()),
      { service_keyword: name, duration_minutes: minutes },
    ]);
    setServicesDirty(true);
    setNewServiceName("");
    setNewServiceMinutes("30");
  };

  const handleSaveServices = async () => {
    if (!activeTenant) return;
    const cap = Math.min(50, Math.max(1, Math.round(capacity) || 1));
    setSavingServices(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.updateServices(activeTenant.id, services, cap);
      setServices(res.services);
      setCapacity(res.capacity);
      const updatedTenant: Tenant = {
        ...activeTenant,
        service_catalog: res.services,
        capacity: res.capacity,
      };
      setActiveTenant(updatedTenant);
      setExistingTenants((prev) =>
        prev.map((t) => (t.id === updatedTenant.id ? updatedTenant : t))
      );
      setNotice(
        `Saved ${res.services.length} service time(s); ${res.capacity} customer(s) can be served at once.`
      );
      setServicesDirty(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save service times.");
    } finally {
      setSavingServices(false);
    }
  };

  const handleStartGcal = async () => {
    if (!activeTenant) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.startGcalOAuth(activeTenant.id);
      setGcalAuthUrl(res.auth_url);
      setGcalConfigured(res.configured);
      if (res.configured) {
        window.open(res.auth_url, "_blank", "noopener,noreferrer");
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not initialize Google Calendar OAuth.");
    } finally {
      setBusy(false);
    }
  };

  const markWhatsAppConnected = (
    t: Tenant,
    ids: { waba_id?: string; phone_number_id?: string; display_phone?: string }
  ) =>
    setActiveTenant({
      ...t,
      waba_id: ids.waba_id || t.waba_id,
      whatsapp_phone_id: ids.phone_number_id || t.whatsapp_phone_id,
      whatsapp_display_phone: ids.display_phone || t.whatsapp_display_phone,
      whatsapp_connected: true,
    });

  const handleEmbeddedSignup = async () => {
    if (!activeTenant) return;
    setWaSignupBusy(true);
    setError(null);
    setNotice(null);
    const state: { session: { waba_id?: string; phone_number_id?: string } | null; cancelled: boolean } = {
      session: null,
      cancelled: false,
    };
    const onMessage = (event: MessageEvent) => {
      if (!/^https:\/\/(www|web)\.facebook\.com$/.test(event.origin)) return;
      try {
        const data = typeof event.data === "string" ? JSON.parse(event.data) : event.data;
        if (data?.type !== "WA_EMBEDDED_SIGNUP") return;
        if (data.event === "CANCEL") state.cancelled = true;
        else if (data.data?.phone_number_id || data.data?.waba_id) state.session = data.data;
      } catch {
        /* not a JSON message */
      }
    };
    window.addEventListener("message", onMessage);
    try {
      const fb = await loadFacebookSdk();
      const code = await new Promise<string | null>((resolve) => {
        fb.login((res) => resolve(res.authResponse?.code ?? null), {
          config_id: WA_CONFIG_ID,
          response_type: "code",
          override_default_response_type: true,
          extras: { setup: {}, featureType: "", sessionInfoVersion: "3" },
        });
      });
      if (!code) {
        setNotice(state.cancelled ? "WhatsApp setup was cancelled. You can try again any time." : "WhatsApp setup was not completed.");
        return;
      }
      for (let i = 0; i < 20 && !state.session?.phone_number_id; i++) {
        await new Promise((r) => setTimeout(r, 250));
      }
      const ids = state.session ?? {};
      if (!ids.phone_number_id) {
        setError("Meta did not return your WhatsApp number. Please try again.");
        return;
      }
      const res = await api.connectWhatsApp(activeTenant.id, {
        code,
        waba_id: ids.waba_id,
        phone_number_id: ids.phone_number_id,
      });
      markWhatsAppConnected(activeTenant, ids);
      setNotice(
        res.subscribed_webhook
          ? "WhatsApp connected and webhook subscribed."
          : "WhatsApp connected."
      );
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error ? err.message : "WhatsApp connection failed."
      );
    } finally {
      window.removeEventListener("message", onMessage);
      setWaSignupBusy(false);
    }
  };

  const handleConnectWhatsApp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTenant) return;
    if (!waToken.trim()) {
      setError("Enter your Permanent Access Token to save WhatsApp credentials.");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.connectWhatsApp(activeTenant.id, {
        waba_id: waWabaId.trim() || undefined,
        phone_number_id: waPhoneId.trim() || undefined,
        display_phone: waDisplayPhone.trim() || undefined,
        access_token: waToken.trim(),
      });
      markWhatsAppConnected(activeTenant, {
        waba_id: waWabaId.trim(),
        phone_number_id: waPhoneId.trim(),
        display_phone: waDisplayPhone.trim(),
      });
      setNotice(
        res.subscribed_webhook
          ? "WhatsApp connected & webhook subscribed."
          : "WhatsApp credentials encrypted and saved."
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "WhatsApp connection failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleSelectPlan = async (): Promise<boolean> => {
    if (!activeTenant) return false;
    setBusy(true);
    setError(null);
    try {
      const res = await api.selectPlan(activeTenant.id, {
        provider: billingRegion,
        plan_tier: planTier,
      });
      setActiveTenant({
        ...activeTenant,
        billing_provider: res.billing_provider,
        plan_tier: res.plan_tier,
        plan_status: res.plan_status,
      });
      setPlanMessage(res.checkout_hint);
      if (res.checkout_hint) setNotice(res.checkout_hint);
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save billing plan.");
      return false;
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "mt-1.5 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2.5 text-sm text-[#1F1C18] placeholder:text-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 transition-colors";

  const formatChunkSourceType = (sourceType: string) => {
    if (sourceType === "text") return "Manual Notes";
    if (sourceType === "url") return "Website";
    if (sourceType === "file") return "Uploaded Doc";
    return sourceType;
  };

  return (
    <main className="mx-auto max-w-5xl px-5 py-9 sm:px-8">
      <PageFadeIn>
      <div className="flex flex-wrap items-end justify-between gap-4 pb-6">
        <div>
          <h1 className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18] sm:text-3xl">
            Business Setup &amp; Knowledge
          </h1>
          <p className="mt-1 text-sm text-[#6B645C]">
            Finish Steps 1 &amp; 2 to get your live booking link and printable QR code.
          </p>
        </div>

        {existingTenants.length > 0 && (
          <div className="flex shrink-0 items-center gap-2">
            <label htmlFor="resume-tenant" className="text-xs font-medium text-[#6B645C]">
              Edit existing
            </label>
            <select
              id="resume-tenant"
              value={activeTenant?.id ?? ""}
              onChange={(e) => handleSelectExisting(e.target.value)}
              className="rounded-full border border-[#E2D9CE] bg-white px-3.5 py-1.5 text-xs font-medium text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
            >
              <option value="">+ New business</option>
              {existingTenants.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.business_name} ({t.plan_status})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      {authChecking ? (
        <p role="status" className="py-12 text-center text-sm text-[#6B645C]">
          Loading your business setup…
        </p>
      ) : (
        <>
      {/* Warm Horizontal Stepper + Animated Progress Fill */}
      <div className="space-y-2.5">
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#EAE3D9]">
          <motion.div
            className="h-full rounded-full bg-[#1B4332]"
            initial={reduce ? false : { width: 0 }}
            animate={{ width: `${(step / STEPS.length) * 100}%` }}
            transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 220, damping: 28 }}
          />
        </div>
        <ol className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          {STEPS.map((s) => {
            const isCurrent = step === s.id;
            const isDone = Boolean(activeTenant) && s.id < step;
            const isLocked = s.id > 1 && !activeTenant;
            return (
              <li key={s.id}>
                <button
                  type="button"
                  disabled={isLocked}
                  aria-current={isCurrent ? "step" : undefined}
                  onClick={() => goToStep(s.id)}
                  className={`w-full rounded-2xl border px-4 py-3 text-left transition-all ${
                    isCurrent
                      ? "border-[#1B4332] bg-white shadow-[0_1px_2px_rgba(31,28,24,0.05),0_8px_20px_-12px_rgba(27,67,50,0.22)]"
                      : isLocked
                        ? "cursor-not-allowed border-[#EAE3D9] bg-[#F2EDE6]/60 opacity-60"
                        : "border-[#E6DFD5] bg-white/80 hover:border-[#CFC4B5] hover:bg-white"
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className={`flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-semibold ${
                        isCurrent
                          ? "bg-[#1B4332] text-white"
                          : isDone
                            ? "bg-[#E8F3EC] text-[#1B4332]"
                            : "bg-[#EFEAE2] text-[#6B645C]"
                      }`}
                    >
                      {isDone ? "✓" : s.num}
                    </span>
                    <span className="truncate text-xs font-semibold text-[#1F1C18]">{s.title}</span>
                  </div>
                  <p className="mt-1 truncate text-[11px] text-[#6B645C]">{s.subtitle}</p>
                </button>
              </li>
            );
          })}
        </ol>
      </div>

      {/* Main Form Card */}
      <section className="card-elevated mt-6 rounded-3xl p-6 sm:p-8">
        {error && (
          <div
            role="alert"
            className="mb-5 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
          >
            {error}
          </div>
        )}
        {notice && (
          <div
            role="status"
            aria-live="polite"
            className="mb-5 rounded-2xl border border-[#CBE4D3] bg-[#E8F3EC] px-4 py-3 text-sm text-[#1B4332]"
          >
            {notice}
          </div>
        )}

        <AnimatePresence mode="wait">
        <motion.div
          key={step}
          initial={reduce ? false : { opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={reduce ? undefined : { opacity: 0, y: -6 }}
          transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
        >

        {/* STEP 1 */}
        {step === 1 && activeTenant && (
          <div className="space-y-5">
            <div>
              <h2 className="text-base font-semibold text-[#1F1C18]">
                {activeTenant.business_name}
              </h2>
              <p className="mt-1 text-sm text-[#6B645C]">
                Your business account is active. You can update your category, website, address,
                and map pin in Step 2.
              </p>
            </div>
            <dl className="grid gap-4 rounded-2xl border border-[#E6DFD5] bg-[#FBF9F6] p-5 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium text-[#6B645C]">Category</dt>
                <dd className="mt-0.5 font-medium text-[#1F1C18]">
                  {activeTenant.business_category}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-[#6B645C]">Owner</dt>
                <dd className="mt-0.5 font-medium text-[#1F1C18]">
                  {activeTenant.owner_name} ({activeTenant.owner_email})
                </dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-[#6B645C]">Alert mobile</dt>
                <dd className="mt-0.5 font-mono text-[#1F1C18]">
                  {activeTenant.owner_whatsapp_phone}
                </dd>
              </div>
              <div>
                <dt className="text-xs font-medium text-[#6B645C]">Timezone</dt>
                <dd className="mt-0.5 font-medium text-[#1F1C18]">{activeTenant.timezone}</dd>
              </div>
            </dl>
            <div className="border-t border-[#EFEAE2] pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-medium text-[#3D3832]">
                    Team accounts (optional)
                  </p>
                  <p className="mt-0.5 text-[11px] text-[#6B645C]">
                    Invite a receptionist for ZeroLeak Desk or an admin for the Dashboard. We&apos;ll send each person an email invite link to set their own password.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setInitialStaff((prev) =>
                      prev.length >= 10 ? prev : [...prev, { name: "", email: "", role: "receptionist" }],
                    )
                  }
                  className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1 text-xs font-semibold text-[#1B4332] hover:bg-[#FAF8F5]"
                >
                  + Add team member
                </button>
              </div>
              {initialStaff.length > 0 && (
                <div className="mt-3 space-y-2.5">
                  {initialStaff.map((member, idx) => (
                    <div
                      key={idx}
                      className="grid gap-2 rounded-2xl border border-[#EFEAE2] bg-[#FAF8F5] p-3 sm:grid-cols-[1fr_1.2fr_140px_auto]"
                    >
                      <input
                        type="text"
                        placeholder="Staff name"
                        value={member.name}
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, name: e.target.value } : row)),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      />
                      <input
                        type="email"
                        placeholder="staff@business.in"
                        value={member.email}
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, email: e.target.value } : row)),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      />
                      <select
                        value={member.role}
                        aria-label="Staff role"
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) =>
                              i === idx ? { ...row, role: e.target.value as StaffRole } : row,
                            ),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-2.5 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      >
                        <option value="receptionist">Receptionist</option>
                        <option value="admin">Admin</option>
                      </select>
                      <button
                        type="button"
                        onClick={() =>
                          setInitialStaff((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="rounded-xl px-2.5 py-2 text-xs font-medium text-[#9A3412] hover:bg-[#FDF2EE]"
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                onClick={() => goToStep(2)}
                className="min-h-11 rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326]"
              >
                Continue to Prices &amp; FAQs →
              </button>
            </div>
          </div>
        )}

        {step === 1 && !activeTenant && (
          <form onSubmit={handleCreateTenant} className="space-y-5">
            <div>
              <h2 className="text-base font-semibold text-[#1F1C18]">
                Tell us about your business
              </h2>
              <p className="mt-1 text-sm text-[#6B645C]">
                Customers will only be offered appointment slots within the open hours you set
                below.
              </p>
              <p className="mt-1 text-sm text-[#6B645C]">
                Already set up?{" "}
                <Link
                  href="/login?next=/onboarding"
                  className="font-semibold text-[#1B4332] hover:underline"
                >
                  Log in
                </Link>
              </p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Business name</span>
                <input
                  required
                  value={businessName}
                  onChange={(e) => setBusinessName(e.target.value)}
                  placeholder="e.g. Aura Salon, Wolf Motors, SmileCare Clinic"
                  className={inputClass}
                />
              </label>

              <BusinessTypeFields
                businessType={businessType}
                category={category}
                onType={(next) => {
                  setBusinessType(next);
                  const opt = BUSINESS_TYPE_OPTIONS.find((o) => o.value === next);
                  if (opt) setTakesAppointments(opt.booking);
                }}
                onCategory={setCategory}
              />

              <div className="sm:col-span-2">
                <span className="text-xs font-medium text-[#3D3833]">
                  Do you take appointments?
                </span>
                <div className="mt-2 grid gap-2.5 sm:grid-cols-2">
                  <button
                    type="button"
                    onClick={() => setTakesAppointments(true)}
                    className={`rounded-xl border px-3.5 py-2.5 text-left transition ${
                      takesAppointments
                        ? "border-[#1B4332] bg-[#F2F7F4] text-[#1F1C18] ring-1 ring-[#1B4332]"
                        : "border-[#E2D9CE] bg-white text-[#575049] hover:border-[#C8BFB3]"
                    }`}
                  >
                    <p className="text-xs font-semibold">Yes, take appointments &amp; tokens</p>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      Customers can book time slots or join your live token queue via chat and QR.
                    </p>
                  </button>
                  <button
                    type="button"
                    onClick={() => setTakesAppointments(false)}
                    className={`rounded-xl border px-3.5 py-2.5 text-left transition ${
                      !takesAppointments
                        ? "border-[#1B4332] bg-[#F2F7F4] text-[#1F1C18] ring-1 ring-[#1B4332]"
                        : "border-[#E2D9CE] bg-white text-[#575049] hover:border-[#C8BFB3]"
                    }`}
                  >
                    <p className="text-xs font-semibold">No, info chatbot only</p>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      Customers chat for prices, FAQs, and business info. No slots, tokens, or queue — QR opens chat directly.
                    </p>
                  </button>
                </div>
              </div>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Owner full name</span>
                <input
                  required
                  value={ownerName}
                  onChange={(e) => setOwnerName(e.target.value)}
                  placeholder="Dr. Ananya Rao"
                  className={inputClass}
                />
              </label>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Owner email</span>
                <input
                  required
                  type="email"
                  value={ownerEmail}
                  onChange={(e) => setOwnerEmail(e.target.value)}
                  placeholder="ananya@smilecare.in"
                  className={inputClass}
                />
              </label>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">
                  Your mobile number (for alerts)
                </span>
                <input
                  required
                  type="tel"
                  inputMode="tel"
                  value={ownerPhone}
                  onChange={(e) => setOwnerPhone(e.target.value)}
                  placeholder="+919820012345"
                  className={`${inputClass} font-mono`}
                />
                <span className="mt-1 block text-[11px] text-[#6B645C]">
                  Include country code (e.g. +91 for India)
                </span>
              </label>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Password</span>
                <input
                  required
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={inputClass}
                />
                <span className="mt-1 block text-[11px] text-[#6B645C]">
                  At least 8 characters. You will use it to log in.
                </span>
              </label>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Confirm password</span>
                <input
                  required
                  type="password"
                  autoComplete="new-password"
                  minLength={8}
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className={inputClass}
                />
              </label>

              <label className="block">
                <span className="text-xs font-medium text-[#3D3833]">Timezone</span>
                <select
                  value={timezone}
                  onChange={(e) => setTimezone(e.target.value)}
                  className={inputClass}
                >
                  <option value="Asia/Kolkata">Asia/Kolkata (IST)</option>
                  <option value="Asia/Dubai">Asia/Dubai (GST)</option>
                  <option value="Asia/Singapore">Asia/Singapore (SGT)</option>
                  <option value="Europe/London">Europe/London (GMT/BST)</option>
                  <option value="Europe/Berlin">Europe/Berlin (CET/CEST)</option>
                  <option value="America/New_York">America/New_York (EST/EDT)</option>
                  <option value="America/Chicago">America/Chicago (CST/CDT)</option>
                  <option value="America/Los_Angeles">America/Los_Angeles (PST/PDT)</option>
                  <option value="Australia/Sydney">Australia/Sydney (AEST/AEDT)</option>
                  <option value="UTC">UTC</option>
                </select>
              </label>
            </div>

            <div className="border-t border-[#EFEAE2] pt-4">
              <p className="text-xs font-medium text-[#3D3832]">Working hours (Mon – Sat)</p>
              <div className="mt-2 flex items-center gap-3">
                <input
                  type="time"
                  aria-label="Opening time"
                  value={openTime}
                  onChange={(e) => setOpenTime(e.target.value)}
                  className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2 font-mono text-sm text-[#1F1C18] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
                />
                <span className="text-xs text-[#6B645C]">to</span>
                <input
                  type="time"
                  aria-label="Closing time"
                  value={closeTime}
                  onChange={(e) => setCloseTime(e.target.value)}
                  className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2 font-mono text-sm text-[#1F1C18] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
                />
              </div>
            </div>

            <div className="border-t border-[#EFEAE2] pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-medium text-[#3D3832]">
                    Team accounts (optional)
                  </p>
                  <p className="mt-0.5 text-[11px] text-[#6B645C]">
                    Invite a receptionist for ZeroLeak Desk or an admin for the Dashboard. We&apos;ll send each person an email invite link to set their own password.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    setInitialStaff((prev) =>
                      prev.length >= 10 ? prev : [...prev, { name: "", email: "", role: "receptionist" }],
                    )
                  }
                  className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1 text-xs font-semibold text-[#1B4332] hover:bg-[#FAF8F5]"
                >
                  + Add team member
                </button>
              </div>
              {initialStaff.length > 0 && (
                <div className="mt-3 space-y-2.5">
                  {initialStaff.map((member, idx) => (
                    <div
                      key={idx}
                      className="grid gap-2 rounded-2xl border border-[#EFEAE2] bg-[#FAF8F5] p-3 sm:grid-cols-[1fr_1.2fr_140px_auto]"
                    >
                      <input
                        type="text"
                        placeholder="Staff name"
                        value={member.name}
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, name: e.target.value } : row)),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      />
                      <input
                        type="email"
                        placeholder="staff@business.in"
                        value={member.email}
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, email: e.target.value } : row)),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      />
                      <select
                        value={member.role}
                        aria-label="Staff role"
                        onChange={(e) =>
                          setInitialStaff((prev) =>
                            prev.map((row, i) =>
                              i === idx ? { ...row, role: e.target.value as StaffRole } : row,
                            ),
                          )
                        }
                        className="rounded-xl border border-[#E2D9CE] bg-white px-2.5 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                      >
                        <option value="receptionist">Receptionist</option>
                        <option value="admin">Admin</option>
                      </select>
                      <button
                        type="button"
                        onClick={() =>
                          setInitialStaff((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="rounded-xl px-2.5 py-2 text-xs font-medium text-[#9A3412] hover:bg-[#FDF2EE]"
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="submit"
                disabled={busy}
                className="rounded-full bg-[#1B4332] px-6 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#143326] disabled:opacity-50"
              >
                {busy ? "Creating..." : "Save & Continue to Knowledge →"}
              </button>
            </div>
          </form>
        )}

        {/* STEP 2 */}
        {step === 2 && activeTenant && (
          <div className="space-y-6">
            {invitedStaffResults.length > 0 && (
              <div className="rounded-2xl border border-[#BFD8C8] bg-[#F0F7F3] p-4 text-xs text-[#1B4332]">
                <div className="flex items-center justify-between gap-2">
                  <p className="font-semibold">Team invite links created</p>
                  <button
                    type="button"
                    onClick={() => setInvitedStaffResults([])}
                    className="text-[11px] font-medium underline"
                  >
                    Dismiss
                  </button>
                </div>
                <p className="mt-1 text-[#2D6A4F]">
                  Share these single-use links with your team if they don&apos;t see the invite email yet:
                </p>
                <div className="mt-2.5 space-y-2">
                  {invitedStaffResults.map((item, idx) => (
                    <div
                      key={item.email}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 text-[#1F1C18]"
                    >
                      <div className="min-w-0">
                        <span className="font-semibold">{item.name}</span>{" "}
                        <span className="text-[#6B645C]">({item.email} · {item.role})</span>
                        <span className="ml-2 text-[11px] text-[#2D6A4F]">
                          {item.email_sent ? "Email sent" : "Copy link"}
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => {
                          void navigator.clipboard?.writeText(item.invite_url);
                          setCopiedInviteIdx(idx);
                          setTimeout(() => setCopiedInviteIdx(null), 2000);
                        }}
                        className="rounded-lg border border-[#E2D9CE] px-2.5 py-1 text-[11px] font-semibold text-[#1B4332] hover:bg-[#FAF8F5]"
                      >
                        {copiedInviteIdx === idx ? "Copied!" : "Copy invite link"}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}
            <div>
              <h2 className="text-base font-semibold text-[#1F1C18]">
                Teach your AI about your business
              </h2>
              <p className="mt-1 text-sm text-[#6B645C]">
                Add your website, business info, FAQs, services, or catalog. Your AI only shares
                facts you add here — it never guesses.
              </p>
            </div>

            <BusinessProfileCard key={`profile-${activeTenant.id}`} tenant={activeTenant} onSaved={setActiveTenant} />

            <div className="inline-flex rounded-full border border-[#E6DFD5] bg-[#EFEAE2] p-1">
              {(
                [
                  ["url", "Website Scan"],
                  ["text", "Business Info & FAQs"],
                  ["file", "Upload Docs / PDF"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setIngestTab(key)}
                  className={`relative rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors ${
                    ingestTab === key
                      ? "font-semibold text-[#1B4332]"
                      : "text-[#6B645C] hover:text-[#1F1C18]"
                  }`}
                >
                  {ingestTab === key && (
                    <motion.span
                      layoutId={reduce ? undefined : "ingest-tab-pill"}
                      transition={{ type: "spring", stiffness: 420, damping: 32 }}
                      className="absolute inset-0 rounded-full bg-white shadow-2xs"
                    />
                  )}
                  <span className="relative z-10">{label}</span>
                </button>
              ))}
            </div>

            {ingestTab === "url" && (
              <WebsiteCrawlPanel
                key={`crawl-${activeTenant.id}`}
                tenantId={activeTenant.id}
                websiteUrl={activeTenant.website_url}
                pageLimit={activeTenant.crawl_page_limit}
                onEditWebsite={() => {
                  const el = document.getElementById("business-website-input");
                  el?.scrollIntoView({ behavior: "smooth", block: "center" });
                  el?.focus();
                }}
                onUpgrade={() => goToStep(3)}
                onChanged={() => {
                  setProductsRefresh((n) => n + 1);
                  void refreshChunks(activeTenant.id).catch(() => undefined);
                }}
              />
            )}

            <form onSubmit={handleIngest} className="space-y-4">
              {ingestTab === "text" && (
                <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] font-medium text-[#6B645C]">Quick templates:</span>
                    {KNOWLEDGE_TEMPLATES.map((tpl) => (
                      <button
                        key={tpl.label}
                        type="button"
                        onClick={() => {
                          setRateCardLabel(tpl.title);
                          setRateCardText((prev) =>
                            prev.trim() ? `${prev.trim()}\n\n${tpl.text}` : tpl.text
                          );
                        }}
                        className="rounded-full border border-[#E2D9CE] bg-[#FBF9F6] px-2.5 py-1 text-[11px] font-medium text-[#1B4332] transition-colors hover:border-[#1B4332] hover:bg-[#E8F3EC]"
                      >
                        {tpl.label}
                      </button>
                    ))}
                  </div>
                  <label className="block">
                    <span className="text-xs font-medium text-[#3D3833]">Section title</span>
                    <input
                      value={rateCardLabel}
                      onChange={(e) => setRateCardLabel(e.target.value)}
                      placeholder="e.g. Services & Pricing, Store FAQs, or Policies"
                      className={inputClass}
                    />
                  </label>
                </div>
              )}

              {ingestTab === "text" && (
                <label className="block">
                  <span className="text-xs font-medium text-[#3D3833]">
                    Information your AI should know
                  </span>
                  <textarea
                    required
                    rows={5}
                    value={rateCardText}
                    onChange={(e) => setRateCardText(e.target.value)}
                    placeholder={
                      activeTenant.booking_enabled === false
                        ? "Cotton Kurta: Rs. 1,299 (Sizes S-XL)\nDelivery: 2-4 business days across India\nTimings: Mon-Sat 10 AM to 8 PM"
                        : "Teeth Scaling & Polishing: Rs. 1500 (30 mins)\nRoot Canal Consultation: Rs. 500\nTimings: Mon-Sat 10 AM to 7 PM (Sunday closed)"
                    }
                    className={inputClass}
                  />
                </label>
              )}

              {ingestTab === "file" && (
                <label className="block">
                  <span className="text-xs font-medium text-[#3D3833]">
                    Brochure, menu, catalog, or FAQ (PDF / Image)
                  </span>
                  <div className="mt-1.5 flex flex-col items-center justify-center gap-1.5 rounded-2xl border border-dashed border-[#C9BFB1] bg-[#FBF8F3] px-4 py-6 text-center transition-colors hover:border-[#1B4332]">
                    <input
                      type="file"
                      accept="application/pdf,image/png,image/jpeg,image/webp"
                      onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
                      className="block w-full max-w-xs text-xs text-[#6B645C] file:mr-3 file:rounded-full file:border-0 file:bg-[#E8F3EC] file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-[#1B4332] hover:file:bg-[#D8ECDF]"
                    />
                    {selectedFile && (
                      <span className="mt-1 rounded-full bg-white px-3 py-0.5 text-xs font-medium text-[#1B4332] ring-1 ring-[#CBE4D3]">
                        Selected: {selectedFile.name}
                      </span>
                    )}
                  </div>
                </label>
              )}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                {ingestTab !== "url" && (
                <button
                  type="submit"
                  disabled={busy}
                  className="rounded-full bg-[#1B4332] px-5 py-2 text-sm font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
                >
                  {busy ? "Saving..." : "Save to Knowledge Base"}
                </button>
                )}
                {ingestTab === "text" && chunks.length > 0 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleReplaceRateCard}
                    className="rounded-full border border-[#C25934] bg-white px-4 py-2 text-sm font-semibold text-[#C25934] hover:bg-[#FDF2EE] disabled:opacity-50"
                  >
                    Replace manual notes (website pages kept)
                  </button>
                )}

                <div className="flex items-center gap-3">
                  <Link
                    href={`/chat?tenant=${activeTenant.id}`}
                    className="inline-flex min-h-11 items-center rounded-full bg-[#E8F3EC] px-4 py-2 text-sm font-semibold text-[#1B4332] hover:bg-[#D8ECDF]"
                  >
                    Try Test Chat &rarr;
                  </Link>
                </div>
              </div>
            </form>

            {/* Service durations & parallel capacity (Task 7.5) */}
            {activeTenant.booking_enabled !== false && (
            <Collapsible
              title="How long each service takes"
              hint="The AI offers slots that fit the service. Anything not listed is booked for 30 minutes."
              badge={`${services.length} service${services.length === 1 ? "" : "s"}`}
            >

              <div className="grid gap-3 sm:grid-cols-12">
                <label className="block sm:col-span-6">
                  <span className="text-[11px] font-medium text-[#575049]">Service</span>
                  <input
                    value={newServiceName}
                    onChange={(e) => setNewServiceName(e.target.value)}
                    placeholder="e.g. Keratin, Haircut, Root Canal"
                    className={inputClass}
                  />
                </label>
                <label className="block sm:col-span-3">
                  <span className="text-[11px] font-medium text-[#575049]">Minutes</span>
                  <input
                    type="number"
                    min={5}
                    max={720}
                    step={5}
                    value={newServiceMinutes}
                    onChange={(e) => setNewServiceMinutes(e.target.value)}
                    className={inputClass}
                  />
                </label>
                <div className="flex items-end sm:col-span-3">
                  <button
                    type="button"
                    onClick={handleAddService}
                    className="w-full rounded-full border border-[#1B4332] bg-white px-3 py-2.5 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#1B4332] hover:text-white"
                  >
                    Add Service
                  </button>
                </div>
              </div>

              {services.length > 0 && (
                <ul className="divide-y divide-[#EFEAE2] rounded-2xl border border-[#E6DFD5] bg-white">
                  {services.map((svc, idx) => (
                    <li
                      key={`${svc.service_keyword}-${idx}`}
                      className="flex items-center justify-between gap-3 px-4 py-3 text-xs"
                    >
                      <span className="font-semibold text-[#1F1C18]">{svc.service_keyword}</span>
                      <div className="flex items-center gap-4">
                        <span className="text-[#575049]">{svc.duration_minutes} min</span>
                        <button
                          type="button"
                          aria-label={`Remove ${svc.service_keyword}`}
                          onClick={() => {
                            setServices((prev) => prev.filter((_, i) => i !== idx));
                            setServicesDirty(true);
                          }}
                          className="text-xs font-medium text-[#C25934] hover:underline"
                        >
                          Remove
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}

              <label className="block max-w-xs">
                <span className="text-[11px] font-medium text-[#575049]">
                  Chairs / practitioners (customers you can serve at the same time)
                </span>
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={capacityText}
                  onChange={(e) => {
                    const val = e.target.value;
                    setCapacityText(val);
                    const parsed = Number.parseInt(val, 10);
                    if (!Number.isNaN(parsed) && parsed >= 1 && parsed <= 50) {
                      setCapacity(parsed);
                    }
                    setServicesDirty(true);
                  }}
                  onBlur={() => {
                    const parsed = Number.parseInt(capacityText, 10);
                    const clamped = Number.isNaN(parsed) ? 1 : Math.min(50, Math.max(1, parsed));
                    setCapacity(clamped);
                    setCapacityText(String(clamped));
                  }}
                  className={inputClass}
                />
              </label>

              <div className="flex flex-wrap items-center justify-end gap-3">
                {servicesDirty && (
                  <span className="rounded-full bg-[#FDF2EE] px-2.5 py-0.5 text-[11px] font-medium text-[#C25934]">
                    Unsaved changes
                  </span>
                )}
                <button
                  type="button"
                  disabled={savingServices}
                  onClick={handleSaveServices}
                  className="rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
                >
                  {savingServices ? "Saving..." : "Save Service Times"}
                </button>
              </div>
            </Collapsible>
            )}

            {activeTenant.products_enabled === true && (
              <Collapsible
                title="Products"
                hint="Imported from your website scan or a CSV upload."
              >
                <ProductsPanel key={`products-${activeTenant.id}`} tenantId={activeTenant.id} refreshKey={productsRefresh} />
              </Collapsible>
            )}

            {/* Pre-Visit Safety & Intake Rules (Task 6.2) */}
            {activeTenant.booking_enabled !== false && (
            <Collapsible
              title="Pre-visit safety & intake questions (optional)"
              hint="One quick question per service, asked before the AI confirms a slot."
              badge={`${intakeRules.length} rule${intakeRules.length === 1 ? "" : "s"}`}
            >

              <div className="flex flex-wrap gap-2">
                {INTAKE_RULE_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => handleApplyIntakePreset(preset.rule)}
                    className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1 text-xs font-medium text-[#3D3832] transition-colors hover:border-[#1B4332] hover:bg-[#E8F3EC] hover:text-[#1B4332]"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>

              <div className="grid gap-3 sm:grid-cols-12">
                <label className="block sm:col-span-4">
                  <span className="text-[11px] font-medium text-[#575049]">Service keyword</span>
                  <input
                    value={newRuleService}
                    onChange={(e) => setNewRuleService(e.target.value)}
                    placeholder="e.g. Keratin, Root Canal, All Services"
                    className={inputClass}
                  />
                </label>
                <label className="block sm:col-span-6">
                  <span className="text-[11px] font-medium text-[#575049]">
                    Pre-visit question
                  </span>
                  <input
                    value={newRuleQuestion}
                    onChange={(e) => setNewRuleQuestion(e.target.value)}
                    placeholder="e.g. Any scalp allergies or recent treatments?"
                    className={inputClass}
                  />
                </label>
                <div className="flex items-end sm:col-span-2">
                  <button
                    type="button"
                    onClick={handleAddIntakeRule}
                    className="w-full rounded-full border border-[#1B4332] bg-white px-3 py-2.5 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#1B4332] hover:text-white"
                  >
                    Add Rule
                  </button>
                </div>
              </div>

              <label className="inline-flex items-center gap-2 text-xs text-[#575049]">
                <input
                  type="checkbox"
                  checked={newRuleRequired}
                  onChange={(e) => setNewRuleRequired(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-[#D4C9BA] accent-[#1B4332]"
                />
                Require answer before confirming slot
              </label>

              {intakeRules.length > 0 && (
                <ul className="divide-y divide-[#EFEAE2] rounded-2xl border border-[#E6DFD5] bg-white">
                  {intakeRules.map((rule, idx) => (
                    <li
                      key={`${rule.service_keyword}-${idx}`}
                      className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-[#1F1C18]">
                            {rule.service_keyword}
                          </span>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${
                              rule.required
                                ? "bg-[#FDF2EE] text-[#C25934]"
                                : "bg-[#EFEAE2] text-[#6B645C]"
                            }`}
                          >
                            {rule.required ? "Required" : "Optional"}
                          </span>
                        </div>
                        <p className="mt-0.5 text-[#575049]">{rule.question}</p>
                      </div>
                      <button
                        type="button"
                        aria-label={`Remove rule for ${rule.service_keyword}`}
                        onClick={() => handleRemoveIntakeRule(idx)}
                        className="text-xs font-medium text-[#C25934] hover:underline"
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}

              <div className="flex flex-wrap items-center justify-end gap-3">
                {intakeDirty && (
                  <span className="rounded-full bg-[#FDF2EE] px-2.5 py-0.5 text-[11px] font-medium text-[#C25934]">
                    Unsaved changes
                  </span>
                )}
                <button
                  type="button"
                  disabled={savingIntake}
                  onClick={handleSaveIntakeRules}
                  className="rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#143326] disabled:opacity-50"
                >
                  {savingIntake ? "Saving..." : "Save Intake Rules"}
                </button>
              </div>
            </Collapsible>
            )}

            <Collapsible
              title="Saved business knowledge & FAQs"
              hint="Everything the AI can answer from. Edit or delete entries here."
              badge={String(chunks.length)}
            >
              {chunksError ? (
                <div
                  role="alert"
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-3 py-2 text-xs text-[#9A3412]"
                >
                  <span>{chunksError}</span>
                  <button
                    type="button"
                    onClick={() => void refreshChunks(activeTenant.id)}
                    className="rounded-full bg-white px-3 py-1 font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
                  >
                    Retry
                  </button>
                </div>
              ) : chunks.length === 0 ? (
                <p className="text-sm text-[#6B645C]">No prices or FAQs added yet.</p>
              ) : (
                <>
                <input
                  type="search"
                  value={chunkFilter}
                  onChange={(e) => setChunkFilter(e.target.value)}
                  placeholder="Search saved entries…"
                  aria-label="Search saved entries"
                  className={inputClass}
                />
                <ul className="max-h-[28rem] divide-y divide-[#EFEAE2] overflow-y-auto rounded-2xl border border-[#E6DFD5] bg-white px-4">
                  {chunks
                    .filter((c) => {
                      const q = chunkFilter.trim().toLowerCase();
                      return !q || `${c.source_label} ${c.content}`.toLowerCase().includes(q);
                    })
                    .map((chunk) => (
                    <li key={chunk.id} className="py-3">
                      <div className="flex items-center justify-between gap-3 text-xs text-[#6B645C]">
                        <div className="flex min-w-0 items-center gap-2">
                          <span className="shrink-0 rounded-full bg-[#EFEAE2] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#575049]">
                            {formatChunkSourceType(chunk.source_type)}
                          </span>
                          <span
                            title={chunk.source_label}
                            className="truncate text-sm font-semibold text-[#1F1C18]"
                          >
                            {chunk.source_label}
                          </span>
                        </div>
                        <div className="flex shrink-0 items-center gap-3">
                          {editingChunkId !== chunk.id && (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                aria-label={`Edit ${chunk.source_label}`}
                                onClick={() => {
                                  setEditingChunkId(chunk.id);
                                  setEditingChunkText(chunk.content);
                                }}
                                className="font-medium text-[#1B4332] hover:underline disabled:opacity-50"
                              >
                                Edit
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                aria-label={`Delete ${chunk.source_label}`}
                                onClick={() => handleDeleteChunk(chunk.id)}
                                className="font-medium text-[#C25934] hover:underline disabled:opacity-50"
                              >
                                Delete
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                      {editingChunkId === chunk.id ? (
                        <div className="mt-2 space-y-2">
                          <textarea
                            value={editingChunkText}
                            onChange={(e) => setEditingChunkText(e.target.value)}
                            rows={5}
                            aria-label={`Edit ${chunk.source_label}`}
                            className={inputClass}
                          />
                          <div className="flex justify-end gap-2">
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => {
                                setEditingChunkId(null);
                                setEditingChunkText("");
                              }}
                              className="rounded-full px-3 py-1.5 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => handleSaveChunkEdit(chunk.id)}
                              className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
                            >
                              {busy ? "Saving..." : "Save"}
                            </button>
                          </div>
                        </div>
                      ) : (
                        <div className="mt-1.5">
                          <p
                            className={`whitespace-pre-line break-words text-[13px] leading-relaxed text-[#3D3833] ${
                              expandedChunks.has(chunk.id) ? "" : "line-clamp-2"
                            }`}
                          >
                            {chunk.content}
                          </p>
                          {chunk.content.length > 140 && (
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedChunks((prev) => {
                                  const next = new Set(prev);
                                  if (next.has(chunk.id)) next.delete(chunk.id);
                                  else next.add(chunk.id);
                                  return next;
                                })
                              }
                              className="mt-1 text-xs font-medium text-[#1B4332] hover:underline"
                            >
                              {expandedChunks.has(chunk.id) ? "Show less" : "Show more"}
                            </button>
                          )}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
                </>
              )}
            </Collapsible>

            {activeTenant.public_slug && (
              <Collapsible
                title={
                  activeTenant.booking_enabled === false
                    ? "Your QR code & chat link"
                    : "Your QR code & booking link"
                }
                hint={
                  activeTenant.booking_enabled === false
                    ? "Print it or share it so customers can chat with your AI assistant."
                    : "Print it or share it so customers can reach your AI receptionist."
                }
                forceOpen={qrExpanded}
              >
                <QrReceptionKit
                  businessName={activeTenant.business_name}
                  businessCategory={activeTenant.business_category}
                  publicSlug={activeTenant.public_slug}
                  bookingEnabled={activeTenant.booking_enabled !== false}
                  compact
                  embedded
                />
              </Collapsible>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#EFEAE2] pt-5">
              {(servicesDirty || intakeDirty) ? (
                <p className="text-xs font-medium text-[#C25934]">
                  You have unsaved service times or intake rules above.
                </p>
              ) : (
                <span className="text-xs text-[#6B645C]">
                  Next: pick a monthly plan or test your AI receptionist.
                </span>
              )}
              <div className="flex flex-wrap items-center gap-3">
                <Link
                  href={`/chat?tenant=${activeTenant.id}`}
                  className="inline-flex min-h-11 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-2 text-xs font-semibold text-[#1B4332] hover:bg-[#FBF9F6]"
                >
                  Try Test Chat →
                </Link>
                <button
                  type="button"
                  onClick={() => goToStep(3)}
                  className="min-h-11 rounded-full bg-[#1B4332] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#143326]"
                >
                  Continue to Choose Plan →
                </button>
              </div>
            </div>
          </div>
        )}

        {/* STEP 3: CHOOSE PLAN */}
        {step === 3 && activeTenant && (
          <div className="space-y-6" data-testid="plan-step">
            <div>
              <span className="inline-block rounded-full bg-[#E8F1EC] px-2.5 py-0.5 text-[11px] font-medium text-[#1B4332] ring-1 ring-inset ring-[#BBD3C6]">
                {BILLING_LIVE
                  ? "Booking link active · 7-day trial"
                  : "Founder Pilot · Free trial (No card required)"}
              </span>
              <h2 className="font-display mt-2 text-xl font-semibold text-[#1F1C18]">Choose your plan</h2>
              <p className="mt-1 text-sm text-[#6B645C]">
                {BILLING_LIVE
                  ? "Plans differ by how many AI replies you get each month. Need more? Add 1,000 extra replies any time. You can change plans whenever you like."
                  : "Online checkout is not active during the Founder Pilot — no card or UPI mandate is charged right now. Pick the tier you plan to use after your free trial."}
              </p>
            </div>

            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold text-[#6B645C]">Billing</p>
              <div className="inline-flex rounded-lg border border-[#E6DFD5] bg-[#EFEAE2] p-0.5 text-xs">
                {(["razorpay", "dodo"] as const).map((r) => (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setBillingRegion(r)}
                    className={`rounded-md px-2.5 py-1 font-medium ${
                      billingRegion === r ? "bg-white text-[#1F1C18] shadow-2xs" : "text-[#6B645C]"
                    }`}
                  >
                    {r === "razorpay" ? "India (INR)" : "Global (USD)"}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              {PLANS.map((p) => {
                const selected = planTier === p.tier;
                return (
                  <button
                    key={p.tier}
                    type="button"
                    data-testid={`plan-card-${p.tier}`}
                    aria-pressed={selected}
                    onClick={() => setPlanTier(p.tier)}
                    className={`rounded-2xl border p-5 text-left transition-colors ${
                      selected
                        ? "border-[#1B4332] bg-[#F3F8F5] ring-2 ring-[#1B4332]"
                        : "border-[#E6DFD5] bg-white hover:border-[#C9BFB1]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-semibold uppercase tracking-wide text-[#6B645C]">
                        {p.name}
                        {selected && <span className="ml-2 normal-case text-[#1B4332]">✓ Selected</span>}
                      </p>
                      {p.popular && (
                        <span className="rounded-full bg-[#1B4332] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                          Most popular
                        </span>
                      )}
                    </div>
                    <p className="font-display mt-2 text-3xl font-semibold text-[#1F1C18]">
                      {billingRegion === "razorpay" ? p.inr : p.usd}
                      <span className="text-sm font-normal text-[#6B645C]">/month</span>
                    </p>
                    <ul className="mt-4 space-y-2 text-sm text-[#3D3833]">
                      {p.points.map((pt) => (
                        <li key={pt} className="flex gap-2">
                          <span aria-hidden className="mt-0.5 text-[#1B4332]">✓</span>
                          <span>{pt}</span>
                        </li>
                      ))}
                    </ul>
                  </button>
                );
              })}
            </div>

            {planMessage && (
              <p className="rounded-xl bg-[#E8F1EC] px-3 py-2 text-xs text-[#1B4332]">{planMessage}</p>
            )}

            <div className="flex items-center justify-between border-t border-[#EFEAE2] pt-4">
              <button
                type="button"
                onClick={() => goToStep(2)}
                className="min-h-11 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
              >
                &larr; Back to Prices &amp; FAQs
              </button>
              <button
                type="button"
                data-testid="save-plan-continue"
                disabled={busy}
                onClick={async () => {
                  if (await handleSelectPlan()) goToStep(4, { keepNotice: true });
                }}
                className="min-h-11 rounded-full bg-[#1B4332] px-5 py-2 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
              >
                {busy ? "Saving..." : "Save plan & continue →"}
              </button>
            </div>
          </div>
        )}

        {/* STEP 4: CONNECT */}
        {step === 4 && activeTenant && (
          <div className="space-y-6">
            <div>
              <h2 className="font-display text-xl font-semibold text-[#1F1C18]">Connect your apps</h2>
              <p className="mt-1 text-sm text-[#6B645C]">
                Both are optional. Your booking link and QR code already work without them, or{" "}
                <Link href={`/chat?tenant=${activeTenant.id}`} className="font-medium text-[#1B4332] underline">
                  try Test Chat
                </Link>{" "}
                first.
              </p>
            </div>

            {WHATSAPP_COMING_SOON && GCAL_COMING_SOON ? (
              <div className="grid gap-4 sm:grid-cols-2" data-testid="connect-coming-soon">
                {[
                  ["WhatsApp", "Connect your business number so the AI answers customers on WhatsApp."],
                  ["Google Calendar", "Sync bookings and block busy times automatically."],
                ].map(([name, desc]) => (
                  <div key={name} className="card-elevated rounded-2xl border border-[#E6DFD5] bg-white p-4">
                    <div className="flex items-center justify-between gap-3">
                      <p className="text-sm font-semibold text-[#1F1C18]">{name}</p>
                      <span className="rounded-full bg-[#EFEAE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#6B645C]">
                        Coming soon
                      </span>
                    </div>
                    <p className="mt-2 text-xs text-[#6B645C]">{desc}</p>
                  </div>
                ))}
              </div>
            ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {WHATSAPP_COMING_SOON ? (
                <div className="card-elevated rounded-2xl border border-[#E6DFD5] bg-white p-4">
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm font-semibold text-[#1F1C18]">WhatsApp</p>
                    <span className="rounded-full bg-[#EFEAE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#6B645C]">
                      Coming soon
                    </span>
                  </div>
                  <p className="mt-2 text-xs text-[#6B645C]">
                    Connect your business number so the AI answers customers on WhatsApp.
                  </p>
                </div>
              ) : (
              <div
                data-testid="connect-whatsapp-card"
                className="card-elevated overflow-hidden rounded-2xl border border-[#E6DFD5] bg-white"
              >
                <div className="flex items-center justify-between gap-3 bg-[#1B4332] px-4 py-3 text-white">
                  <p className="text-sm font-semibold">WhatsApp</p>
                  <span className="rounded-full bg-white/15 px-2.5 py-0.5 text-[11px] font-medium">
                    {activeTenant.whatsapp_connected ? "Connected" : "Not connected"}
                  </span>
                </div>
                <div className="p-4">
                  <p className="text-xs text-[#6B645C]">
                    {activeTenant.whatsapp_connected
                      ? "Your WhatsApp number is connected. Customers who message it get instant replies and can book."
                      : "Let customers message your WhatsApp number and get instant replies and bookings."}
                  </p>

                  {!activeTenant.whatsapp_connected && (
                    <div className="mt-3 space-y-3">
                      <p className="text-xs font-semibold text-[#1F1C18]">What you need</p>
                      <ol className="space-y-2 text-xs text-[#3D3833]">
                        {[
                          "A Facebook login that is admin of your Meta Business account (you can create one in the pop-up).",
                          "A phone number that can get an SMS or call and is not active on the WhatsApp app.",
                          "Your business name, website and country for the WhatsApp business profile.",
                        ].map((t, i) => (
                          <li key={t} className="flex gap-2.5">
                            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#E8F1EC] text-[11px] font-semibold text-[#1B4332]">
                              {i + 1}
                            </span>
                            <span>{t}</span>
                          </li>
                        ))}
                      </ol>
                      <p className="rounded-xl border border-[#E6DFD5] bg-[#FBF8F3] px-3 py-2 text-[11px] text-[#6B645C]">
                        Meta bills you directly for template messages (such as reminders). Replies within 24
                        hours are free. For higher limits later, Meta asks for business verification.
                      </p>
                      <button
                        type="button"
                        data-testid="whatsapp-embedded-signup"
                        onClick={handleEmbeddedSignup}
                        disabled={!WA_SIGNUP_CONFIGURED || waSignupBusy || busy}
                        className="rounded-xl bg-[#1B4332] px-4 py-2 text-sm font-medium text-white hover:bg-[#143326] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {waSignupBusy ? "Waiting for Meta…" : "Connect WhatsApp with Meta"}
                      </button>
                      {!WA_SIGNUP_CONFIGURED && (
                        <p className="text-xs text-[#9A6700]">
                          One-click connect isn&apos;t enabled on this site yet. Use the advanced option below if you already have your Meta credentials.
                        </p>
                      )}
                    </div>
                  )}

              <details className="mt-3 rounded-md border border-[#E6DFD5] bg-[#FBF8F3] p-3">
                <summary className="cursor-pointer text-xs font-medium text-[#6B645C]">
                  Advanced: enter WhatsApp Cloud API details yourself
                </summary>
                <form onSubmit={handleConnectWhatsApp} className="mt-3 space-y-3">
                  <p className="text-xs text-[#6B645C]">
                    Only if you already have a Meta app. Find these in Meta for Developers → your app → WhatsApp → API Setup. Fields marked * are required.
                  </p>
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="block text-xs font-medium text-[#3D3833]">
                      WhatsApp Business Account ID
                      <input
                        value={waWabaId}
                        onChange={(e) => setWaWabaId(e.target.value)}
                        placeholder="e.g. 1037652672077291"
                        className={`${inputClass} font-mono`}
                      />
                      <span className="mt-1 block font-normal text-[#6B645C]">Used to subscribe to message events.</span>
                    </label>
                    <label className="block text-xs font-medium text-[#3D3833]">
                      Phone Number ID *
                      <input
                        required
                        value={waPhoneId}
                        onChange={(e) => setWaPhoneId(e.target.value)}
                        placeholder="e.g. 1534782526375675"
                        className={`${inputClass} font-mono`}
                      />
                      <span className="mt-1 block font-normal text-[#6B645C]">The ID of the number, not the phone number itself.</span>
                    </label>
                    <label className="block text-xs font-medium text-[#3D3833]">
                      Display phone number
                      <input
                        value={waDisplayPhone}
                        onChange={(e) => setWaDisplayPhone(e.target.value)}
                        placeholder="+91 98765 43210"
                        className={`${inputClass} font-mono`}
                      />
                      <span className="mt-1 block font-normal text-[#6B645C]">Shown to you in the dashboard.</span>
                    </label>
                    <label className="block text-xs font-medium text-[#3D3833]">
                      Permanent Access Token *
                      <input
                        required
                        type="password"
                        value={waToken}
                        onChange={(e) => setWaToken(e.target.value)}
                        placeholder="Paste your system-user token"
                        className={`${inputClass} font-mono`}
                      />
                      <span className="mt-1 block font-normal text-[#6B645C]">Stored encrypted. Never shown again.</span>
                    </label>
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="rounded-md border border-[#E6DFD5] bg-white px-3.5 py-1.5 text-xs font-medium text-[#3D3833] hover:bg-[#FBF8F3]"
                  >
                    Save WhatsApp Credentials
                  </button>
                </form>
              </details>
                </div>
              </div>
              )}

              {GCAL_COMING_SOON ? (
                <div className="card-elevated rounded-2xl border border-[#E6DFD5] bg-white p-4">
                  <div className="flex items-center justify-between gap-3">
                    <p className="text-sm font-semibold text-[#1F1C18]">Google Calendar</p>
                    <span className="rounded-full bg-[#EFEAE2] px-2.5 py-0.5 text-[11px] font-semibold text-[#6B645C]">
                      Coming soon
                    </span>
                  </div>
                  <p className="mt-2 text-xs text-[#6B645C]">
                    Sync bookings and block busy times automatically.
                  </p>
                </div>
              ) : (
              <div
                data-testid="connect-calendar-card"
                className="card-elevated overflow-hidden rounded-2xl border border-[#E6DFD5] bg-white"
              >
                <div className="flex items-center justify-between gap-3 bg-[#EFEAE2] px-4 py-3 text-[#1F1C18]">
                  <p className="text-sm font-semibold">Google Calendar</p>
                  <span className="rounded-full bg-[#1B4332] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                    Growth+
                  </span>
                </div>
                <div className="space-y-3 p-4">
                  <p className="text-xs text-[#6B645C]">
                    Optional. Slots are already created from your open hours; Calendar sync also blocks
                    times you are busy elsewhere and adds each booking to your calendar.
                  </p>
                  {normalizeTier(activeTenant.plan_tier) !== "starter" ? (
                    <>
                      <p className="text-sm font-medium text-[#1F1C18]">
                        Status:{" "}
                        <span className={activeTenant.gcal_connected ? "text-[#1B4332]" : "text-[#6B645C]"}>
                          {activeTenant.gcal_connected ? "Connected" : "Not connected (using business hours)"}
                        </span>
                      </p>
                      <button
                        type="button"
                        data-testid="connect-gcal"
                        disabled={busy}
                        onClick={handleStartGcal}
                        className="rounded-xl border border-[#E6DFD5] bg-white px-3.5 py-1.5 text-xs font-medium text-[#3D3833] hover:bg-[#FBF8F3] disabled:opacity-50"
                      >
                        {busy ? "Preparing..." : "Connect Google Calendar"}
                      </button>
                      {gcalAuthUrl && !gcalConfigured && (
                        <p className="rounded-xl border border-[#E6DFD5] bg-[#FBF8F3] p-3 text-xs text-[#6B645C]">
                          Google Calendar sync is not enabled on this server yet. You can safely skip it.
                        </p>
                      )}
                    </>
                  ) : (
                    <div
                      data-testid="gcal-locked"
                      className="space-y-2 rounded-xl border border-dashed border-[#C9BFB1] bg-[#FBF8F3] p-3"
                    >
                      <p className="text-xs text-[#3D3833]">
                        🔒 Calendar sync is included in Growth and above.
                      </p>
                      <button
                        type="button"
                        data-testid="upgrade-to-pro"
                        onClick={() => {
                          setPlanTier("growth");
                          goToStep(3);
                        }}
                        className="rounded-xl bg-[#1B4332] px-3.5 py-1.5 text-xs font-medium text-white hover:bg-[#143326]"
                      >
                        Upgrade to Growth
                      </button>
                    </div>
                  )}
                </div>
              </div>
              )}
            </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#EFEAE2] pt-4">
              <button
                type="button"
                onClick={() => goToStep(3)}
                className="min-h-11 text-xs font-medium text-[#6B645C] hover:text-[#1F1C18]"
              >
                &larr; Back to plan
              </button>
              <div className="flex flex-wrap items-center gap-2.5">
                <Link
                  href={`/chat?tenant=${activeTenant.id}`}
                  className="inline-flex min-h-11 items-center rounded-full border border-[#E2D9CE] bg-white px-4 py-2 text-xs font-semibold text-[#1B4332] hover:bg-[#FBF9F6]"
                >
                  Open Test Chat
                </Link>
                <Link
                  href={`/dashboard?tenant=${activeTenant.id}`}
                  className="inline-flex min-h-11 items-center rounded-full bg-[#1B4332] px-5 py-2 text-xs font-semibold text-white hover:bg-[#143326]"
                >
                  Go to Customer Inbox &rarr;
                </Link>
              </div>
            </div>
          </div>
        )}
        </motion.div>
        </AnimatePresence>
      </section>
        </>
      )}
      </PageFadeIn>
    </main>
  );
}
