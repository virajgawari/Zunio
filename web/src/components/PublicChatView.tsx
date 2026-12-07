"use client";

import { safeUrl } from "@/lib/safeUrl";
import { Linkify } from "@/components/chat/Linkify";
import { AttachmentCards } from "@/components/chat/AttachmentCards";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  type LeadState,
  type PublicBusinessProfile,
  type PublicChatMessageItem,
  type WebChatAppointmentSummary,
  type WebChatSlotItem,
} from "@/lib/api";
import { formatClock, formatSlotLabel, initials } from "@/components/chat/chatUtils";
import { TypingIndicator } from "@/components/chat/TypingIndicator";
import { usePolling } from "@/components/chat/usePolling";

function starterPrompts(b: {
  booking_enabled?: boolean;
  products_enabled?: boolean;
  location?: unknown;
}): string[] {
  const out: string[] = [];
  out.push(b.products_enabled ? "What products do you have?" : "What are your services and prices?");
  if (b.booking_enabled !== false) out.push("I want to book an appointment");
  out.push("What are your working hours?");
  if (b.location) out.push("Where are you located?");
  return out;
}

/** Mirrors backend app/core/phone.normalize_phone closely enough for instant feedback. */
export function isValidMobile(raw: string): boolean {
  let s = raw.trim().replace(/[\s\-().]/g, "");
  if (!s) return false;
  if (s.startsWith("00")) s = `+${s.slice(2)}`;
  if (s.startsWith("+")) return /^\+\d{8,15}$/.test(s);
  if (!/^\d+$/.test(s)) return false;
  s = s.replace(/^0+/, "");
  return /^[6-9]\d{9}$/.test(s) || /^91[6-9]\d{9}$/.test(s);
}

export function PublicChatView({
  slug,
  embedded = false,
}: {
  slug: string;
  embedded?: boolean;
}) {
  const [business, setBusiness] = useState<PublicBusinessProfile | null>(null);
  const [visitorToken, setVisitorToken] = useState<string>("");
  const [customerName, setCustomerName] = useState<string>("");
  const [phoneInput, setPhoneInput] = useState<string>("");
  const [contactPhone, setContactPhone] = useState<string | null>(null);
  const [needsContact, setNeedsContact] = useState(false);
  const [ownerNotified, setOwnerNotified] = useState(false);
  const [inputText, setInputText] = useState<string>("");
  const [messages, setMessages] = useState<PublicChatMessageItem[]>([]);
  const [leadState, setLeadState] = useState<LeadState>("NEW");
  const [proposedSlots, setProposedSlots] = useState<WebChatSlotItem[]>([]);
  const [appointment, setAppointment] = useState<WebChatAppointmentSummary | null>(null);
  const [openCitationMsgId, setOpenCitationMsgId] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);

  const bootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const profile = await api.getPublicBusiness(slug);
      setBusiness(profile);

      const storageKey = `zeroleak_visitor_token_${slug}`;
      let savedToken: string | undefined;
      try {
        savedToken = window.sessionStorage.getItem(storageKey) ?? undefined;
      } catch {
        // Ignore storage restrictions inside sandboxed iframes
      }

      const session = await api.createPublicVisitorSession(slug, savedToken);
      setVisitorToken(session.visitor_token);
      try {
        window.sessionStorage.setItem(storageKey, session.visitor_token);
      } catch {
        // Ignore
      }

      const history = await api.getPublicChatHistory(slug, session.visitor_token);
      setMessages(history.messages);
      setLeadState(history.lead_state);
      setProposedSlots(history.proposed_slots);
      setAppointment(history.appointment);
      if (history.customer_name) {
        setCustomerName(history.customer_name);
      }
      setContactPhone(history.contact_phone);
      if (history.contact_phone) {
        setPhoneInput(history.contact_phone);
      }
      setOwnerNotified(history.owner_notified);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to load this booking assistant right now."
      );
    } finally {
      setLoading(false);
    }
  }, [slug]);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  // Pick up owner replies while the widget is open (paused when the tab is hidden).
  usePolling(
    async () => {
      if (!visitorToken || sending) return;
      try {
        const h = await api.getPublicChatHistory(slug, visitorToken);
        setMessages((prev) =>
          prev.some((m) => m.id.startsWith("temp-")) ? prev : h.messages
        );
        setLeadState(h.lead_state);
        setProposedSlots(h.proposed_slots);
        setAppointment(h.appointment);
        setOwnerNotified(h.owner_notified);
        setContactPhone(h.contact_phone);
      } catch {
        // transient; next tick retries
      }
    },
    5000,
    !!visitorToken
  );

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending]);

  const handleSend = async (overrideMessage?: string) => {
    const text = (overrideMessage ?? inputText).trim();
    if (!text || !visitorToken || sending) return;

    setSending(true);
    setError(null);
    if (!overrideMessage) {
      setInputText("");
    }

    const optimisticId = `temp-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        direction: "inbound",
        sender: "customer",
        content: text,
        cited_sources: [],
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const res = await api.sendPublicChatMessage(slug, visitorToken, {
        message: text,
        customer_name: customerName.trim() || undefined,
        customer_phone: phoneInput.trim() || undefined,
      });
      setMessages(res.messages);
      setLeadState(res.lead_state);
      setProposedSlots(res.proposed_slots);
      setAppointment(res.appointment);
      setContactPhone(res.contact_phone);
      setNeedsContact(res.needs_contact);
      setOwnerNotified(res.owner_notified);
      if (res.customer_name) {
        setCustomerName(res.customer_name);
      }
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      if (!overrideMessage) setInputText(text);
      setError(
        err instanceof ApiError
          ? err.message
          : "Could not send message. Please try again."
      );
    } finally {
      setSending(false);
    }
  };

  const nameValid = customerName.trim().length > 0;
  const phoneTyped = phoneInput.trim().length > 0;
  const phoneValid = isValidMobile(phoneInput);
  const contactReady = nameValid && phoneValid;
  const showSlots = proposedSlots.length > 0 && leadState === "SLOT_PROPOSED";
  const showContactForm = showSlots && (needsContact || !contactPhone || !nameValid);

  const handleCloseEmbed = () => {
    if (typeof window !== "undefined" && window.parent !== window) {
      window.parent.postMessage({ type: "zeroleak:close", slug }, "*");
    }
  };

  if (loading) {
    return (
      <div
        role="status"
        className={`flex items-center justify-center bg-[#F6F3EE] text-sm text-[#6B645C] ${
          embedded ? "h-dvh" : "min-h-dvh"
        }`}
      >
        Loading assistant…
      </div>
    );
  }

  if (!business) {
    return (
      <div
        className={`flex items-center justify-center bg-[#F6F3EE] p-6 ${
          embedded ? "h-dvh" : "min-h-dvh"
        }`}
      >
        <div className="w-full max-w-md rounded-2xl border border-[#E6DFD5] bg-white p-6 text-center shadow-2xs">
          <h1 className="text-base font-semibold text-[#1F1C18]">Booking page unavailable</h1>
          <p className="mt-1.5 text-xs text-[#6B645C]">
            {error ?? "We couldn’t find a business matching this link."}
          </p>
          <button
            type="button"
            onClick={() => void bootstrap()}
            className="mt-4 inline-flex min-h-10 items-center justify-center rounded-full bg-[#1B4332] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#143326]"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div
      className={
        embedded
          ? "flex h-dvh flex-col bg-white"
          : "flex h-dvh flex-col items-center justify-center overflow-hidden bg-[#F6F3EE] px-3 py-4 sm:px-6 sm:py-8"
      }
    >
      <div
        className={
          embedded
            ? "flex h-full w-full flex-col bg-white"
            : "card-elevated flex h-full max-h-[760px] w-full max-w-xl flex-col overflow-hidden rounded-3xl bg-white"
        }
      >
        {/* Header */}
        <header className="flex items-center justify-between gap-2 border-b border-[#EFEAE2] bg-white px-4 py-3 sm:px-5 sm:py-4">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl bg-[#1B4332] font-display text-xs font-semibold text-white">
              {initials(business.business_name)}
            </div>
            <div className="min-w-0">
              <h1 className="font-display truncate text-base font-semibold text-[#1F1C18]">
                {business.business_name}
              </h1>
              <p className="flex items-center gap-1.5 truncate text-xs text-[#6B645C]">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#2D6A4F]" />
                <span className="truncate capitalize">
                  {business.business_category} ·{" "}
                  {business.booking_enabled === false ? "Instant answers & prices" : "Instant prices & booking"}
                </span>
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            {safeUrl(business.website_url) && (
              <a
                href={safeUrl(business.website_url)!}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="inline-flex min-h-9 items-center px-2 text-xs text-[#1B4332] underline underline-offset-2"
              >
                Website
              </a>
            )}
            {embedded && (
              <button
                type="button"
                onClick={handleCloseEmbed}
                aria-label="Close chat"
                className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-[#6B645C] transition-colors hover:bg-[#EFEAE2] hover:text-[#1F1C18]"
              >
                <svg className="h-4 w-4" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.8">
                  <path d="M5 5l10 10M15 5L5 15" strokeLinecap="round" />
                </svg>
              </button>
            )}
          </div>
        </header>

        {/* Confirmed Appointment Banner */}
        {appointment && (
          <div className="border-b border-[#A7F3D0] bg-[#ECFDF5] px-4 py-2.5 text-xs text-[#065F46]">
            <p className="font-semibold">
              Appointment Confirmed — {appointment.service_name}
            </p>
            <p className="mt-0.5">
              {formatSlotLabel(
                {
                  start_iso: appointment.start_time,
                  end_iso: appointment.end_time,
                },
                business.timezone,
              )}
              {appointment.quoted_price != null
                ? ` · ${appointment.currency} ${appointment.quoted_price}`
                : ""}
            </p>
            {contactPhone && (
              <p className="mt-0.5" data-testid="appointment-contact-phone">
                We&apos;ll reach you on {contactPhone}
              </p>
            )}
          </div>
        )}

        {/* Escalation Banner */}
        {leadState === "ESCALATED" && (
          <div
            data-testid="escalation-banner"
            className="border-b border-[#FDE68A] bg-[#FFFBEB] px-4 py-2.5 text-xs text-[#92400E]"
          >
            {ownerNotified
              ? `A team member at ${business.business_name} has been notified and will contact you shortly`
              : `A team member at ${business.business_name} will contact you shortly`}
            {contactPhone ? ` on ${contactPhone}.` : "."}
          </div>
        )}

        {/* Messages */}
        <div className="flex-1 space-y-3 overflow-y-auto bg-[#EFE9DF] px-5 py-5">
          {/* Welcome bubble */}
          <div className="flex justify-start">
            <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-[#E6DFD5] bg-white px-4 py-3 text-[13px] leading-relaxed text-[#1F1C18] shadow-2xs">
              {business.welcome_message}
            </div>
          </div>

          {messages.map((msg) => {
            const isCustomer = msg.direction === "inbound";
            const hasCitations = !isCustomer && msg.cited_sources && msg.cited_sources.length > 0;
            const citationsOpen = openCitationMsgId === msg.id;

            return (
              <div
                key={msg.id}
                className={`flex flex-col ${isCustomer ? "items-end" : "items-start"}`}
              >
                {msg.sender === "owner" && (
                  <span className="mb-0.5 px-1 text-[10px] font-semibold text-[var(--brand-clay)]">
                    Team member · {business.business_name}
                  </span>
                )}
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap ${
                    isCustomer
                      ? "rounded-br-sm bg-[var(--brand-forest)] text-white shadow-2xs"
                      : msg.sender === "owner"
                        ? "rounded-bl-sm border border-[#F3C6B4] bg-[#FDF6F2] text-[var(--ink-primary)] shadow-2xs"
                        : "rounded-bl-sm border border-[var(--border-warm)] bg-white text-[var(--ink-primary)] shadow-2xs"
                  }`}
                >
                  <Linkify text={msg.content} />
                  <AttachmentCards attachments={msg.attachments} />
                </div>
                <span className="mt-0.5 px-1 text-[10px] text-[#6B645C]">
                  {msg.id.startsWith("temp-") ? "Sending…" : formatClock(msg.created_at, business.timezone)}
                  {!isCustomer && msg.sender === "ai" ? " · Assistant" : ""}
                </span>

                {hasCitations && (
                  <div className="mt-1 max-w-[85%]">
                    <button
                      type="button"
                      data-testid="verified-price-proof-btn"
                      aria-expanded={citationsOpen}
                      onClick={() =>
                        setOpenCitationMsgId(citationsOpen ? null : msg.id)
                      }
                      className="inline-flex items-center gap-1.5 rounded-full border border-[#A7F3D0] bg-[#ECFDF5] px-2.5 py-0.5 text-[11px] font-medium text-[#047857] transition-colors hover:bg-[#D1FAE5]"
                    >
                      <svg
                        className="h-3 w-3 shrink-0"
                        viewBox="0 0 16 16"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="1.8"
                        aria-hidden="true"
                      >
                        <path
                          d="M8 1.5l5 2v4c0 3.2-2.1 5.6-5 6.8-2.9-1.2-5-3.6-5-6.8v-4l5-2z"
                          strokeLinejoin="round"
                        />
                        <path d="M5.7 8.1l1.5 1.5 3.1-3.2" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                      <span>Verified from price list ({msg.cited_sources.length})</span>
                      <span className="text-[10px] opacity-75">{citationsOpen ? "▲" : "▼"}</span>
                    </button>

                    {citationsOpen && (
                      <div
                        ref={(el) => {
                          if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
                        }}
                        data-testid="verified-price-proof-drawer"
                        className="mt-1.5 space-y-2 rounded-lg border border-[#D1FAE5] bg-white p-2.5 text-[11px] text-[#3D3832] shadow-2xs"
                      >
                        <p className="text-[10px] font-semibold uppercase tracking-wide text-[#059669]">
                          Price list source
                        </p>
                        {msg.cited_sources.map((src) => (
                          <div
                            key={src.chunk_id}
                            className="rounded-xl border border-[#EFEAE2] bg-[#FAF8F5] p-2"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <p className="font-semibold text-[#1F1C18]">{src.source_label}</p>
                              {src.source_type && (
                                <span className="rounded bg-[#EFEAE2] px-1.5 py-0.5 font-mono text-[9px] uppercase text-[#6B645C]">
                                  {src.source_type}
                                </span>
                              )}
                            </div>
                            <p className="mt-1 whitespace-pre-line text-[#6B645C]">{src.excerpt}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {sending && (
            <TypingIndicator label="Checking…" />
          )}

          <div ref={bottomRef} />
        </div>

        {/* Clickable Proposed Slots */}
        {showSlots && (
          <div
            className={`border-t border-[#E6DFD5] bg-white px-4 py-2.5 ${
              embedded ? "max-h-[40%] overflow-y-auto" : ""
            }`}
          >
            {showContactForm && (
              <div data-testid="contact-form" className="mb-2.5 space-y-1.5">
                <p className="text-[11px] font-medium text-[#6B645C]">
                  Your name and mobile number, so {business.business_name} can reach you:
                </p>
                <div className="flex gap-1.5">
                  <input
                    type="text"
                    aria-label="Your name"
                    data-testid="contact-name"
                    value={customerName}
                    onChange={(e) => setCustomerName(e.target.value)}
                    placeholder="Your name"
                    autoComplete="name"
                    maxLength={120}
                    className="min-w-0 flex-1 rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-2.5 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
                  />
                  <input
                    type="tel"
                    aria-label="Mobile number"
                    data-testid="contact-phone"
                    value={phoneInput}
                    onChange={(e) => setPhoneInput(e.target.value)}
                    placeholder="Mobile number"
                    autoComplete="tel"
                    inputMode="tel"
                    maxLength={32}
                    aria-invalid={phoneTyped && !phoneValid}
                    className={`min-w-0 flex-1 rounded-xl border bg-[#FCFBF9] px-2.5 py-2 text-xs text-[#1F1C18] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30 ${
                      phoneTyped && !phoneValid
                        ? "border-[#FCA5A5] focus:border-[#B91C1C]"
                        : "border-[#E2D9CE] focus:border-[#1B4332]"
                    }`}
                  />
                </div>
                {phoneTyped && !phoneValid && (
                  <p className="text-[11px] text-[#B91C1C]">Enter a valid mobile number.</p>
                )}
                {!nameValid && phoneTyped && (
                  <p className="text-[11px] text-[#B91C1C]">Enter your name to confirm a slot.</p>
                )}
              </div>
            )}
            <p className="mb-1.5 text-[11px] font-medium text-[#6B645C]">
              {contactReady ? "Tap a slot to confirm:" : "Add your name and mobile number to pick a slot."}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {proposedSlots.map((slot, idx) => (
                <button
                  key={`${slot.start_iso}-${idx}`}
                  type="button"
                  disabled={sending || !contactReady}
                  onClick={() =>
                    void handleSend(
                      `Please book option ${idx + 1}: ${formatSlotLabel(slot, business.timezone)}`,
                    )
                  }
                  className="min-h-9 rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-1.5 text-xs font-medium text-[#1F1C18] transition-colors hover:border-[#1B4332] hover:bg-[#1B4332] hover:text-white disabled:opacity-50"
                >
                  {formatSlotLabel(slot, business.timezone)}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Starter Prompts (shown before first message) */}
        {messages.length === 0 && (
          <div className="flex flex-wrap gap-1.5 border-t border-[#EFEAE2] bg-white px-4 py-2.5">
            {starterPrompts(business).map((prompt) => (
              <button
                key={prompt}
                type="button"
                disabled={sending}
                onClick={() => void handleSend(prompt)}
                className="rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-1 text-xs text-[#3D3832] transition-colors hover:border-[#1B4332] hover:bg-[#E8F3EC] hover:text-[#1B4332]"
              >
                {prompt}
              </button>
            ))}
          </div>
        )}

        {/* Error Strip */}
        {error && (
          <div role="alert" className="border-t border-[#F5C2B4] bg-[#FDF2EE] px-4 py-2 text-xs text-[#9A3412]">
            {error}
          </div>
        )}

        {/* Composer */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleSend();
          }}
          className="border-t border-[#EFEAE2] bg-white p-3.5"
        >
          <div className="flex items-center gap-2">
            <input
              type="text"
              aria-label="Message"
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder={business.booking_enabled === false ? "Ask a price, product, or timing…" : "Ask a price, timing, or book a slot…"}
              disabled={sending}
              className="flex-1 rounded-full border border-[#E2D9CE] bg-[#FCFBF9] px-4 py-2.5 text-[13px] text-[#1F1C18] placeholder-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            />
            <button
              type="submit"
              disabled={sending || !inputText.trim()}
              className="rounded-full bg-[#1B4332] px-5 py-2.5 text-[13px] font-semibold text-white transition-colors hover:bg-[#143326] disabled:cursor-not-allowed disabled:opacity-50"
            >
              Send
            </button>
          </div>
          <p className="mt-1.5 text-center text-[10px] text-[#6B645C]">
            Powered by ZeroLeak · Verified Price &amp; Booking Assistant
          </p>
          {/clinic|dental|dentist|doctor|medical|health|hospital|physio|derma|ayurveda|homeopath|therap/i.test(
            business.business_category || "",
          ) && (
            <p className="mt-0.5 text-center text-[10px] text-[#7A7268]">
              AI assistant for prices &amp; appointments only — not medical advice.
            </p>
          )}
        </form>
      </div>
    </div>
  );
}
