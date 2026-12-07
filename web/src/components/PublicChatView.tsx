"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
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
  type PublicChatTokenSummary,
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

const TOKEN_REDIRECT_RE =
  /\b(my\s+token|token\s*(number|no\.?|status|id|#)|where\s+is\s+(my\s+)?token|what(?:'s|\s+is)\s+(my\s+)?token|show\s+(me\s+)?(my\s+)?token|check\s+(my\s+)?token|see\s+(my\s+)?token|view\s+(my\s+)?token|get\s+(a\s+|my\s+)?token|want\s+(a\s+|my\s+)?token|need\s+(a\s+|my\s+)?token|book\s+(a\s+)?token|request\s+(a\s+)?token)\b/i;

export function isTokenRedirectQuery(text: string): boolean {
  return TOKEN_REDIRECT_RE.test(text.trim());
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
  initialMode,
}: {
  slug: string;
  embedded?: boolean;
  initialMode?: "choose" | "chat";
}) {
  const router = useRouter();
  const [entryMode, setEntryMode] = useState<"choose" | "chat">(
    embedded || initialMode === "chat" ? "chat" : "choose"
  );
  const [business, setBusiness] = useState<PublicBusinessProfile | null>(null);
  const [visitorToken, setVisitorToken] = useState<string>("");
  const [customerName, setCustomerName] = useState<string>("");
  const [phoneInput, setPhoneInput] = useState<string>("");
  const [contactPhone, setContactPhone] = useState<string | null>(null);
  const [visitReason, setVisitReason] = useState<string>("");
  const [selectedSlotIdx, setSelectedSlotIdx] = useState<number>(0);
  const [ownerNotified, setOwnerNotified] = useState(false);
  const [inputText, setInputText] = useState<string>("");
  const [messages, setMessages] = useState<PublicChatMessageItem[]>([]);
  const [leadState, setLeadState] = useState<LeadState>("NEW");
  const [proposedSlots, setProposedSlots] = useState<WebChatSlotItem[]>([]);
  const [interestedService, setInterestedService] = useState<string | null>(null);
  const [appointment, setAppointment] = useState<WebChatAppointmentSummary | null>(null);
  const [queueToken, setQueueToken] = useState<PublicChatTokenSummary | null>(null);
  const [openCitationMsgId, setOpenCitationMsgId] = useState<string | null>(null);

  const [stagedImage, setStagedImage] = useState<File | null>(null);
  const [stagedPreviewUrl, setStagedPreviewUrl] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const persistQueuePhone = useCallback(
    (phone: string | null | undefined) => {
      const cleaned = (phone ?? "").trim();
      if (!cleaned) return;
      try {
        window.localStorage.setItem(`zl_queue_phone_${slug}`, cleaned);
      } catch {
        // Ignore storage restrictions inside sandboxed iframes
      }
    },
    [slug]
  );

  const clearStagedImage = useCallback(() => {
    setStagedImage(null);
    setStagedPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return null;
    });
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }, []);

  useEffect(() => {
    return () => {
      if (stagedPreviewUrl) URL.revokeObjectURL(stagedPreviewUrl);
    };
  }, [stagedPreviewUrl]);

  const bootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const profile = await api.getPublicBusiness(slug);
      setBusiness(profile);

      const storageKey = `zeroleak_visitor_token_${slug}`;
      let savedToken: string | undefined;
      try {
        savedToken =
          window.localStorage.getItem(storageKey) ??
          window.sessionStorage.getItem(storageKey) ??
          undefined;
      } catch {
        // Ignore storage restrictions inside sandboxed iframes
      }

      const session = await api.createPublicVisitorSession(slug, savedToken);
      setVisitorToken(session.visitor_token);
      try {
        window.localStorage.setItem(storageKey, session.visitor_token);
      } catch {
        try {
          window.sessionStorage.setItem(storageKey, session.visitor_token);
        } catch {
          // Ignore
        }
      }

      const history = await api.getPublicChatHistory(slug, session.visitor_token);
      setMessages(history.messages);
      setLeadState(history.lead_state);
      setProposedSlots(history.proposed_slots);
      setInterestedService(history.interested_service);
      setAppointment(history.appointment);
      setQueueToken(history.queue_token ?? null);
      if (history.customer_name) {
        setCustomerName(history.customer_name);
      }
      setContactPhone(history.contact_phone);
      if (history.contact_phone) {
        setPhoneInput(history.contact_phone);
        persistQueuePhone(history.contact_phone);
      }
      setOwnerNotified(history.owner_notified);
      if (
        embedded ||
        initialMode === "chat" ||
        profile.booking_enabled === false ||
        history.messages.length > 0 ||
        history.queue_token ||
        history.appointment
      ) {
        setEntryMode("chat");
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Unable to load this booking assistant right now."
      );
    } finally {
      setLoading(false);
    }
  }, [slug, embedded, initialMode]);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  // Keep live token status & owner replies updated while chat is open.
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
        setInterestedService(h.interested_service);
        setAppointment(h.appointment);
        setQueueToken(h.queue_token ?? null);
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
  }, [messages, sending, proposedSlots.length, queueToken?.status, queueToken?.token_number]);

  useEffect(() => {
    setSelectedSlotIdx(0);
  }, [proposedSlots.length]);

  const handleImagePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
      setError("Please choose a JPG, PNG, or WebP image.");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("Image is too large (max 5 MB).");
      return;
    }
    setError(null);
    setStagedPreviewUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev);
      return URL.createObjectURL(file);
    });
    setStagedImage(file);
  };

  const handleSend = async (overrideMessage?: string) => {
    const text = (overrideMessage ?? inputText).trim();
    const imageToSend = overrideMessage ? null : stagedImage;
    if ((!text && !imageToSend) || !visitorToken || sending) return;

    if (!imageToSend && !embedded && business?.booking_enabled !== false && isTokenRedirectQuery(text)) {
      persistQueuePhone(contactPhone || phoneInput.trim());
      if (!overrideMessage) {
        setInputText("");
      }
      router.push(`/q/${encodeURIComponent(slug)}`);
      return;
    }

    setSending(true);
    setError(null);
    if (!overrideMessage) {
      setInputText("");
    }

    const optimisticId = `temp-${Date.now()}`;
    const optimisticLabel = imageToSend
      ? text
        ? `${text}\n[Attached image: ${imageToSend.name}]`
        : `[Attached image: ${imageToSend.name}]`
      : text;

    setMessages((prev) => [
      ...prev,
      {
        id: optimisticId,
        direction: "inbound",
        sender: "customer",
        content: optimisticLabel,
        cited_sources: [],
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const res = imageToSend
        ? await api.sendPublicChatImage(slug, visitorToken, {
            file: imageToSend,
            message: text || undefined,
            customer_name: customerName.trim() || undefined,
            customer_phone: phoneInput.trim() || undefined,
          })
        : await api.sendPublicChatMessage(slug, visitorToken, {
            message: text,
            customer_name: customerName.trim() || undefined,
            customer_phone: phoneInput.trim() || undefined,
          });

      if (imageToSend) clearStagedImage();
      setMessages(res.messages);
      setLeadState(res.lead_state);
      setProposedSlots(res.proposed_slots);
      setInterestedService(res.interested_service);
      setAppointment(res.appointment);
      setQueueToken(res.queue_token ?? null);
      setContactPhone(res.contact_phone);
      if (res.queue_token && res.contact_phone) {
        persistQueuePhone(res.contact_phone);
      }
      setOwnerNotified(res.owner_notified);
      if (res.customer_name) {
        setCustomerName(res.customer_name);
      }
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== optimisticId));
      if (!overrideMessage && text) setInputText(text);
      setError(
        err instanceof ApiError
          ? err.message
          : "Could not send message. Please try again."
      );
    } finally {
      setSending(false);
    }
  };

  const handleBookToken = async (e: React.FormEvent) => {
    e.preventDefault();
    const chosenSlot = proposedSlots[selectedSlotIdx];
    if (!chosenSlot || !visitorToken || sending || !contactReady) return;

    setSending(true);
    setError(null);
    try {
      const res = await api.bookPublicToken(slug, visitorToken, {
        slot_start_iso: chosenSlot.start_iso,
        slot_end_iso: chosenSlot.end_iso,
        customer_name: customerName.trim(),
        customer_phone: phoneInput.trim(),
        reason: visitReason.trim() || undefined,
        service_name: interestedService || undefined,
      });
      setMessages(res.messages);
      setLeadState(res.lead_state);
      setProposedSlots(res.proposed_slots);
      setAppointment(res.appointment);
      setQueueToken(res.queue_token ?? null);
      setContactPhone(res.contact_phone);
      persistQueuePhone(res.contact_phone || phoneInput.trim());
      setVisitReason("");
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : "Could not submit your booking request. Please try again."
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

  const handleCloseEmbed = () => {
    if (typeof window !== "undefined" && window.parent !== window) {
      window.parent.postMessage({ type: "zeroleak:close", slug }, "*");
    }
  };

  if (loading) {
    return (
      <div
        role="status"
        className="flex h-dvh items-center justify-center bg-[#FAF9F6] text-sm text-[#6B645C]"
      >
        Loading assistant…
      </div>
    );
  }

  if (!business) {
    return (
      <div className="flex h-dvh items-center justify-center bg-[#FAF9F6] p-6">
        <div className="w-full max-w-md rounded-2xl border border-[#EAE5DC] bg-white p-6 text-center shadow-2xs">
          <h1 className="text-base font-semibold text-[#1F1C18]">Assistant unavailable</h1>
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

  const websiteHref = safeUrl(business.website_url);

  if (entryMode === "choose") {
    return (
      <div
        data-testid="qr-entry-chooser"
        className="flex min-h-dvh w-full items-center justify-center bg-[#FAF9F6] px-4 py-8"
      >
        <div className="w-full max-w-md rounded-3xl border border-[#EAE5DC] bg-white p-6 shadow-xs sm:p-8">
          <div className="flex flex-col items-center text-center">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#1B4332] font-display text-lg font-semibold text-white">
              {initials(business.business_name)}
            </div>
            <h1 className="mt-4 font-display text-2xl font-semibold text-[#1F1C18]">
              {business.business_name}
            </h1>
            <p className="mt-1 flex items-center gap-1.5 text-xs capitalize text-[#6B645C]">
              <span className="h-1.5 w-1.5 rounded-full bg-[#2D6A4F]" />
              {business.business_category}
            </p>
            {business.welcome_message && (
              <p className="mt-3 text-sm leading-relaxed text-[#4E4842]">
                {business.welcome_message}
              </p>
            )}
          </div>

          <div className="mt-6 space-y-3">
            <Link
              href={`/q/${encodeURIComponent(slug)}`}
              data-testid="choose-token-btn"
              className="flex w-full items-center justify-between gap-3 rounded-2xl bg-[#1B4332] px-5 py-4 text-left text-white shadow-xs transition-colors hover:bg-[#143326]"
            >
              <div>
                <p className="text-sm font-semibold">Get Appointment Token</p>
                <p className="mt-0.5 text-xs text-white/80">
                  Join the live queue or request your token now
                </p>
              </div>
              <span className="text-lg" aria-hidden="true">
                →
              </span>
            </Link>

            <button
              type="button"
              data-testid="choose-chat-btn"
              onClick={() => setEntryMode("chat")}
              className="flex w-full items-center justify-between gap-3 rounded-2xl border border-[#E2D9CE] bg-[#FAF9F6] px-5 py-4 text-left text-[#1F1C18] transition-colors hover:border-[#1B4332]/40 hover:bg-white"
            >
              <div>
                <p className="text-sm font-semibold">Chat with AI Assistant</p>
                <p className="mt-0.5 text-xs text-[#6B645C]">
                  Ask about services, prices, timings, or book a specific time
                </p>
              </div>
              <span className="text-lg text-[#1B4332]" aria-hidden="true">
                →
              </span>
            </button>
          </div>

          {websiteHref && (
            <div className="mt-5 text-center">
              <a
                href={websiteHref}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="text-xs font-medium text-[#1B4332] underline-offset-2 hover:underline"
              >
                Visit website ↗
              </a>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-dvh w-full flex-col bg-[#FAF9F6]">
      {/* Slim Full-Width Top Header */}
      <header className="shrink-0 border-b border-[#EAE5DC] bg-white">
        <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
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
                  {business.booking_enabled === false
                    ? "Instant answers & prices"
                    : "AI Assistant & Booking"}
                </span>
              </p>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {!embedded && business.booking_enabled !== false && (
              <Link
                href={`/q/${encodeURIComponent(slug)}`}
                className="inline-flex min-h-9 items-center rounded-full border border-[#1B4332]/25 bg-[#F4F8F5] px-3 text-xs font-semibold text-[#1B4332] transition-colors hover:bg-[#E7F0EA]"
              >
                Get Token
              </Link>
            )}
            {websiteHref && (
              <a
                href={websiteHref}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="inline-flex min-h-9 items-center rounded-full border border-[#E2D9CE] px-3 text-xs font-medium text-[#1B4332] transition-colors hover:bg-[#FAF8F5]"
              >
                Website ↗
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
        </div>
      </header>

      {/* Live Token / Appointment / Escalation Status Strip */}
      {queueToken && (
        <div
          data-testid="live-token-banner"
          className={`shrink-0 border-b px-4 py-2.5 text-xs ${
            queueToken.status === "called"
              ? "border-[#6EE7B7] bg-[#1B4332] text-white"
              : queueToken.status === "waiting"
                ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                : queueToken.status === "cancelled"
                  ? "border-[#F5C2B4] bg-[#FDF2EE] text-[#9A3412]"
                  : "border-[#FDE68A] bg-[#FFFBEB] text-[#92400E]"
          }`}
        >
          <div className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-2">
            {queueToken.status === "pending_approval" ? (
              <div>
                <p className="font-semibold">
                  Request Sent — Waiting for {business.business_name} to accept
                </p>
                {queueToken.notes && (
                  <p className="mt-0.5 opacity-90">{queueToken.notes}</p>
                )}
              </div>
            ) : queueToken.status === "waiting" ? (
              <div>
                <p className="font-semibold">
                  Accepted · Token #{queueToken.token_number}
                </p>
                <p className="mt-0.5">
                  {queueToken.people_ahead === 0
                    ? "You are next in line!"
                    : `${queueToken.people_ahead ?? 0} ahead · ~${queueToken.est_wait_minutes ?? 10} min wait`}
                  {queueToken.notes ? ` · ${queueToken.notes}` : ""}
                </p>
              </div>
            ) : queueToken.status === "called" ? (
              <div>
                <p className="font-semibold">
                  It&apos;s your turn! Token #{queueToken.token_number} — Please proceed to reception
                </p>
              </div>
            ) : (
              <div>
                <p className="font-semibold">
                  {queueToken.status === "cancelled"
                    ? "Booking cancelled — message below to pick another time."
                    : `Token #${queueToken.token_number ?? "—"} · ${queueToken.status}`}
                </p>
              </div>
            )}
            {!embedded && (
              <Link
                href={`/q/${encodeURIComponent(slug)}`}
                data-testid="live-token-view-link"
                className="inline-flex shrink-0 items-center rounded-full border border-current/25 bg-white/85 px-3 py-1 text-[11px] font-semibold text-[#1B4332] transition-colors hover:bg-white"
              >
                View Live Token →
              </Link>
            )}
          </div>
        </div>
      )}

      {!queueToken && appointment && (
        <div className="shrink-0 border-b border-[#A7F3D0] bg-[#ECFDF5] px-4 py-2.5 text-xs text-[#065F46]">
          <div className="mx-auto max-w-3xl">
            <p className="font-semibold">
              Appointment Confirmed — {appointment.service_name}
            </p>
            <p className="mt-0.5">
              {formatSlotLabel(
                {
                  start_iso: appointment.start_time,
                  end_iso: appointment.end_time,
                },
                business.timezone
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
        </div>
      )}

      {leadState === "ESCALATED" && (
        <div
          data-testid="escalation-banner"
          className="shrink-0 border-b border-[#FDE68A] bg-[#FFFBEB] px-4 py-2.5 text-xs text-[#92400E]"
        >
          <div className="mx-auto max-w-3xl">
            {ownerNotified
              ? `A team member at ${business.business_name} has been notified and will contact you shortly`
              : `A team member at ${business.business_name} will contact you shortly`}
            {contactPhone ? ` on ${contactPhone}.` : "."}
          </div>
        </div>
      )}

      {/* Full-Screen Centered Message Stream */}
      <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
        <div className="mx-auto max-w-3xl space-y-4">
          {/* Welcome bubble */}
          <div className="flex justify-start">
            <div className="max-w-[85%] rounded-2xl rounded-bl-sm border border-[#EAE5DC] bg-white px-4 py-3 text-[14px] leading-relaxed text-[#1F1C18] shadow-2xs">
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
                  <span className="mb-1 px-1 text-[11px] font-semibold text-[#C25934]">
                    Team member · {business.business_name}
                  </span>
                )}
                <div
                  className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-[14px] leading-relaxed whitespace-pre-wrap ${
                    isCustomer
                      ? "rounded-br-sm bg-[#1B4332] text-white shadow-2xs"
                      : msg.sender === "owner"
                        ? "rounded-bl-sm border border-[#F3C6B4] bg-[#FDF6F2] text-[#1F1C18] shadow-2xs"
                        : "rounded-bl-sm border border-[#EAE5DC] bg-white text-[#1F1C18] shadow-2xs"
                  }`}
                >
                  <Linkify text={msg.content} />
                  <AttachmentCards attachments={msg.attachments} />
                </div>
                <span className="mt-1 px-1 text-[10px] text-[#6B645C]">
                  {msg.id.startsWith("temp-")
                    ? "Sending…"
                    : formatClock(msg.created_at, business.timezone)}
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
                      <span>Verified from price list ({msg.cited_sources.length})</span>
                      <span className="text-[10px] opacity-75">{citationsOpen ? "▲" : "▼"}</span>
                    </button>

                    {citationsOpen && (
                      <div
                        ref={(el) => {
                          if (el) el.scrollIntoView({ behavior: "smooth", block: "nearest" });
                        }}
                        data-testid="verified-price-proof-drawer"
                        className="mt-1.5 space-y-2 rounded-xl border border-[#D1FAE5] bg-white p-3 text-xs text-[#3D3832] shadow-2xs"
                      >
                        <p className="text-[10px] font-semibold uppercase tracking-wide text-[#059669]">
                          Price list source
                        </p>
                        {msg.cited_sources.map((src) => (
                          <div
                            key={src.chunk_id}
                            className="rounded-xl border border-[#EFEAE2] bg-[#FAF8F5] p-2.5"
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

          {/* Inline Calendar Slot + Token Request Card */}
          {showSlots && (
            <form
              onSubmit={handleBookToken}
              data-testid="inline-booking-card"
              className="rounded-2xl border border-[#D4E2D9] bg-white p-4 shadow-sm sm:p-5"
            >
              <p className="text-xs font-semibold uppercase tracking-wider text-[#1B4332]">
                Choose a Time &amp; Request Token
              </p>
              <p className="mt-0.5 text-xs text-[#6B645C]">
                Pick an open slot from the calendar, add your details, and reception will issue your token.
              </p>

              <div className="mt-3 flex flex-wrap gap-2">
                {proposedSlots.map((slot, idx) => {
                  const selected = idx === selectedSlotIdx;
                  return (
                    <button
                      key={`${slot.start_iso}-${idx}`}
                      type="button"
                      onClick={() => setSelectedSlotIdx(idx)}
                      className={`min-h-9 rounded-xl border px-3 py-1.5 text-xs font-medium transition-colors ${
                        selected
                          ? "border-[#1B4332] bg-[#1B4332] text-white"
                          : "border-[#E2D9CE] bg-[#FCFBF9] text-[#1F1C18] hover:border-[#1B4332]"
                      }`}
                    >
                      {formatSlotLabel(slot, business.timezone)}
                    </button>
                  );
                })}
              </div>

              <div data-testid="contact-form" className="mt-3.5 grid gap-2.5 sm:grid-cols-2">
                <input
                  type="text"
                  required
                  aria-label="Your name"
                  data-testid="contact-name"
                  value={customerName}
                  onChange={(e) => setCustomerName(e.target.value)}
                  placeholder="Your full name"
                  autoComplete="name"
                  maxLength={120}
                  className="rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
                />
                <input
                  type="tel"
                  required
                  aria-label="Mobile number"
                  data-testid="contact-phone"
                  value={phoneInput}
                  onChange={(e) => setPhoneInput(e.target.value)}
                  placeholder="10-digit mobile number"
                  autoComplete="tel"
                  inputMode="tel"
                  maxLength={32}
                  aria-invalid={phoneTyped && !phoneValid}
                  className={`rounded-xl border bg-[#FCFBF9] px-3 py-2 text-xs text-[#1F1C18] focus:outline-none ${
                    phoneTyped && !phoneValid
                      ? "border-[#FCA5A5] focus:border-[#B91C1C]"
                      : "border-[#E2D9CE] focus:border-[#1B4332]"
                  }`}
                />
              </div>
              {phoneTyped && !phoneValid && (
                <p className="mt-1 text-[11px] text-[#B91C1C]">Enter a valid mobile number.</p>
              )}

              <input
                type="text"
                aria-label="Reason for visit"
                value={visitReason}
                onChange={(e) => setVisitReason(e.target.value)}
                placeholder="Reason for visit (e.g., toothache, checkup, haircut)"
                maxLength={500}
                className="mt-2.5 w-full rounded-xl border border-[#E2D9CE] bg-[#FCFBF9] px-3 py-2 text-xs text-[#1F1C18] focus:border-[#1B4332] focus:outline-none"
              />

              <button
                type="submit"
                disabled={sending || !contactReady || !proposedSlots[selectedSlotIdx]}
                className="mt-3 w-full rounded-xl bg-[#1B4332] px-4 py-2.5 text-xs font-semibold text-white transition-colors hover:bg-[#143326] disabled:cursor-not-allowed disabled:opacity-50"
              >
                {sending ? "Sending request…" : "Request Appointment & Token"}
              </button>
            </form>
          )}

          {sending && <TypingIndicator label="Thinking…" />}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Bottom Composer Dock */}
      <div className="shrink-0 border-t border-[#EAE5DC] bg-white px-4 py-3 sm:px-6">
        <div className="mx-auto max-w-3xl">
          {/* Starter Prompts */}
          {messages.length === 0 && (
            <div className="mb-2.5 flex flex-wrap gap-1.5">
              {starterPrompts(business).map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  disabled={sending}
                  onClick={() => void handleSend(prompt)}
                  className="rounded-full border border-[#E2D9CE] bg-[#FAF9F6] px-3 py-1.5 text-xs text-[#3D3832] transition-colors hover:border-[#1B4332] hover:bg-[#E8F3EC] hover:text-[#1B4332]"
                >
                  {prompt}
                </button>
              ))}
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="mb-2.5 rounded-xl border border-[#F5C2B4] bg-[#FDF2EE] px-3.5 py-2 text-xs text-[#9A3412]"
            >
              {error}
            </div>
          )}

          {/* Staged Image Preview */}
          {stagedPreviewUrl && stagedImage && (
            <div className="mb-2 flex items-center gap-2.5 rounded-xl border border-[#E2D9CE] bg-[#FAF9F6] px-3 py-2">
              <img
                src={stagedPreviewUrl}
                alt="Selected upload preview"
                className="h-10 w-10 rounded-lg object-cover"
              />
              <span className="min-w-0 flex-1 truncate text-xs text-[#3D3832]">
                {stagedImage.name}
              </span>
              <button
                type="button"
                onClick={clearStagedImage}
                aria-label="Remove image"
                className="rounded-full px-2 py-1 text-xs font-medium text-[#6B645C] hover:bg-[#EAE5DC] hover:text-[#1F1C18]"
              >
                ✕
              </button>
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
            className="flex items-center gap-2"
          >
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handleImagePick}
              className="hidden"
              aria-label="Upload image"
            />
            <button
              type="button"
              disabled={sending}
              onClick={() => fileInputRef.current?.click()}
              title="Attach image (prescription, photo, menu)"
              aria-label="Attach image"
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-[#E2D9CE] bg-[#FAF9F6] text-[#575049] transition-colors hover:border-[#1B4332] hover:text-[#1B4332] disabled:opacity-50"
            >
              <svg
                className="h-4 w-4"
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.7"
              >
                <rect x="3" y="4" width="14" height="12" rx="2" />
                <circle cx="7.5" cy="8.5" r="1.2" fill="currentColor" stroke="none" />
                <path d="M4.5 14l3.5-3.5 2.5 2.5 2-2 3 3" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            <input
              type="text"
              aria-label="Message"
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              placeholder={
                stagedImage
                  ? "Add a note about this image (optional)…"
                  : business.booking_enabled === false
                    ? "Ask a price, product, or timing…"
                    : "Ask a price, upload a photo, or book a slot…"
              }
              disabled={sending}
              className="flex-1 rounded-full border border-[#E2D9CE] bg-[#FAF9F6] px-4 py-2.5 text-[14px] text-[#1F1C18] placeholder-[#6B645C] focus:border-[#1B4332] focus:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-[#1B4332]/30"
            />
            <button
              type="submit"
              disabled={sending || (!inputText.trim() && !stagedImage)}
              className="rounded-full bg-[#1B4332] px-5 py-2.5 text-[13px] font-semibold text-white transition-colors hover:bg-[#143326] disabled:cursor-not-allowed disabled:opacity-50"
            >
              Send
            </button>
          </form>
          <p className="mt-1.5 text-center text-[10px] text-[#6B645C]">
            Powered by ZeroLeak · Verified Price &amp; Booking Assistant
            {/clinic|dental|dentist|doctor|medical|health|hospital|physio|derma|ayurveda|homeopath|therap/i.test(
              business.business_category || ""
            )
              ? " · Not medical advice"
              : ""}
          </p>
        </div>
      </div>
    </div>
  );
}
