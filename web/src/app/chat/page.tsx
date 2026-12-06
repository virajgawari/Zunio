"use client";

import { Linkify } from "@/components/chat/Linkify";
import { AttachmentCards } from "@/components/chat/AttachmentCards";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { loginHref } from "@/lib/useSession";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  type AutomationMode,
  type LeadMessageItem,
  type LeadState,
  type Tenant,
  type WebChatAppointmentSummary,
  type WebChatSlotItem,
} from "@/lib/api";
import { formatClock, formatSlotLabel, initials } from "@/components/chat/chatUtils";
import { TypingIndicator } from "@/components/chat/TypingIndicator";

const QUICK_PROMPTS = [
  "What are your service prices and timings?",
  "I want to book an appointment",
  "Can you give me a 50% discount?",
];

function stateBadge(state: LeadState): string {
  switch (state) {
    case "BOOKED":
      return "bg-[#ECFDF5] text-[#059669] ring-1 ring-inset ring-[#A7F3D0]";
    case "ESCALATED":
      return "bg-[#FFFBEB] text-[#B45309] ring-1 ring-inset ring-[#FDE68A]";
    case "SLOT_PROPOSED":
      return "bg-[#EFF6FF] text-[#1D4ED8] ring-1 ring-inset ring-[#BFDBFE]";
    case "COLD":
      return "bg-[#F3F4F6] text-[#6B7280] ring-1 ring-inset ring-[#E5E7EB]";
    default:
      return "bg-[#F9FAFB] text-[#374151] ring-1 ring-inset ring-[#E5E7EB]";
  }
}

function formatStateLabel(state: LeadState): string {
  switch (state) {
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

function generateVisitorPhone(): string {
  const suffix = Math.floor(100000 + Math.random() * 900000);
  return `+919800${suffix}`;
}

function WebChatContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const initialTenantId = searchParams.get("tenant");

  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [selectedTenantId, setSelectedTenantId] = useState<string>("");
  const [customerName, setCustomerName] = useState<string>("Aarav Mehta");
  const [customerPhone, setCustomerPhone] = useState<string>("+919800100001");
  const [inputText, setInputText] = useState<string>("");

  const [messages, setMessages] = useState<LeadMessageItem[]>([]);
  const [leadState, setLeadState] = useState<LeadState>("NEW");
  const [preferredLanguage, setPreferredLanguage] = useState<string>("en");
  const [interestedService, setInterestedService] = useState<string | null>(null);
  const [escalationReason, setEscalationReason] = useState<string | null>(null);
  const [automationMode, setAutomationMode] = useState<AutomationMode>("draft");
  const [proposedSlots, setProposedSlots] = useState<WebChatSlotItem[]>([]);
  const [appointment, setAppointment] = useState<WebChatAppointmentSummary | null>(null);
  const [lastStatus, setLastStatus] = useState<string | null>(null);
  const [openCitationMsgId, setOpenCitationMsgId] = useState<string | null>(null);

  const [loadingTenants, setLoadingTenants] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setLoadingTenants(true);
    api
      .listTenants()
      .then((list) => {
        setTenants(list);
        if (list.length > 0) {
          const match =
            initialTenantId && list.some((t) => t.id === initialTenantId)
              ? initialTenantId
              : list[0].id;
          setSelectedTenantId(match);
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
      })
      .finally(() => setLoadingTenants(false));
  }, [initialTenantId, router]);

  const loadHistory = useCallback(async (tenantId: string, phone: string) => {
    if (!tenantId || phone.trim().length < 3) return;
    try {
      const hist = await api.getChatHistory(tenantId, phone.trim());
      setMessages(hist.messages);
      setLeadState(hist.lead_state);
      setPreferredLanguage(hist.preferred_language);
      setInterestedService(hist.interested_service);
      setEscalationReason(hist.escalation_reason);
      setAutomationMode(hist.automation_mode);
      setProposedSlots(hist.proposed_slots);
      setAppointment(hist.appointment);
      setLastStatus(null);
    } catch {
      // Ignore transient history fetch errors
    }
  }, []);

  useEffect(() => {
    if (selectedTenantId) {
      void loadHistory(selectedTenantId, customerPhone);
    }
  }, [selectedTenantId, customerPhone, loadHistory]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  const activeTenant = tenants.find((t) => t.id === selectedTenantId) ?? null;

  const handleSend = async (overrideMessage?: string) => {
    const text = (overrideMessage ?? inputText).trim();
    if (!selectedTenantId || !text || sending) return;

    setSending(true);
    setError(null);
    if (!overrideMessage) setInputText("");

    const optimisticId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        direction: "inbound",
        content: text,
        agent_name: null,
        critic_verdict: null,
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const res = await api.sendChatMessage(selectedTenantId, {
        customer_phone: customerPhone.trim(),
        customer_name: customerName.trim() || undefined,
        message: text,
      });
      setMessages(res.messages);
      setLeadState(res.lead_state);
      setPreferredLanguage(res.preferred_language);
      setInterestedService(res.interested_service);
      setEscalationReason(res.escalation_reason);
      setAutomationMode(res.automation_mode);
      setProposedSlots(res.proposed_slots);
      setAppointment(res.appointment);
      setLastStatus(res.status);
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      if (!overrideMessage) setInputText(text);
      setError(err instanceof ApiError ? err.message : "Failed to send chat message.");
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void handleSend();
  };

  const handleNewCustomer = () => {
    setCustomerPhone(generateVisitorPhone());
    setMessages([]);
    setLeadState("NEW");
    setPreferredLanguage("en");
    setInterestedService(null);
    setEscalationReason(null);
    setProposedSlots([]);
    setAppointment(null);
    setLastStatus(null);
    setError(null);
  };

  return (
    <main className="mx-auto flex h-[calc(100vh-4rem)] w-full max-w-6xl flex-col px-5 py-6 sm:px-8">
      {/* Slim Warm Sub-Header */}
      <div className="mb-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-semibold text-[#1F1C18]">Test Chat</h1>
          <p className="mt-0.5 text-xs text-[#6B645C]">
            Preview how your AI receptionist replies to customers
          </p>
        </div>

        <div className="flex items-center gap-3">
          {activeTenant?.public_slug && (
            <Link
              href={`/b/${activeTenant.public_slug}`}
              target="_blank"
              className="hidden rounded-full bg-[#E8F3EC] px-3.5 py-1.5 text-xs font-semibold text-[#1B4332] hover:bg-[#D8ECDF] sm:inline-block"
            >
              Open Customer Link ↗
            </Link>
          )}
          {tenants.length > 0 && (
            <div className="flex items-center gap-2">
              <label htmlFor="chat-tenant" className="text-xs text-[#7A7268]">
                Business
              </label>
              <select
                id="chat-tenant"
                value={selectedTenantId}
                onChange={(e) => setSelectedTenantId(e.target.value)}
                className="rounded-full border border-[#E2D9CE] bg-white px-3.5 py-1.5 text-xs font-medium text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
              >
                {tenants.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.business_name}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </div>

      {activeTenant && (
        <div
          data-testid="preview-banner"
          className="mb-3 rounded-xl border border-[#F3C6B4] bg-[#FDF6F2] px-4 py-2 text-xs text-[#7A4A36]"
        >
          <strong>You are previewing as a customer.</strong> Messages you type here are sent as the
          customer and the AI answers exactly as it would on your public link.
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mx-6 mt-4 rounded-md border border-[#FECACA] bg-[#FEF2F2] px-4 py-2.5 text-sm text-[#B91C1C]"
        >
          {error}
        </div>
      )}

      {!loadingTenants && tenants.length === 0 && !error && (
        <div className="m-auto max-w-md rounded-xl border border-[#E5E7EB] bg-white p-8 text-center shadow-2xs">
          <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-lg bg-[#F3F4F6] text-sm font-semibold text-[#111827]">
            Z
          </div>
          <h2 className="mt-4 text-base font-semibold text-[#111827]">No business set up yet</h2>
          <p className="mt-1.5 text-sm text-[#6B7280]">
            Add your business profile and rate card to start answering customers in Website Chat.
          </p>
          <Link
            href="/onboarding"
            className="mt-5 inline-flex rounded-md bg-[#111827] px-4 py-2 text-sm font-medium text-white hover:bg-[#1F2937]"
          >
            Set up business &rarr;
          </Link>
        </div>
      )}

      {activeTenant && (
        <div className="card-elevated grid min-h-0 flex-1 overflow-hidden rounded-3xl lg:grid-cols-12">
          {/* Center Chat Stream */}
          <section className="flex min-h-0 flex-col bg-white lg:col-span-8 lg:border-r lg:border-[#E6DFD5]">
            {/* Chat Partner Header */}
            <div className="flex items-center justify-between border-b border-[#EFEAE2] px-6 py-3.5">
              <div className="flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-2xl bg-[#1B4332] font-display text-xs font-semibold text-white">
                  {initials(activeTenant.business_name)}
                </div>
                <div>
                  <p className="text-sm font-semibold text-[#1F1C18]">
                    {activeTenant.business_name}
                  </p>
                  <p className="flex items-center gap-1.5 text-xs text-[#6B645C]">
                    <span className="h-1.5 w-1.5 rounded-full bg-[#2D6A4F]" />
                    Online · Verified rate card answers
                  </p>
                </div>
              </div>

              <button
                type="button"
                onClick={handleNewCustomer}
                className="rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-3.5 py-1.5 text-xs font-medium text-[#3D3832] transition-colors hover:bg-[#F3EEE6]"
              >
                + New Customer
              </button>
            </div>

            {/* Messages Thread */}
            <div
              aria-label="Chat messages"
              className="flex-1 space-y-4 overflow-y-auto bg-[#FBF9F6] px-6 py-6"
            >
              {messages.length === 0 ? (
                <div className="mx-auto max-w-md py-14 text-center">
                  <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full bg-white text-sm font-semibold text-[#111827] shadow-2xs ring-1 ring-[#E5E7EB]">
                    {initials(activeTenant.business_name)}
                  </div>
                  <p className="mt-3 text-base font-semibold text-[#111827]">
                    Welcome to {activeTenant.business_name}
                  </p>
                  <p className="mt-1 text-sm text-[#6B7280]">
                    Ask about services, prices, timings, or book an appointment in English, Hindi,
                    Marathi, or Hinglish.
                  </p>
                  <div className="mt-5 flex flex-wrap justify-center gap-2">
                    {QUICK_PROMPTS.map((prompt) => (
                      <button
                        key={prompt}
                        type="button"
                        disabled={sending}
                        onClick={() => void handleSend(prompt)}
                        className="rounded-full border border-[#E5E7EB] bg-white px-3.5 py-1.5 text-xs font-medium text-[#374151] shadow-2xs transition-colors hover:border-[#111827] hover:text-[#111827] disabled:opacity-50"
                      >
                        {prompt}
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                messages.map((msg) => {
                  const isCustomer = msg.direction === "inbound";
                  const isDraft = msg.direction === "draft";
                  const citedSources = msg.cited_sources ?? [];
                  const hasCitations = !isCustomer && citedSources.length > 0;
                  const citationsOpen = openCitationMsgId === msg.id;
                  return (
                    <div
                      key={msg.id}
                      className={`flex flex-col ${isCustomer ? "items-end" : "items-start"}`}
                    >
                      <div
                        className={`max-w-[78%] rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                          isCustomer
                            ? "rounded-br-sm bg-[#1B4332] text-white shadow-2xs"
                            : isDraft
                              ? "rounded-bl-sm border border-[#F3C6B4] bg-[#FDF6F2] text-[#1F1C18]"
                              : "rounded-bl-sm border border-[#E6DFD5] bg-white text-[#1F1C18] shadow-2xs"
                        }`}
                      >
                        <p className="whitespace-pre-line"><Linkify text={msg.content} /></p>
                        <AttachmentCards attachments={msg.attachments} />
                      </div>
                      {isCustomer && (
                        <span className="mt-0.5 px-1 text-[10px] text-[#9CA3AF]">
                          {msg.id.startsWith("temp-") ? "Sending…" : formatClock(msg.created_at)}
                        </span>
                      )}
                      {!isCustomer && (
                        <div className="mt-1 flex flex-wrap items-center gap-2 px-1 text-[11px] text-[#9CA3AF]">
                          <span>{isDraft ? "Draft reply" : "Front Desk"}</span>
                          {msg.critic_verdict === "approved" && (
                            <span className="text-[#059669]">· Verified</span>
                          )}
                          {msg.critic_verdict === "rejected" && (
                            <span className="text-[#B45309]">· Escalated</span>
                          )}
                          {hasCitations && (
                            <button
                              type="button"
                              data-testid="verified-price-proof-btn"
                              aria-expanded={citationsOpen}
                              onClick={() =>
                                setOpenCitationMsgId(citationsOpen ? null : msg.id)
                              }
                              className="inline-flex items-center gap-1 rounded-full border border-[#A7F3D0] bg-[#ECFDF5] px-2 py-0.5 text-[11px] font-medium text-[#047857] transition-colors hover:bg-[#D1FAE5]"
                            >
                              <span className="h-1.5 w-1.5 rounded-full bg-[#10B981]" />
                              Verified from Rate Card ({citedSources.length})
                            </button>
                          )}
                        </div>
                      )}
                      {hasCitations && citationsOpen && (
                        <div
                          data-testid="verified-price-proof-drawer"
                          className="mt-1.5 max-w-[78%] space-y-2 rounded-lg border border-[#D1FAE5] bg-white p-3 text-xs text-[#374151] shadow-2xs"
                        >
                          <p className="text-[10px] font-semibold uppercase tracking-wide text-[#059669]">
                            Verified Rate-Card Source
                          </p>
                          {citedSources.map((src) => (
                            <div
                              key={src.chunk_id}
                              className="rounded-md border border-[#F3F4F6] bg-[#F9FAFB] p-2"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <p className="font-semibold text-[#111827]">{src.source_label}</p>
                                {src.source_type && (
                                  <span className="rounded bg-[#E5E7EB] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#4B5563]">
                                    {src.source_type}
                                  </span>
                                )}
                              </div>
                              <p className="mt-1 whitespace-pre-line text-[#4B5563]">{src.excerpt}</p>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })
              )}

              {/* Inline Slot Picker when slots are proposed */}
              {proposedSlots.length > 0 && leadState === "SLOT_PROPOSED" && (
                <div className="max-w-md rounded-xl border border-[#BFDBFE] bg-[#EFF6FF]/60 p-4">
                  <p className="text-xs font-semibold text-[#1D4ED8]">Available Appointment Slots</p>
                  <p className="mt-0.5 text-xs text-[#3B82F6]">
                    Tap a time below to confirm your booking:
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {proposedSlots.map((slot) => (
                      <button
                        key={slot.start_iso}
                        type="button"
                        disabled={sending}
                        onClick={() =>
                          void handleSend(`Please book the ${formatSlotLabel(slot)} slot`)
                        }
                        className="rounded-md border border-[#93C5FD] bg-white px-3 py-1.5 font-mono text-xs font-medium text-[#1E3A8A] transition-colors hover:bg-[#1D4ED8] hover:text-white disabled:opacity-50"
                      >
                        {formatSlotLabel(slot)}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {sending && <TypingIndicator />}

              <div ref={bottomRef} />
            </div>

            {leadState === "ESCALATED" && (
              <div className="border-t border-[#FDE68A] bg-[#FFFBEB] px-6 py-2.5 text-xs text-[#92400E]">
                <span className="font-semibold">AI Paused — Needs Owner Reply:</span>{" "}
                {escalationReason || "Handed off to the business owner."} Automatic replies are
                paused so you can reply personally from Customer Inbox.
              </div>
            )}

            {lastStatus === "skipped_paused" && (
              <div className="border-t border-[#E5E7EB] bg-[#F9FAFB] px-6 py-2 text-xs text-[#6B7280]">
                Message logged without automated reply because this lead is escalated.
              </div>
            )}

            {/* Composer */}
            <form
              onSubmit={handleSubmit}
              className="flex items-center gap-2.5 border-t border-[#E6DFD5] bg-white px-5 py-3.5"
            >
              <input
                type="text"
                aria-label="Chat message"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                disabled={sending}
                placeholder="Write a message..."
                className="flex-1 rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-4 py-2.5 text-sm text-[#1F1C18] placeholder:text-[#9A9186] focus:border-[#1B4332] focus:bg-white focus:outline-none disabled:opacity-60"
              />
              <button
                type="submit"
                disabled={sending || !inputText.trim()}
                className="rounded-full bg-[#1B4332] px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-[#143326] disabled:opacity-40"
              >
                {sending ? "Sending..." : "Send"}
              </button>
            </form>
          </section>

          {/* Right Context Rail */}
          <aside className="overflow-y-auto bg-[#F6F3EE] p-5 lg:col-span-4">
            <div className="space-y-4">
              {/* Visitor Details */}
              <div className="card-elevated rounded-2xl p-5">
                <div className="flex items-center justify-between">
                  <h2 className="text-xs font-semibold text-[#111827]">Test Customer</h2>
                  <span
                    data-testid="chat-lead-state"
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${stateBadge(leadState)}`}
                  >
                    {formatStateLabel(leadState)}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-[#6B7280]">
                  Chat on the left to test how your AI handles price questions and bookings.
                </p>

                <div className="mt-3 space-y-2.5">
                  <label className="block">
                    <span className="text-[11px] font-medium text-[#6B7280]">Customer Name</span>
                    <input
                      aria-label="Visitor name"
                      value={customerName}
                      onChange={(e) => setCustomerName(e.target.value)}
                      className="mt-1 w-full rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-1.5 text-xs text-[#111827] focus:border-[#111827] focus:bg-white focus:outline-none"
                    />
                  </label>
                  <label className="block">
                    <span className="text-[11px] font-medium text-[#6B7280]">Phone Number</span>
                    <input
                      aria-label="Visitor phone or session ID"
                      value={customerPhone}
                      onChange={(e) => setCustomerPhone(e.target.value)}
                      className="mt-1 w-full rounded-md border border-[#E5E7EB] bg-[#F9FAFB] px-2.5 py-1.5 font-mono text-xs text-[#111827] focus:border-[#111827] focus:bg-white focus:outline-none"
                    />
                  </label>
                </div>

                <dl className="mt-4 space-y-2 border-t border-[#F3F4F6] pt-3 text-xs">
                  <div className="flex justify-between">
                    <dt className="text-[#6B7280]">Language</dt>
                    <dd className="uppercase text-[#111827]">{preferredLanguage}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[#6B7280]">Service Asked</dt>
                    <dd className="font-medium text-[#111827]">{interestedService || "—"}</dd>
                  </div>
                  <div className="flex justify-between">
                    <dt className="text-[#6B7280]">Reply Mode</dt>
                    <dd className="text-[#111827]">
                      {automationMode === "autopilot" ? "Auto-Pilot" : "Draft Mode"}
                    </dd>
                  </div>
                </dl>

                <div className="mt-4 border-t border-[#F3F4F6] pt-3">
                  <Link
                    href={`/dashboard?tenant=${activeTenant.id}`}
                    className="text-xs font-medium text-[#111827] hover:underline"
                  >
                    View in Customer Inbox &rarr;
                  </Link>
                </div>
              </div>

              {/* Confirmed Appointment Card */}
              {appointment && (
                <div className="rounded-lg border border-[#A7F3D0] bg-[#ECFDF5] p-4">
                  <p className="text-xs font-semibold text-[#059669]">Confirmed Appointment</p>
                  <p className="mt-1.5 text-sm font-semibold text-[#111827]">
                    {appointment.service_name}
                  </p>
                  <p className="mt-1 font-mono text-xs text-[#047857]">
                    {formatSlotLabel({
                      start_iso: appointment.start_time,
                      end_iso: appointment.end_time,
                    })}
                  </p>
                  {appointment.quoted_price !== null && (
                    <p className="mt-1 text-xs text-[#065F46]">
                      {appointment.currency} {appointment.quoted_price}
                    </p>
                  )}
                  <p className="mt-2 text-[11px] text-[#047857]/80">
                    Appointment saved to your schedule.
                  </p>
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
    </main>
  );
}

export default function WebChatPage() {
  return (
    <Suspense
      fallback={
        <main className="p-8 text-sm text-[#6B7280]">Loading website chat...</main>
      }
    >
      <WebChatContent />
    </Suspense>
  );
}
