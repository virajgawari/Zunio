"use client";

import { Linkify } from "@/components/chat/Linkify";
import { FormattedChatText } from "@/components/chat/FormattedChatText";
import { AttachmentCards } from "@/components/chat/AttachmentCards";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { loginHref } from "@/lib/useSession";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { UpgradeBanner } from "@/components/UpgradeBanner";
import { QrReceptionKit } from "@/components/QrReceptionKit";
import { AppointmentsPanel } from "@/components/AppointmentsPanel";
import { TeamManagementPanel } from "@/components/TeamManagementPanel";
import { ConnectedWebsitesPanel } from "@/components/ConnectedWebsitesPanel";
import { PageFadeIn, SpringCard } from "@/components/ui/MotionPrimitives";
import {
  api,
  ApiError,
  type AutomationMode,
  type DashboardOverview,
  type LeadLogItem,
  type LeadMessageItem,
  type LeadState,
  type QueueSnapshotResponse,
  type Tenant,
} from "@/lib/api";
import { usePolling } from "@/components/chat/usePolling";

const STATE_FILTERS: Array<LeadState | "ALL"> = [
  "ALL",
  "QUALIFYING",
  "SLOT_PROPOSED",
  "BOOKED",
  "ESCALATED",
  "COLD",
];

function stateBadgeStyle(state: LeadState): string {
  switch (state) {
    case "BOOKED":
      return "bg-[#E8F3EC] text-[#1B4332]";
    case "ESCALATED":
      return "bg-[#FDF2EE] text-[#C25934]";
    case "SLOT_PROPOSED":
      return "bg-[#EEF3FB] text-[#28559A]";
    case "COLD":
      return "bg-[#F1ECE4] text-[#6B645C]";
    default:
      return "bg-[#F5F1EA] text-[#575049]";
  }
}

function formatEscalationReason(reason: string): string {
  const lower = reason.trim().toLowerCase();
  if (lower.startsWith("off_topic:")) return "Not a lead: chatting";
  if (lower === "price_ungrounded" || lower === "unverified_price") return "Unlisted price requested";
  if (lower === "discount_request" || lower === "discount") return "Discount requested";
  if (lower === "angry" || lower === "frustrated" || lower === "complaint") {
    return "Customer needs owner help";
  }
  const normalized = reason.trim().replace(/_/g, " ");
  return normalized ? normalized[0].toUpperCase() + normalized.slice(1) : "Needs owner review";
}

function formatStateLabel(state: LeadState | "ALL"): string {
  switch (state) {
    case "ALL":
      return "All";
    case "NEW":
      return "New";
    case "QUALIFYING":
      return "In Progress";
    case "SLOT_PROPOSED":
      return "Picking a Time";
    case "BOOKED":
      return "Booked";
    case "ESCALATED":
      return "Needs Attention";
    case "COLD":
      return "No Reply";
  }
}

function formatCustomerLabel(name: string | null | undefined, phone: string): string {
  if (name && name.trim()) return name.trim();
  if (phone.startsWith("web_")) return "Website Visitor";
  return phone;
}

function formatPhoneSublabel(phone: string): string {
  if (phone.startsWith("web_")) return "Website Chat";
  return phone;
}

function formatLanguageLabel(lang: string): string {
  switch (lang.toLowerCase()) {
    case "en":
      return "English";
    case "hi":
      return "Hindi";
    case "mr":
      return "Marathi";
    case "hinglish":
      return "Hinglish";
    default:
      return lang.toUpperCase();
  }
}

function customerInitials(name: string | null | undefined, phone: string): string {
  const label = formatCustomerLabel(name, phone);
  if (label === "Website Visitor") return "WV";
  return label
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");
}

function DashboardContent() {
  const reduce = useReducedMotion();
  const searchParams = useSearchParams();
  const router = useRouter();
  const initialTenantId = searchParams.get("tenant");

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [selectedTenantId, setSelectedTenantId] = useState<string>("");
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [leads, setLeads] = useState<LeadLogItem[]>([]);
  const [stateFilter, setStateFilter] = useState<LeadState | "ALL">("ALL");
  const [showTestChats, setShowTestChats] = useState<boolean>(false);
  const [selectedLead, setSelectedLead] = useState<LeadLogItem | null>(null);
  const [messages, setMessages] = useState<LeadMessageItem[]>([]);
  const [messagesLoading, setMessagesLoading] = useState(false);
  const [messagesError, setMessagesError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [filterLoading, setFilterLoading] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [editingDraftId, setEditingDraftId] = useState<string | null>(null);
  const [editingDraftText, setEditingDraftText] = useState<string>("");
  const [approvingId, setApprovingId] = useState<string | null>(null);
  const [replyText, setReplyText] = useState<string>("");
  const [sendingReply, setSendingReply] = useState(false);
  const [openCitationMsgId, setOpenCitationMsgId] = useState<string | null>(null);
  const [showQrKit, setShowQrKit] = useState(false);
  const [showRoiDetails, setShowRoiDetails] = useState(false);
  const [activeTab, setActiveTab] = useState<"inbox" | "appointments" | "queue" | "team" | "websites">("inbox");
  const [queueSnap, setQueueSnap] = useState<QueueSnapshotResponse | null>(null);
  const [queueLoading, setQueueLoading] = useState(false);
  const [mobileShowThread, setMobileShowThread] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const messagesListRef = useRef<HTMLUListElement | null>(null);

  const loadTenants = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .me()
      .then((me) => {
        if (me.staff_role === "receptionist") {
          router.replace("/desk");
          return null;
        }
        return api.listTenants();
      })
      .then((list) => {
        if (!list) return;
        setTenants(list);
        if (list.length > 0) {
          const match =
            initialTenantId && list.some((t) => t.id === initialTenantId)
              ? initialTenantId
              : list[0].id;
          setSelectedTenantId(match);
        } else {
          setLoading(false);
        }
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          router.replace(loginHref(window.location.pathname + window.location.search));
          return;
        }
        setError(
          err instanceof ApiError
            ? err.message
            : "Could not reach the backend API. Please try again."
        );
        setLoading(false);
      });
  }, [initialTenantId, router]);

  useEffect(() => {
    if (activeTab !== "queue" || !selectedTenantId) return;
    let active = true;
    setQueueLoading(true);
    api
      .getDeskQueue(selectedTenantId)
      .then((s) => {
        if (active) setQueueSnap(s);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setQueueLoading(false);
      });
    return () => {
      active = false;
    };
  }, [activeTab, selectedTenantId]);

  useEffect(() => {
    loadTenants();
  }, [loadTenants]);

  const loadTenantData = useCallback(
    async (
      tenantId: string,
      filter: LeadState | "ALL",
      showFullLoader = true,
      includeTest = showTestChats
    ) => {
      if (!tenantId) return;
      if (showFullLoader) setLoading(true);
      else setFilterLoading(true);
      setError(null);
      try {
        const [ov, leadList] = await Promise.all([
          api.getDashboardOverview(tenantId),
          api.listLeads(tenantId, filter, includeTest),
        ]);
        setOverview(ov);
        setLeads(leadList);
        setSelectedLead((prev) =>
          prev && leadList.some((l) => l.id === prev.id)
            ? (leadList.find((l) => l.id === prev.id) ?? prev)
            : (leadList[0] ?? null)
        );
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load vendor dashboard.");
      } finally {
        setLoading(false);
        setFilterLoading(false);
      }
    },
    [showTestChats]
  );

  useEffect(() => {
    if (selectedTenantId) {
      setMobileShowThread(false);
      void loadTenantData(selectedTenantId, stateFilter, leads.length === 0, showTestChats);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedTenantId, stateFilter, showTestChats, loadTenantData]);

  useEffect(() => {
    if (messagesListRef.current) {
      messagesListRef.current.scrollTop = messagesListRef.current.scrollHeight;
    }
  }, [messages, selectedLead?.id]);

  const loadLeadMessages = useCallback(async (tenantId: string, leadId: string) => {
    setMessages([]);
    setMessagesLoading(true);
    setMessagesError(null);
    try {
      const msgs = await api.listLeadMessages(tenantId, leadId);
      setMessages(msgs);
    } catch (err) {
      setMessagesError(err instanceof ApiError ? err.message : "Could not load messages.");
    } finally {
      setMessagesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!selectedTenantId || !selectedLead?.id) {
      setMessages([]);
      setMessagesError(null);
      setMessagesLoading(false);
      return;
    }
    void loadLeadMessages(selectedTenantId, selectedLead.id);
  }, [selectedTenantId, selectedLead?.id, loadLeadMessages]);

  // Live inbox: refresh overview, lead list, and open thread every 4s (paused when tab hidden).
  usePolling(
    async () => {
      if (!selectedTenantId || sendingReply || editingDraftId || approvingId) return;
      try {
        const [ov, leadList] = await Promise.all([
          api.getDashboardOverview(selectedTenantId),
          api.listLeads(selectedTenantId, stateFilter, showTestChats),
        ]);
        setOverview(ov);
        setLeads(leadList);
        setSelectedLead((prev) =>
          prev ? (leadList.find((l) => l.id === prev.id) ?? prev) : null
        );
        if (selectedLead) {
          const msgs = await api.listLeadMessages(selectedTenantId, selectedLead.id);
          setMessages((prev) =>
            prev.some((m) => m.id.startsWith("temp-")) ? prev : msgs
          );
          setMessagesError(null);
        }
      } catch {
        // transient; next tick retries
      }
    },
    4000,
    activeTab === "inbox" && !!selectedTenantId
  );

  const handleToggleMode = async (mode: AutomationMode) => {
    if (!selectedTenantId || !overview || overview.tenant.automation_mode === mode) return;
    setToggling(true);
    setError(null);
    try {
      const updated = await api.updateAutomationMode(selectedTenantId, mode);
      setOverview({
        ...overview,
        tenant: { ...overview.tenant, automation_mode: updated.automation_mode },
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update automation mode.");
    } finally {
      setToggling(false);
    }
  };

  const handleApproveDraft = async (msg: LeadMessageItem, editedContent?: string) => {
    if (!selectedTenantId || !selectedLead) return;
    setApprovingId(msg.id);
    setError(null);
    try {
      const updated = await api.approveDraft(
        selectedTenantId,
        selectedLead.id,
        msg.id,
        editedContent
      );
      setMessages((prev) => prev.map((m) => (m.id === updated.id ? updated : m)));
      setEditingDraftId(null);
      setEditingDraftText("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to approve draft.");
    } finally {
      setApprovingId(null);
    }
  };

  const handleOwnerReply = async (handBackToAi: boolean) => {
    const content = replyText.trim();
    if (!selectedTenantId || !selectedLead || !content || sendingReply) return;
    setSendingReply(true);
    setError(null);
    const optimisticId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        direction: "outbound",
        content,
        agent_name: "owner",
        critic_verdict: null,
        created_at: new Date().toISOString(),
      },
    ]);
    setReplyText("");
    try {
      const res = await api.sendOwnerReply(selectedTenantId, selectedLead.id, {
        content,
        hand_back_to_ai: handBackToAi,
      });
      setMessages((prev) => prev.map((m) => (m.id === optimisticId ? res.message : m)));
      setSelectedLead((prev) =>
        prev
          ? {
              ...prev,
              state: res.lead_state,
              escalation_reason: res.escalation_reason,
              message_count: prev.message_count + 1,
            }
          : prev
      );
      setLeads((prev) =>
        prev.map((l) =>
          l.id === selectedLead.id
            ? {
                ...l,
                state: res.lead_state,
                escalation_reason: res.escalation_reason,
                message_count: l.message_count + 1,
              }
            : l
        )
      );
      if (handBackToAi) {
        void loadTenantData(selectedTenantId, stateFilter);
      }
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      setReplyText(content);
      setError(err instanceof ApiError ? err.message : "Failed to send owner reply.");
    } finally {
      setSendingReply(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl px-6 py-8 sm:px-8">
      <PageFadeIn>
      {/* Warm Header Strip */}
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4 border-b border-[#E6DFD5]/80 pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-2xl font-semibold tracking-tight text-[#1F1C18] sm:text-[26px]">
              {tenants.length > 1
                ? "Customer Inbox"
                : (overview?.tenant.business_name ?? "Customer Inbox")}
            </h1>
            {tenants.length > 1 && (
              <select
                aria-label="Switch business"
                value={selectedTenantId}
                onChange={(e) => setSelectedTenantId(e.target.value)}
                className="min-h-9 rounded-full border border-[#E2D9CE] bg-white px-3.5 py-1 text-xs font-medium text-[#3D3832] shadow-2xs transition-colors focus:border-[#1B4332] focus:outline-none"
              >
                {tenants.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.business_name}
                  </option>
                ))}
              </select>
            )}
          </div>
          <p className="mt-1.5 text-xs text-[#6B645C]">
            {overview?.tenant.automation_mode === "draft"
              ? "Draft Mode: Your AI prepares replies here for you to review and approve before sending."
              : "Auto-Pilot ON: Your AI replies automatically using only your saved price list."}
          </p>
        </div>

        {overview && (
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="inline-flex rounded-full border border-[#E2D9CE] bg-[#EFEAE2] p-0.5 shadow-2xs">
              <button
                type="button"
                disabled={toggling}
                aria-pressed={overview.tenant.automation_mode === "draft"}
                onClick={() => handleToggleMode("draft")}
                className={`min-h-8 rounded-full px-3.5 py-1.5 text-xs font-medium transition-all ${
                  overview.tenant.automation_mode === "draft"
                    ? "bg-white text-[#1F1C18] shadow-2xs"
                    : "text-[#6B645C] hover:text-[#1F1C18]"
                }`}
              >
                Draft Mode
              </button>
              <button
                type="button"
                disabled={toggling}
                aria-pressed={overview.tenant.automation_mode === "autopilot"}
                onClick={() => handleToggleMode("autopilot")}
                className={`inline-flex min-h-8 items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-medium transition-all ${
                  overview.tenant.automation_mode === "autopilot"
                    ? "bg-[#1B4332] text-white shadow-2xs"
                    : "text-[#6B645C] hover:text-[#1F1C18]"
                }`}
              >
                {overview.tenant.automation_mode === "autopilot" && (
                  <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-[#74C69D]" />
                )}
                Auto-Pilot
              </button>
            </div>

            {overview.tenant.public_slug && (
              <button
                type="button"
                data-testid="toggle-qr-kit-btn"
                onClick={() => setShowQrKit((prev) => !prev)}
                className={`inline-flex min-h-9 items-center rounded-full px-4 py-1.5 text-xs font-semibold transition-all active:scale-[0.98] ${
                  showQrKit
                    ? "bg-[#1F1C18] text-white shadow-xs"
                    : "bg-[#E8F3EC] text-[#1B4332] ring-1 ring-inset ring-[#CBE4D4] hover:bg-[#D8ECDF]"
                }`}
              >
                {showQrKit ? "Hide QR & Link" : "Share Link & QR"}
              </button>
            )}
            <Link
              href="/desk"
              className="inline-flex min-h-9 items-center rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white shadow-xs transition-all hover:bg-[#143326] active:scale-[0.98]"
            >
              Reception Desk ↗
            </Link>
          </div>
        )}
      </div>

      {error && (
        <div
          role="alert"
          className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-sm text-[#9A3412]"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => {
              if (tenants.length === 0) loadTenants();
              else void loadTenantData(selectedTenantId, stateFilter);
            }}
            className="rounded-full bg-white px-3.5 py-1 text-xs font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
          >
            Retry
          </button>
        </div>
      )}

      {!loading && tenants.length === 0 && !error && (
        <div className="card-elevated mt-6 rounded-3xl p-10 text-center">
          <h2 className="font-display text-lg font-semibold text-[#1F1C18]">
            No business set up yet
          </h2>
          <p className="mx-auto mt-1.5 max-w-md text-sm text-[#6B645C]">
            Add your business profile and price list to start receiving customer chats and bookings.
          </p>
          <Link
            href="/onboarding"
            className="mt-5 inline-flex rounded-full bg-[#1B4332] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#143326]"
          >
            Set up business &rarr;
          </Link>
        </div>
      )}

      {overview && (
        <>
          {/* Unified Calm Summary Strip (Replaces 7 noisy separate boxes) */}
          <section className="card-elevated overflow-hidden rounded-3xl">
            <dl className="grid grid-cols-2 divide-y divide-[#EFEAE2] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
              <div className="px-5 py-4">
                <dt className="text-[11px] font-medium text-[#6B645C]">Confirmed Bookings</dt>
                <dd className="font-display mt-1 text-2xl font-semibold tabular text-[#1B4332]">
                  {overview.stats.booked_leads}
                </dd>
              </div>
              <div
                className={`px-5 py-4 ${
                  overview.stats.escalated_leads > 0 ? "bg-[#FDF6F2]" : ""
                }`}
              >
                <dt className="text-[11px] font-medium text-[#6B645C]">Needs Attention</dt>
                <dd className="font-display mt-1 text-2xl font-semibold tabular text-[#C25934]">
                  {overview.stats.escalated_leads}
                </dd>
              </div>
              <div className="px-5 py-4">
                <dt className="text-[11px] font-medium text-[#6B645C]">Total Customers</dt>
                <dd className="font-display mt-1 text-2xl font-semibold tabular text-[#1F1C18]">
                  {overview.stats.total_leads}
                </dd>
              </div>
              <div className="px-5 py-4">
                <dt className="text-[11px] font-medium text-[#6B645C]">Saved Price Items</dt>
                <dd className="font-display mt-1 text-2xl font-semibold tabular text-[#1F1C18]">
                  {overview.stats.knowledge_chunks_count}
                </dd>
              </div>
            </dl>

            <UpgradeBanner
              used={overview.stats.replies_used ?? 0}
              limit={overview.stats.reply_limit}
              addonReplies={overview.stats.addon_pack_replies || undefined}
              tenantId={selectedTenantId}
              currency={overview.tenant.billing_provider === "dodo" ? "USD" : "INR"}
              timezone={overview.tenant.timezone}
            />

            {/* Collapsible AI Guardrail Details */}
            <div className="border-t border-[#EFEAE2] bg-[#FCFBF9] px-5 py-2.5">
              <button
                type="button"
                onClick={() => setShowRoiDetails((prev) => !prev)}
                className="flex w-full items-center justify-between text-xs font-medium text-[#575049] hover:text-[#1F1C18]"
              >
                <span>{showRoiDetails ? "Hide AI Guardrail Details" : "Show AI Guardrail Details"}</span>
                <span className="text-[10px]">{showRoiDetails ? "▲" : "▼"}</span>
              </button>
            </div>

            {showRoiDetails && (
              <dl
                data-testid="roi-strip"
                className="grid grid-cols-1 divide-y divide-[#EFEAE2] border-t border-[#EFEAE2] bg-[#FCFBF9] lg:grid-cols-4 lg:divide-x lg:divide-y-0"
              >
                <SpringCard delay={0} className="flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-white">
                  <div>
                    <dt className="flex items-center gap-1.5 text-[11px] font-semibold text-[#1B4332]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#2D6A4F]" />
                      <span>Bookings While You Were Closed</span>
                    </dt>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      {overview.stats.confirmed_appointments ?? 0} confirmed bookings in total
                    </p>
                  </div>
                  <dd
                    data-testid="roi-after-hours-count"
                    className="font-mono text-xl font-semibold tabular text-[#1B4332]"
                  >
                    {overview.stats.after_hours_bookings_count ?? 0}
                  </dd>
                </SpringCard>

                <SpringCard delay={0.05} className="flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-white">
                  <div>
                    <dt className="flex items-center gap-1.5 text-[11px] font-semibold text-[#C25934]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#C25934]" />
                      <span>Price Checks Blocked</span>
                    </dt>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      Replies held back because the price didn&apos;t match your saved info
                    </p>
                  </div>
                  <dd
                    data-testid="roi-guardrails-count"
                    className="font-mono text-xl font-semibold tabular text-[#C25934]"
                  >
                    {overview.stats.price_guardrails_triggered ?? 0}
                  </dd>
                </SpringCard>

                <SpringCard delay={0.1} className="flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-white">
                  <div>
                    <dt className="flex items-center gap-1.5 text-[11px] font-semibold text-[#3D3832]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#1B4332]" />
                      <span>Verified Price Replies</span>
                    </dt>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      Checked against your saved knowledge
                    </p>
                  </div>
                  <dd
                    data-testid="roi-verified-replies"
                    className="font-mono text-xl font-semibold tabular text-[#1F1C18]"
                  >
                    {overview.stats.verified_replies_count ?? 0}
                  </dd>
                </SpringCard>

                <SpringCard delay={0.15} className="flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-white">
                  <div>
                    <dt className="flex items-center gap-1.5 text-[11px] font-semibold text-[#3D3832]">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#28559A]" />
                      <span>Appointment Reminders Sent</span>
                    </dt>
                    <p className="mt-0.5 text-[11px] text-[#6B645C]">
                      Day before and 2 hours before
                    </p>
                  </div>
                  <dd
                    data-testid="roi-reminders-sent"
                    className="font-mono text-xl font-semibold tabular text-[#1F1C18]"
                  >
                    {overview.stats.reminders_sent ?? 0}
                  </dd>
                </SpringCard>
              </dl>
            )}
          </section>

          {showQrKit && overview.tenant.public_slug && (
            <div className="mt-5">
              <QrReceptionKit
                businessName={overview.tenant.business_name}
                businessCategory={overview.tenant.business_category}
                publicSlug={overview.tenant.public_slug}
                bookingEnabled={overview.tenant.booking_enabled !== false}
              />
            </div>
          )}

          {/* Inbox | Appointments | Live Queue | Team | Websites tabs */}
          <div role="tablist" aria-label="Dashboard view" className="mt-6 inline-flex flex-wrap gap-1 rounded-2xl border border-[#E6DFD5] bg-[#EFEAE2]/85 p-1">
            {(overview.tenant.booking_enabled !== false
              ? (["inbox", "appointments", "queue", "team", "websites"] as const)
              : (["inbox", "team", "websites"] as const)
            ).map((tab) => (
              <button
                key={tab}
                id={`tab-${tab}`}
                type="button"
                role="tab"
                aria-selected={activeTab === tab}
                aria-controls={`panel-${tab}`}
                onClick={() => setActiveTab(tab)}
                className={`min-h-9 rounded-xl px-4 py-1.5 text-xs font-semibold transition-all ${
                  activeTab === tab
                    ? "bg-white text-[#1F1C18] shadow-[0_1px_2px_rgba(31,28,24,0.08)]"
                    : "text-[#6B645C] hover:text-[#1F1C18]"
                }`}
              >
                {tab === "inbox"
                  ? "Inbox"
                  : tab === "appointments"
                    ? "Appointments"
                    : tab === "queue"
                      ? "Live Queue"
                      : tab === "team"
                        ? "Team"
                        : "Websites"}
              </button>
            ))}
          </div>

          <div id={`panel-${activeTab}`} role="tabpanel" aria-labelledby={`tab-${activeTab}`}>
          {activeTab === "appointments" && overview.tenant.booking_enabled !== false ? (
            <AppointmentsPanel tenantId={selectedTenantId} />
          ) : activeTab === "team" ? (
            <TeamManagementPanel tenantId={selectedTenantId} />
          ) : activeTab === "websites" ? (
            <ConnectedWebsitesPanel tenantId={selectedTenantId} />
          ) : activeTab === "queue" && overview.tenant.booking_enabled !== false ? (
            <div className="mt-5 rounded-3xl border border-[#E6DFD5] bg-white p-5 shadow-2xs sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="font-display text-base font-semibold text-[#1F1C18]">
                    Live Queue Monitor
                  </h2>
                  <p className="mt-0.5 text-xs text-[#6B645C]">
                    Read-only view for owners &amp; admins. Receptionists manage tokens from ZeroLeak Desk.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setQueueLoading(true);
                    void api
                      .getDeskQueue(selectedTenantId)
                      .then(setQueueSnap)
                      .finally(() => setQueueLoading(false));
                  }}
                  className="rounded-xl border border-[#E2D9CE] bg-white px-3 py-1.5 text-xs font-medium text-[#1B4332] hover:bg-[#FAF8F5]"
                >
                  Refresh
                </button>
              </div>
              {queueLoading && !queueSnap ? (
                <p className="mt-4 text-xs text-[#6B645C]">Loading live queue…</p>
              ) : queueSnap ? (
                <div className="mt-4 grid gap-3 sm:grid-cols-4">
                  <div className="rounded-2xl bg-[#FAF8F5] p-3.5">
                    <p className="text-[11px] font-medium text-[#6B645C]">Now Serving</p>
                    <p className="mt-1 font-display text-xl font-bold text-[#1B4332]">
                      {queueSnap.now_serving ? `#${queueSnap.now_serving.token_number}` : "—"}
                    </p>
                  </div>
                  <div className="rounded-2xl bg-[#FAF8F5] p-3.5">
                    <p className="text-[11px] font-medium text-[#6B645C]">Waiting</p>
                    <p className="mt-1 font-display text-xl font-bold text-[#1F1C18]">
                      {queueSnap.waiting.length}
                    </p>
                  </div>
                  <div className="rounded-2xl bg-[#FAF8F5] p-3.5">
                    <p className="text-[11px] font-medium text-[#6B645C]">Pending Approval</p>
                    <p className="mt-1 font-display text-xl font-bold text-[#9A3412]">
                      {queueSnap.pending.length}
                    </p>
                  </div>
                  <div className="rounded-2xl bg-[#FAF8F5] p-3.5">
                    <p className="text-[11px] font-medium text-[#6B645C]">Served Today</p>
                    <p className="mt-1 font-display text-xl font-bold text-[#1F1C18]">
                      {queueSnap.served_count}
                    </p>
                  </div>
                </div>
              ) : (
                <p className="mt-4 text-xs text-[#6B645C]">No queue data available.</p>
              )}
            </div>
          ) : (
          <>
          {/* Filter Pills */}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {STATE_FILTERS.map((st) => {
                const isSelected = stateFilter === st;
                return (
                  <button
                    key={st}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => setStateFilter(st)}
                    className={`relative rounded-full px-3.5 py-1.5 text-xs font-medium transition-colors ${
                      isSelected
                        ? "text-white"
                        : "bg-white text-[#575049] ring-1 ring-inset ring-[#E6DFD5] hover:bg-[#FCFBF9] hover:text-[#1F1C18]"
                    }`}
                  >
                    {isSelected && (
                      <motion.span
                        layoutId={reduce ? undefined : "dashboard-filter-pill"}
                        transition={{ type: "spring", stiffness: 420, damping: 32 }}
                        className="absolute inset-0 rounded-full bg-[#1B4332] shadow-2xs"
                      />
                    )}
                    <span className="relative z-10">{formatStateLabel(st)}</span>
                  </button>
                );
              })}
            </div>
            <div className="flex flex-wrap items-center gap-4">
              <label className="flex cursor-pointer items-center gap-1.5 text-xs text-[#575049]">
                <input
                  type="checkbox"
                  checked={showTestChats}
                  onChange={(e) => setShowTestChats(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-[#E2D9CE] accent-[#1B4332]"
                />
                <span>Show test chats</span>
              </label>
              <Link
                href={`/onboarding?tenant=${overview.tenant.id}`}
                className="text-xs font-semibold text-[#1B4332] hover:underline"
              >
                + Edit Knowledge &amp; Hours
              </Link>
            </div>
          </div>

          {/* Warm Minimal 2-Column Inbox Workspace */}
          <div className="card-elevated mt-4 grid overflow-hidden rounded-3xl lg:grid-cols-12">
            {/* Left Conversation List */}
            <div
              className={`border-b border-[#EFEAE2] bg-white lg:col-span-4 lg:border-b-0 lg:border-r ${
                mobileShowThread && selectedLead ? "hidden lg:block" : "block"
              }`}
            >
              <div className="flex items-center justify-between border-b border-[#F3EEE6] px-5 py-3.5">
                <p className="text-xs font-semibold text-[#6B645C]">
                  Conversations ({leads.length})
                </p>
                {filterLoading && (
                  <span className="text-[11px] text-[#6B645C]">Updating...</span>
                )}
              </div>

              {loading ? (
                <p className="px-5 py-12 text-center text-xs text-[#6B645C]">
                  Loading conversations...
                </p>
              ) : leads.length === 0 ? (
                <p className="px-5 py-14 text-center text-sm text-[#6B645C]">
                  No customer chats in this view yet.
                </p>
              ) : (
                <ul className="divide-y divide-[#F3EEE6]">
                  {leads.map((lead) => {
                    const active = selectedLead?.id === lead.id;
                    return (
                      <li key={lead.id}>
                        <button
                          type="button"
                          aria-current={active ? "true" : undefined}
                          onClick={() => {
                            setSelectedLead(lead);
                            setMobileShowThread(true);
                          }}
                          className={`w-full cursor-pointer px-5 py-4 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#1B4332]/40 ${
                            active ? "bg-[#F6F3EE]" : "hover:bg-[#FCFBF9]"
                          }`}
                        >
                        <div className="flex items-start gap-3">
                          <div
                            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                              active
                                ? "bg-[#1B4332] text-white"
                                : "bg-[#EFEAE2] text-[#575049]"
                            }`}
                          >
                            {customerInitials(lead.customer_name, lead.customer_phone)}
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center justify-between gap-2">
                              <p className="truncate text-sm font-semibold text-[#1F1C18]">
                                {formatCustomerLabel(lead.customer_name, lead.customer_phone)}
                              </p>
                              <span
                                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${stateBadgeStyle(lead.state)}`}
                              >
                                {lead.state === "ESCALATED" && (
                                  <span
                                    aria-hidden="true"
                                    className={`h-1.5 w-1.5 rounded-full bg-[#C25934] ${
                                      reduce ? "" : "animate-pulse"
                                    }`}
                                  />
                                )}
                                {formatStateLabel(lead.state)}
                              </span>
                            </div>
                            <p className="mt-0.5 text-xs text-[#6B645C]">
                              {formatPhoneSublabel(lead.customer_phone)} ·{" "}
                              {formatLanguageLabel(lead.preferred_language)}
                            </p>
                            <div className="mt-2 flex items-center justify-between text-xs text-[#6B645C]">
                              <span className="truncate">
                                {lead.escalation_reason ? (
                                  <span
                                    className={`font-medium ${
                                      lead.escalation_reason.startsWith("off_topic:")
                                        ? "text-[#6B645C]"
                                        : "text-[#C25934]"
                                    }`}
                                  >
                                    {formatEscalationReason(lead.escalation_reason)}
                                  </span>
                                ) : (
                                  lead.interested_service || "General inquiry"
                                )}
                              </span>
                              <span className="shrink-0 tabular text-[11px] text-[#6B645C]">
                                {lead.message_count}{" "}
                                {lead.message_count === 1 ? "msg" : "msgs"}
                              </span>
                            </div>
                          </div>
                        </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            {/* Right Conversation Canvas */}
            <aside
              className={`flex-col bg-[#FBF9F6] lg:col-span-8 ${
                mobileShowThread && selectedLead ? "flex" : "hidden lg:flex"
              }`}
            >
              <AnimatePresence mode="wait">
              <motion.div
                key={selectedLead?.id ?? "empty"}
                initial={reduce ? false : { opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={reduce ? undefined : { opacity: 0 }}
                transition={{ duration: 0.16 }}
                className="flex flex-1 flex-col"
              >
              <div className="flex items-center justify-between gap-2 border-b border-[#EFEAE2] bg-white px-6 py-4">
                {selectedLead ? (
                  <>
                    <div className="flex min-w-0 items-center gap-3">
                      <button
                        type="button"
                        onClick={() => setMobileShowThread(false)}
                        className="inline-flex min-h-11 shrink-0 items-center gap-1 rounded-full border border-[#E2D9CE] bg-white px-3 text-xs font-medium text-[#3D3832] lg:hidden"
                      >
                        ← All
                      </button>
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#E8F3EC] text-xs font-semibold text-[#1B4332]">
                        {customerInitials(selectedLead.customer_name, selectedLead.customer_phone)}
                      </div>
                      <div>
                        <p className="text-sm font-semibold text-[#1F1C18]">
                          {formatCustomerLabel(
                            selectedLead.customer_name,
                            selectedLead.customer_phone
                          )}
                        </p>
                        <p className="text-[11px] text-[#6B645C]">
                          {formatPhoneSublabel(selectedLead.customer_phone)} ·{" "}
                          {formatLanguageLabel(selectedLead.preferred_language)}
                        </p>
                      </div>
                    </div>
                    <span
                      className={`rounded-full px-3 py-1 text-[11px] font-medium ${stateBadgeStyle(selectedLead.state)}`}
                    >
                      {formatStateLabel(selectedLead.state)}
                    </span>
                  </>
                ) : (
                  <h2 className="text-xs font-semibold text-[#6B645C]">
                    Customer Chat &amp; Quick Reply
                  </h2>
                )}
              </div>

              {selectedLead?.state === "ESCALATED" && selectedLead.escalation_reason && (
                <div className="border-b border-[#F3C6B4] bg-[#FDF6F2] px-6 py-2.5 text-xs text-[#9A3412]">
                  <span className="font-semibold">Needs attention:</span>{" "}
                  {formatEscalationReason(selectedLead.escalation_reason)}
                </div>
              )}

              {!selectedLead ? (
                <p className="my-auto py-16 text-center text-xs text-[#6B645C]">
                  Select a customer on the left to read their chat and reply.
                </p>
              ) : (
                <>
                  {messagesError ? (
                    <div
                      role="alert"
                      className="m-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#F5C2B4] bg-[#FDF2EE] px-4 py-3 text-xs text-[#9A3412]"
                    >
                      <span>{messagesError}</span>
                      <button
                        type="button"
                        onClick={() => void loadLeadMessages(selectedTenantId, selectedLead.id)}
                        className="rounded-full bg-white px-3 py-1 font-semibold text-[#9A3412] ring-1 ring-inset ring-[#F5C2B4] hover:bg-[#FBF9F6]"
                      >
                        Retry
                      </button>
                    </div>
                  ) : messagesLoading && messages.length === 0 ? (
                    <p className="my-auto py-16 text-center text-xs text-[#6B645C]">
                      Loading messages...
                    </p>
                  ) : messages.length === 0 ? (
                    <p className="my-auto py-16 text-center text-xs text-[#6B645C]">
                      No messages yet.
                    </p>
                  ) : (
                    <ul
                      ref={messagesListRef}
                      className="max-h-[60dvh] flex-1 space-y-3.5 overflow-y-auto px-6 py-5 lg:max-h-[480px]"
                    >
                      {messages.map((msg) => {
                        const inbound = msg.direction === "inbound";
                        const isDraft = msg.direction === "draft";
                        const isOwner = !inbound && !isDraft && msg.agent_name === "owner";
                        const isEditing = editingDraftId === msg.id;

                        return (
                          <li
                            key={msg.id}
                            className={`flex flex-col ${inbound ? "items-start" : "items-end"}`}
                          >
                            <div
                              className={`${isDraft ? "w-full sm:w-auto sm:max-w-[85%]" : "max-w-[85%]"} rounded-2xl px-4 py-3 text-[13px] leading-relaxed ${
                                inbound
                                  ? "rounded-tl-sm border border-[#E6DFD5] bg-white text-[#1F1C18] shadow-2xs"
                                  : isDraft
                                    ? "rounded-tr-sm border border-[#F3C6B4] bg-[#FDF6F2] text-[#1F1C18]"
                                    : isOwner
                                      ? "rounded-tr-sm bg-[#1F1C18] text-white"
                                      : "rounded-tr-sm bg-[#1B4332] text-white"
                              }`}
                            >
                              <div
                                className={`mb-1 flex items-center justify-between gap-4 text-[10px] ${
                                  inbound || isDraft ? "text-[#6B645C]" : "text-white/75"
                                }`}
                              >
                                <span className="font-semibold">
                                  {inbound
                                    ? "Customer"
                                    : isDraft
                                      ? "AI Draft (Needs Approval)"
                                      : isOwner
                                        ? "You (Owner)"
                                        : "AI Receptionist"}
                                </span>
                                {msg.critic_verdict && (
                                  <span
                                    className={
                                      msg.critic_verdict === "approved"
                                        ? inbound || isDraft
                                          ? "font-medium text-[#1B4332]"
                                          : "font-medium text-[#B7E4C7]"
                                        : "font-medium text-[#C25934]"
                                    }
                                  >
                                    {msg.critic_verdict === "approved"
                                      ? "✓ Price Checked"
                                      : "Needs Review"}
                                  </span>
                                )}
                              </div>

                              {isEditing ? (
                                <div className="mt-2 space-y-2">
                                  <textarea
                                    rows={3}
                                    aria-label="Edit AI draft reply"
                                    value={editingDraftText}
                                    onChange={(e) => setEditingDraftText(e.target.value)}
                                    className="w-full rounded-xl border border-[#E2D9CE] bg-white p-2.5 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
                                  />
                                  <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
                                    <button
                                      type="button"
                                      disabled={approvingId === msg.id || !editingDraftText.trim()}
                                      onClick={() =>
                                        void handleApproveDraft(msg, editingDraftText)
                                      }
                                      className="rounded-full bg-[#1B4332] px-3 py-1 text-xs font-medium text-white hover:bg-[#143326] disabled:opacity-50 min-h-11 w-full sm:min-h-0 sm:w-auto"
                                    >
                                      {approvingId === msg.id ? "Sending..." : "Save & Send"}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingDraftId(null);
                                        setEditingDraftText("");
                                      }}
                                      className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1 text-xs font-medium text-[#575049] hover:text-[#1F1C18] min-h-11 w-full sm:min-h-0 sm:w-auto"
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  {inbound ? (
                                    <p className="whitespace-pre-line"><Linkify text={msg.content} /></p>
                                  ) : (
                                    <FormattedChatText text={msg.content} />
                                  )}
                                  <AttachmentCards attachments={msg.attachments} />

                                  {isDraft && (
                                    <div className="mt-3 flex flex-col gap-2 border-t border-[#F3C6B4]/60 pt-2.5 sm:flex-row sm:items-center">
                                      <button
                                        type="button"
                                        disabled={approvingId === msg.id}
                                        onClick={() => void handleApproveDraft(msg)}
                                        className="rounded-full bg-[#1B4332] px-3.5 py-1 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50 min-h-11 w-full sm:min-h-0 sm:w-auto"
                                      >
                                        {approvingId === msg.id ? "Sending..." : "Approve & Send"}
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          setEditingDraftId(msg.id);
                                          setEditingDraftText(msg.content);
                                        }}
                                        className="rounded-full border border-[#E2D9CE] bg-white px-3 py-1 text-xs font-medium text-[#3D3832] hover:bg-[#FCFBF9] min-h-11 w-full sm:min-h-0 sm:w-auto"
                                      >
                                        Edit
                                      </button>
                                    </div>
                                  )}
                                </>
                              )}
                            </div>

                            {!inbound &&
                              !isEditing &&
                              msg.cited_sources &&
                              msg.cited_sources.length > 0 && (
                                <div className="mt-1.5 max-w-[85%]">
                                  <button
                                    type="button"
                                    data-testid="verified-price-proof-btn"
                                    aria-expanded={openCitationMsgId === msg.id}
                                    onClick={() =>
                                      setOpenCitationMsgId(
                                        openCitationMsgId === msg.id ? null : msg.id
                                      )
                                    }
                                    className="inline-flex items-center gap-1.5 rounded-full bg-[#E8F3EC] px-2.5 py-0.5 text-[11px] font-medium text-[#1B4332] transition-colors hover:bg-[#D8ECDF]"
                                  >
                                    <span className="h-1.5 w-1.5 rounded-full bg-[#2D6A4F]" />
                                    Verified from Rate Card ({msg.cited_sources.length})
                                  </button>
                                  {openCitationMsgId === msg.id && (
                                    <div
                                      data-testid="verified-price-proof-drawer"
                                      className="mt-1.5 space-y-1.5 rounded-2xl border border-[#CBE4D3] bg-white p-3 text-left text-[11px] text-[#3D3832] shadow-2xs"
                                    >
                                      {msg.cited_sources.map((src) => (
                                        <div key={src.chunk_id}>
                                          <div className="flex items-center justify-between gap-2">
                                            <span className="font-semibold text-[#1F1C18]">
                                              {src.source_label}
                                            </span>
                                            {src.source_type && (
                                              <span className="rounded-full bg-[#F3EEE6] px-2 py-0.5 font-mono text-[9px] uppercase text-[#6B645C]">
                                                {src.source_type}
                                              </span>
                                            )}
                                          </div>
                                          <p className="mt-0.5 whitespace-pre-line text-[#575049]">
                                            {src.excerpt}
                                          </p>
                                        </div>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              )}
                          </li>
                        );
                      })}
                    </ul>
                  )}

                  {/* Owner Reply & Escalation Handback Composer */}
                  <div className="border-t border-[#EFEAE2] bg-white p-4">
                    <textarea
                      rows={2}
                      aria-label="Write a personal reply to this customer"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      onKeyDown={(e) => {
                        if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                          e.preventDefault();
                          void handleOwnerReply(false);
                        }
                      }}
                      placeholder="Write a personal reply to this customer..."
                      disabled={sendingReply}
                      className="w-full rounded-2xl border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-2.5 text-xs text-[#1F1C18] placeholder-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
                    />
                    <div className="mt-2.5 flex flex-wrap items-center justify-end gap-2">
                      {selectedLead.state === "ESCALATED" && (
                        <button
                          type="button"
                          disabled={sendingReply || !replyText.trim()}
                          onClick={() => void handleOwnerReply(true)}
                          className="rounded-full bg-[#E8F3EC] px-4 py-1.5 text-xs font-semibold text-[#1B4332] hover:bg-[#D8ECDF] disabled:opacity-50"
                        >
                          {sendingReply ? "Sending..." : "Reply & Hand Back to AI"}
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={sendingReply || !replyText.trim()}
                        onClick={() => void handleOwnerReply(false)}
                        className="rounded-full bg-[#1B4332] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#143326] disabled:opacity-50"
                      >
                        {sendingReply ? "Sending..." : "Send Reply"}
                      </button>
                    </div>
                  </div>
                </>
              )}
              </motion.div>
              </AnimatePresence>
            </aside>
          </div>
          </>
          )}
          </div>
        </>
      )}
      </PageFadeIn>
    </main>
  );
}

export default function DashboardPage() {
  return (
    <Suspense fallback={<main className="p-8 text-sm text-[#6B645C]">Loading inbox...</main>}>
      <DashboardContent />
    </Suspense>
  );
}
