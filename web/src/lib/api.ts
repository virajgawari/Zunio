import type { PlanTier } from "./plans";
// Empty = same origin; next.config.ts rewrites /api/* to BACKEND_URL.
export const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

export type AutomationMode = "draft" | "autopilot";
export type PlanStatus = "trial" | "active" | "past_due" | "cancelled" | "expired";
export type LeadState =
  | "NEW"
  | "QUALIFYING"
  | "SLOT_PROPOSED"
  | "BOOKED"
  | "COLD"
  | "ESCALATED";

export interface ServiceIntakeRule {
  service_keyword: string;
  question: string;
  required: boolean;
}

export interface ServiceDuration {
  service_keyword: string;
  duration_minutes: number;
}

export interface ServicesSettings {
  tenant_id: string;
  services: ServiceDuration[];
  capacity: number;
}

export interface Tenant {
  impersonated_by?: string | null;
  id: string;
  business_name: string;
  business_category: string;
  timezone: string;
  owner_name: string;
  owner_email: string;
  owner_whatsapp_phone: string;
  public_slug?: string | null;
  role?: string;
  monthly_token_cap?: number;
  waba_id: string | null;
  whatsapp_phone_id: string | null;
  whatsapp_display_phone: string | null;
  whatsapp_connected: boolean;
  gcal_calendar_id: string | null;
  gcal_connected: boolean;
  working_hours: Record<string, string[]>;
  service_intake_rules?: ServiceIntakeRule[];
  service_catalog?: ServiceDuration[];
  capacity?: number;
  automation_mode: AutomationMode;
  billing_provider: string | null;
  plan_tier: string;
  plan_status: PlanStatus;
  trial_ends_at: string | null;
  created_at: string | null;
  business_type?: BusinessType;
  booking_enabled?: boolean;
  booking_mode?: BookingMode | string;
  products_enabled?: boolean;
  location_enabled?: boolean;
  website_url?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  crawl_page_limit?: number;
  escalation_contact_name?: string | null;
  escalation_contact_phone?: string | null;
  escalation_contact_email?: string | null;
  continue_chat_on_no_context?: boolean;
  staff_role?: "owner" | "admin" | "receptionist";
  staff_user_id?: string | null;
  staff_name?: string | null;
  staff_email?: string | null;
}

export type BusinessType = "services" | "ecommerce" | "restaurant" | "retail" | "other";

export interface ChatAttachment {
  type: "product" | "link" | "location" | "token";
  title: string;
  url?: string | null;
  image_url?: string | null;
  description?: string | null;
  price?: number | null;
  currency?: string | null;
  address?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  token_number?: number | null;
  token_status?: string | null;
  session_label?: string | null;
  queue_date?: string | null;
  people_ahead?: number | null;
  est_wait_minutes?: number | null;
  customer_name?: string | null;
  appointment_info?: string | null;
  escalation_contact_name?: string | null;
  escalation_contact_phone?: string | null;
  escalation_contact_email?: string | null;
  continue_chat_on_no_context?: boolean;
  staff_role?: "owner" | "admin" | "receptionist";
  staff_user_id?: string | null;
  staff_name?: string | null;
  staff_email?: string | null;
}

export interface StructuredAddress {
  building_or_unit: string;
  street: string;
  landmark: string;
  city: string;
  state: string;
  postal_code: string;
  country: string;
}

export interface ProfileUpdatePayload {
  business_name?: string;
  business_category?: string;
  business_type?: BusinessType;
  booking_enabled?: boolean;
  booking_mode?: BookingMode | string;
  products_enabled?: boolean;
  location_enabled?: boolean;
  website_url?: string | null;
  address?: string | null;
  address_parts?: StructuredAddress | null;
  latitude?: number | null;
  longitude?: number | null;
  escalation_contact_name?: string | null;
  escalation_contact_phone?: string | null;
  escalation_contact_email?: string | null;
  continue_chat_on_no_context?: boolean;
  staff_role?: "owner" | "admin" | "receptionist";
  staff_user_id?: string | null;
  staff_name?: string | null;
  staff_email?: string | null;
}

export interface GeocodePreviewResponse {
  found: boolean;
  latitude: number | null;
  longitude: number | null;
  formatted_address: string | null;
}

export interface CrawlPage {
  id: string;
  url: string;
  title: string | null;
  status: string;
  depth: number;
  chunks_count: number;
  products_count: number;
  error: string | null;
}

export interface CrawlJob {
  id: string;
  root_url: string;
  status: "running" | "done" | "failed" | "cancelled";
  page_limit: number;
  pages_found: number;
  pages_done: number;
  pages_failed: number;
  pages_available: number;
  pages_not_crawled: number;
  products_available: number;
  products_planned: number;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface CrawlStatus {
  page_limit: number;
  is_trial_preview?: boolean;
  plan_tier: string;
  next_tier: string | null;
  next_tier_label: string | null;
  next_tier_page_limit: number | null;
  products_read: number;
  products_enabled: boolean;
  job: CrawlJob | null;
  pages: CrawlPage[];
}

export interface Product {
  id: string;
  name: string;
  description: string | null;
  price: string | number | null;
  currency: string;
  url: string | null;
  image_url: string | null;
  sku: string | null;
  source: "crawl" | "csv" | "manual";
  is_active: boolean;
}

export interface KnowledgeChunkSummary {
  id: string;
  source_type: string;
  source_label: string;
  content: string;
  created_at: string | null;
}

export interface DashboardStats {
  total_leads: number;
  booked_leads: number;
  escalated_leads: number;
  qualifying_leads: number;
  cold_leads: number;
  total_messages: number;
  knowledge_chunks_count: number;
  confirmed_appointments: number;
  confirmed_bookings_value?: number;
  after_hours_bookings_count?: number;
  after_hours_bookings_value?: number;
  bookings_currency?: string;
  price_guardrails_triggered?: number;
  verified_replies_count?: number;
  reminders_sent?: number;
  replies_used?: number;
  reply_limit?: number;
  addon_pack_replies?: number;
}

export type StaffRole = "receptionist" | "admin";

export interface InitialStaffInvite {
  name: string;
  email: string;
  role: StaffRole;
}

export interface InvitedStaffResult {
  name: string;
  email: string;
  role: StaffRole;
  invite_url: string;
  email_sent: boolean;
}

export interface StaffMember {
  id: string;
  tenant_id: string;
  name: string;
  email: string;
  role: StaffRole;
  is_active: boolean;
  status: "pending" | "active";
  invited_at: string;
  accepted_at: string | null;
}

export interface StaffInviteResponse {
  staff: StaffMember;
  invite_url: string;
  email_sent: boolean;
}

export interface InviteInfoResponse {
  name: string;
  email: string;
  role: StaffRole;
  business_name: string;
  is_reset?: boolean;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  /** Null for the standalone founder admin session. */
  tenant: Tenant | null;
  invited_staff?: InvitedStaffResult[];
}

export interface RegisterPayload {
  business_name: string;
  business_category: string;
  timezone: string;
  owner_name: string;
  owner_email: string;
  owner_whatsapp_phone: string;
  password: string;
  working_hours: Record<string, string[]>;
  business_type?: BusinessType;
  booking_enabled?: boolean;
  initial_staff?: InitialStaffInvite[];
}

export interface DashboardOverview {
  tenant: Tenant;
  stats: DashboardStats;
}

export interface LeadLogItem {
  id: string;
  customer_phone: string;
  customer_name: string | null;
  preferred_language: string;
  state: LeadState;
  interested_service: string | null;
  chaser_step: number;
  escalation_reason: string | null;
  is_test?: boolean;
  message_count: number;
  last_customer_msg_at: string | null;
  last_outbound_msg_at: string | null;
  created_at: string | null;
}

export interface LeadMessageItem {
  id: string;
  direction: "inbound" | "outbound" | "draft";
  content: string;
  agent_name: string | null;
  critic_verdict: "approved" | "rejected" | "skipped" | null;
  cited_sources?: PublicCitationItem[];
  attachments?: ChatAttachment[];
  created_at: string | null;
}

export interface WebChatSlotItem {
  start_iso: string;
  end_iso: string;
}

export interface WebChatAppointmentSummary {
  id: string;
  service_name: string;
  start_time: string;
  end_time: string;
  status: string;
  quoted_price: number | null;
  currency: string;
}

export interface WebChatMessageResponse {
  tenant_id: string;
  lead_id: string;
  customer_phone: string;
  customer_name: string | null;
  preferred_language: string;
  status: "replied" | "escalated" | "skipped_paused";
  reply_text: string | null;
  lead_state: LeadState;
  source_agent: string | null;
  critic_verdict: "approved" | "rejected" | "skipped";
  automation_mode: AutomationMode;
  interested_service: string | null;
  escalation_reason: string | null;
  proposed_slots: WebChatSlotItem[];
  appointment: WebChatAppointmentSummary | null;
  cited_sources?: PublicCitationItem[];
  messages: LeadMessageItem[];
  test_messages_used?: number;
  test_messages_limit?: number;
}

export interface WebChatHistoryResponse {
  tenant_id: string;
  lead_id: string | null;
  customer_phone: string;
  customer_name: string | null;
  preferred_language: string;
  lead_state: LeadState;
  interested_service: string | null;
  escalation_reason: string | null;
  automation_mode: AutomationMode;
  proposed_slots: WebChatSlotItem[];
  appointment: WebChatAppointmentSummary | null;
  cited_sources?: PublicCitationItem[];
  messages: LeadMessageItem[];
  test_messages_used?: number;
  test_messages_limit?: number;
}

export interface AdminTenantRow {
  id: string;
  business_name: string;
  owner_email: string;
  plan_status: PlanStatus;
  plan_tier: string;
  billing_provider: string | null;
  automation_mode: AutomationMode;
  monthly_conversations: number;
  monthly_tokens: number;
  estimated_llm_cost_usd: number;
  mrr_inr: number;
  mrr_usd: number;
  whatsapp_connected: boolean;
  gcal_connected: boolean;
  created_at: string | null;
}

export interface AdminOverviewResponse {
  total_tenants: number;
  active_tenants: number;
  trial_tenants: number;
  total_monthly_conversations: number;
  total_monthly_tokens: number;
  total_mrr_inr: number;
  total_mrr_usd: number;
  tenants: AdminTenantRow[];
}

export interface PublicBusinessProfile {
  slug: string;
  business_name: string;
  business_category: string;
  timezone: string;
  working_hours: Record<string, string[]>;
  welcome_message: string;
  business_type?: BusinessType;
  booking_enabled?: boolean;
  booking_mode?: BookingMode | string;
  products_enabled?: boolean;
  website_url?: string | null;
  location?: { latitude: number; longitude: number; address?: string | null } | null;
}

export interface PublicBusinessSummary {
  slug: string;
  business_name: string;
  business_category: string;
  business_type?: BusinessType;
  booking_enabled?: boolean;
  booking_mode?: BookingMode | string;
  welcome_message: string;
}

export interface PublicVisitorSession {
  visitor_token: string;
  token_type: string;
  visitor_id: string;
  slug: string;
  tenant_id: string;
  expires_in: number;
}

export interface PublicCitationItem {
  chunk_id: string;
  source_label: string;
  source_type?: string;
  excerpt: string;
}

export interface PublicChatMessageItem {
  id: string;
  direction: "inbound" | "outbound" | "draft";
  content: string;
  sender: "customer" | "ai" | "owner";
  cited_sources: PublicCitationItem[];
  attachments?: ChatAttachment[];
  created_at: string | null;
}

export interface PublicChatTokenSummary {
  id: string;
  status: string;
  token_number: number | null;
  session_key: string;
  session_label: string;
  queue_date: string;
  notes: string | null;
  people_ahead: number | null;
  est_wait_minutes: number | null;
}

export interface PublicChatHistoryResponse {
  slug: string;
  visitor_id: string;
  customer_name: string | null;
  contact_phone: string | null;
  owner_notified: boolean;
  preferred_language: string;
  lead_state: LeadState;
  interested_service: string | null;
  proposed_slots: WebChatSlotItem[];
  appointment: WebChatAppointmentSummary | null;
  queue_token?: PublicChatTokenSummary | null;
  messages: PublicChatMessageItem[];
}

export interface PublicChatMessageResponse {
  slug: string;
  visitor_id: string;
  customer_name: string | null;
  contact_phone: string | null;
  needs_contact: boolean;
  owner_notified: boolean;
  preferred_language: string;
  status: "replied" | "escalated" | "skipped_paused";
  reply_text: string | null;
  lead_state: LeadState;
  interested_service: string | null;
  proposed_slots: WebChatSlotItem[];
  appointment: WebChatAppointmentSummary | null;
  queue_token?: PublicChatTokenSummary | null;
  cited_sources: PublicCitationItem[];
  messages: PublicChatMessageItem[];
}

export type AppointmentKind = "booking" | "block";
export type AppointmentStatus = "pending_approval" | "confirmed" | "cancelled" | "rescheduled";
export type BookingMode = "time_slots" | "token_queue";

export interface DaySlotItem {
  start_iso: string;
  end_iso: string;
}

export interface DayCalendarResponse {
  timezone: string;
  date: string;
  working_window: string[] | null;
  capacity: number;
  appointments: OwnerAppointmentItem[];
  open_slots: DaySlotItem[];
}

export interface QueueSessionItem {
  key: string;
  label: string;
  start: string;
  end: string;
  max_tokens: number;
}

export interface QueueTokenItem {
  id: string;
  queue_date: string;
  session_key: string;
  token_number: number | null;
  status: string;
  source: string;
  customer_name: string;
  customer_phone: string;
  notes: string | null;
  duration_minutes?: number | null;
  created_at: string;
}

export interface QueueAlertItem {
  token_id: string;
  token_number: number;
  customer_name: string;
  customer_phone: string;
  alert_type: string;
  people_ahead: number;
  message_text: string;
  wa_me_url: string;
  sent_via_cloud_api: boolean;
}

export interface QueueSnapshotResponse {
  tenant_id: string;
  business_name: string;
  public_slug: string | null;
  booking_mode: BookingMode | string;
  queue_date: string;
  session_key: string;
  session_label: string;
  sessions: QueueSessionItem[];
  avg_token_minutes: number;
  queue_paused: boolean;
  whatsapp_connected: boolean;
  now_serving: QueueTokenItem | null;
  waiting: QueueTokenItem[];
  pending: QueueTokenItem[];
  served_count: number;
  skipped_count: number;
}

export interface PublicQueueResponse {
  business_name: string;
  public_slug: string;
  booking_mode: BookingMode | string;
  queue_date: string;
  session_key: string;
  session_label: string;
  sessions: QueueSessionItem[];
  now_serving_number: number | null;
  waiting_count: number;
  est_wait_minutes: number;
  avg_token_minutes: number;
  queue_paused: boolean;
  whatsapp_chat_url?: string | null;
  my_token: {
    id: string;
    status: string;
    token_number: number | null;
    session_key: string;
    people_ahead: number | null;
    est_wait_minutes: number | null;
    customer_name?: string | null;
    notes?: string | null;
    duration_minutes?: number | null;
    source?: string | null;
  } | null;
}

export interface OwnerAppointmentItem {
  id: string;
  kind: AppointmentKind;
  source: "ai" | "manual" | string;
  status: AppointmentStatus;
  service_name: string;
  start_time: string;
  end_time: string;
  customer_name: string | null;
  customer_phone: string | null;
  lead_id: string | null;
  notes: string | null;
  quoted_price: number | null;
  currency: string;
}

export interface AppointmentListResponse {
  timezone: string;
  items: OwnerAppointmentItem[];
}

export interface AppointmentCreatePayload {
  kind: AppointmentKind;
  start_iso: string;
  end_iso?: string;
  duration_minutes?: number;
  service_name?: string;
  customer_name?: string;
  customer_phone?: string;
  notes?: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

// ---- Founder admin console ----
export interface AdminCostRow {
  key: string;
  label?: string | null;
  cost_usd: number;
  cost_inr: number;
  calls: number;
  failures: number;
  prompt_tokens: number;
  completion_tokens: number;
}
export type AdminCostGroup = "day" | "provider" | "model" | "kind" | "tenant";
export interface AdminTenantSummary {
  id: string;
  business_name: string;
  owner_email: string;
  plan_tier: string;
  plan_status: string;
  is_suspended: boolean;
  monthly_token_cap: number;
  month_tokens: number;
  month_cost_usd: number;
  month_cost_inr: number;
  mrr_usd: number;
  mrr_inr: number;
  margin_usd: number;
  margin_inr: number;
  last_activity_at: string | null;
  created_at: string | null;
}
export interface AdminTenantDetail extends AdminTenantSummary {
  owner_name: string;
  business_category: string;
  whatsapp_connected: boolean;
  gcal_connected: boolean;
  suspended_reason: string | null;
  suspended_at: string | null;
  trial_ends_at: string | null;
  leads_by_state: Record<string, number>;
  appointments_total: number;
  knowledge_chunks: number;
  token_cap_used_pct: number;
}
export interface AdminLeadRow {
  id: string;
  customer_phone: string;
  customer_name: string | null;
  state: string;
  message_count: number;
  last_message_at: string | null;
}
export interface AdminChatMessage {
  id: string;
  direction: string;
  content: string;
  agent_name: string | null;
  created_at: string | null;
}
export interface AdminHealthRef {
  id: string;
  business_name: string;
  used?: number;
  cap?: number;
  trial_ends_at?: string;
}
export interface AdminHealth {
  llm_calls_24h: number;
  llm_failures_24h: number;
  failures_by_provider: Record<string, number>;
  escalated_leads: number;
  near_token_cap: AdminHealthRef[];
  trials_ending_soon: AdminHealthRef[];
  past_due: AdminHealthRef[];
  whatsapp_not_connected: AdminHealthRef[];
}
export interface AdminAuditRow {
  id: string;
  admin_email: string;
  action: string;
  tenant_id: string | null;
  details: Record<string, unknown>;
  created_at: string | null;
}
export interface AdminPlanPatch {
  plan_tier?: string;
  plan_status?: PlanStatus;
  trial_ends_at?: string | null;
  monthly_token_cap?: number;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = typeof FormData !== "undefined" && init?.body instanceof FormData;
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(isForm ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = (await res.json()) as {
        detail?: string | { msg?: string; loc?: (string | number)[] }[];
      };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail) && body.detail.length > 0) {
        // FastAPI validation errors: [{loc: ["body","password"], msg: "..."}]
        detail = body.detail
          .map((d) => {
            const field = d.loc?.filter((p) => p !== "body").join(".");
            const msg = (d.msg ?? "Invalid value").replace(/^Value error, /, "");
            return field ? `${field}: ${msg}` : msg;
          })
          .join("; ");
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  register: (payload: RegisterPayload) =>
    request<AuthTokenResponse & { tenant: Tenant }>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  login: (payload: { email: string; password: string; portal?: "business" | "desk" }) =>
    request<AuthTokenResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  adminLogin: (payload: { email: string; password: string }) =>
    request<AuthTokenResponse>("/api/auth/admin-login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  forgotPassword: (payload: { email: string }) =>
    request<{ message: string }>("/api/auth/forgot-password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resetPassword: (payload: { token: string; new_password: string }) =>
    request<{ status: string }>("/api/auth/reset-password", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getInviteInfo: (token: string) =>
    request<InviteInfoResponse>(`/api/auth/invite-info?token=${encodeURIComponent(token)}`),

  acceptInvite: (payload: { token: string; new_password: string }) =>
    request<{ status: string; email: string; role: StaffRole }>("/api/auth/accept-invite", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listStaff: (tenantId: string) => request<StaffMember[]>(`/api/staff/${tenantId}`),

  inviteStaff: (tenantId: string, payload: InitialStaffInvite) =>
    request<StaffInviteResponse>(`/api/staff/${tenantId}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resendStaffInvite: (tenantId: string, staffId: string) =>
    request<{ invite_url: string; email_sent: boolean }>(
      `/api/staff/${tenantId}/${staffId}/resend-invite`,
      { method: "POST" },
    ),

  updateStaff: (
    tenantId: string,
    staffId: string,
    payload: { role?: StaffRole; is_active?: boolean },
  ) =>
    request<StaffMember>(`/api/staff/${tenantId}/${staffId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteStaff: (tenantId: string, staffId: string) =>
    request<void>(`/api/staff/${tenantId}/${staffId}`, { method: "DELETE" }),

  logout: () => request<{ status: string }>("/api/auth/logout", { method: "POST" }),

  me: (init?: RequestInit) => request<Tenant>("/api/auth/me", init),

  listTenants: () => request<Tenant[]>("/api/onboarding/tenants"),

  createTenant: (payload: {
    business_name: string;
    business_category: string;
    timezone: string;
    owner_name: string;
    owner_email: string;
    owner_whatsapp_phone: string;
    working_hours: Record<string, string[]>;
  }) =>
    request<Tenant>("/api/onboarding/tenants", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listKnowledge: (tenantId: string) =>
    request<KnowledgeChunkSummary[]>(`/api/onboarding/tenants/${tenantId}/knowledge`),

  updateKnowledge: (
    tenantId: string,
    chunkId: string,
    payload: { content: string; source_label?: string }
  ) =>
    request<KnowledgeChunkSummary>(
      `/api/onboarding/tenants/${tenantId}/knowledge/${chunkId}`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  deleteKnowledge: (tenantId: string, chunkId: string) =>
    request<void>(`/api/onboarding/tenants/${tenantId}/knowledge/${chunkId}`, {
      method: "DELETE",
    }),

  replaceKnowledge: (tenantId: string, payload: { content: string; source_label: string }) =>
    request<{
      tenant_id: string;
      chunks_deactivated: number;
      chunks_created: number;
      chunk_ids: string[];
    }>(`/api/onboarding/tenants/${tenantId}/knowledge/replace`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getServices: (tenantId: string) =>
    request<ServicesSettings>(`/api/onboarding/tenants/${tenantId}/services`),

  updateServices: (tenantId: string, services: ServiceDuration[], capacity: number) =>
    request<ServicesSettings>(`/api/onboarding/tenants/${tenantId}/services`, {
      method: "PUT",
      body: JSON.stringify({ services, capacity }),
    }),

  getIntakeRules: (tenantId: string) =>
    request<{ tenant_id: string; rules: ServiceIntakeRule[] }>(
      `/api/onboarding/tenants/${tenantId}/intake-rules`
    ),

  updateIntakeRules: (tenantId: string, rules: ServiceIntakeRule[]) =>
    request<{ tenant_id: string; rules: ServiceIntakeRule[] }>(
      `/api/onboarding/tenants/${tenantId}/intake-rules`,
      {
        method: "PUT",
        body: JSON.stringify({ rules }),
      }
    ),

  ingestText: (tenantId: string, payload: { source_label: string; content: string }) =>
    request<{ chunks_created: number }>(`/api/onboarding/tenants/${tenantId}/knowledge/text`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateProfile: (tenantId: string, payload: ProfileUpdatePayload) =>
    request<{ tenant: Tenant; geocode_status: "ok" | "not_found" | "skipped" | "pin" }>(
      `/api/onboarding/tenants/${tenantId}/profile`,
      { method: "PATCH", body: JSON.stringify(payload) }
    ),

  geocodeAddress: (
    tenantId: string,
    payload: { address?: string; address_parts?: StructuredAddress }
  ) =>
    request<GeocodePreviewResponse>(`/api/onboarding/tenants/${tenantId}/geocode`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  startCrawl: (tenantId: string, url: string, permissionConfirmed: boolean) =>
    request<CrawlStatus>(`/api/onboarding/tenants/${tenantId}/website/crawl`, {
      method: "POST",
      body: JSON.stringify({ url, permission_confirmed: permissionConfirmed }),
    }),

  getCrawlStatus: (tenantId: string) =>
    request<CrawlStatus>(`/api/onboarding/tenants/${tenantId}/website/crawl`),

  setCrawlPageExcluded: (tenantId: string, pageId: string, excluded: boolean) =>
    request<CrawlPage>(`/api/onboarding/tenants/${tenantId}/website/pages/${pageId}`, {
      method: "PATCH",
      body: JSON.stringify({ excluded }),
    }),

  listProducts: (tenantId: string) =>
    request<{ products: Product[]; total: number; limit: number }>(
      `/api/onboarding/tenants/${tenantId}/products`
    ),

  uploadProductsCsv: (tenantId: string, csvBase64: string) =>
    request<{ imported: number; errors: string[] }>(
      `/api/onboarding/tenants/${tenantId}/products/csv`,
      { method: "POST", body: JSON.stringify({ csv_base64: csvBase64 }) }
    ),

  updateProduct: (
    tenantId: string,
    productId: string,
    payload: Partial<Pick<Product, "name" | "description" | "url" | "image_url" | "is_active">> & {
      price?: string | null;
    }
  ) =>
    request<Product>(`/api/onboarding/tenants/${tenantId}/products/${productId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteProduct: (tenantId: string, productId: string) =>
    request<void>(`/api/onboarding/tenants/${tenantId}/products/${productId}`, {
      method: "DELETE",
    }),

  ingestUrl: (tenantId: string, payload: { url: string; source_label?: string }) =>
    request<{ chunks_created: number }>(`/api/onboarding/tenants/${tenantId}/knowledge/url`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  uploadRateCard: (
    tenantId: string,
    payload: { filename: string; mime_type: string; content_base64: string }
  ) =>
    request<{ chunks_created: number }>(`/api/onboarding/tenants/${tenantId}/knowledge/upload`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  startGcalOAuth: (tenantId: string) =>
    request<{ auth_url: string; state: string; configured: boolean }>(
      `/api/onboarding/gcal/start?tenant_id=${encodeURIComponent(tenantId)}`
    ),

  connectWhatsApp: (
    tenantId: string,
    payload: {
      code?: string;
      waba_id?: string;
      phone_number_id?: string;
      display_phone?: string;
      access_token?: string;
    }
  ) =>
    request<{ status: string; subscribed_webhook: boolean }>(
      `/api/onboarding/tenants/${tenantId}/whatsapp/connect`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  selectPlan: (
    tenantId: string,
    payload: { provider: "razorpay" | "dodo"; plan_tier: PlanTier }
  ) =>
    request<{
      billing_provider: string;
      plan_tier: string;
      plan_status: PlanStatus;
      checkout_hint: string;
    }>(`/api/billing/tenants/${tenantId}/select-plan`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getDashboardOverview: (tenantId: string) =>
    request<DashboardOverview>(`/api/dashboard/${tenantId}/overview`),

  updateAutomationMode: (tenantId: string, automation_mode: AutomationMode) =>
    request<{ tenant_id: string; automation_mode: AutomationMode }>(
      `/api/dashboard/${tenantId}/mode`,
      {
        method: "PATCH",
        body: JSON.stringify({ automation_mode }),
      }
    ),

  listLeads: (tenantId: string, state?: LeadState | "ALL", includeTest = false) => {
    const params = new URLSearchParams();
    if (state && state !== "ALL") params.set("state", state);
    if (includeTest) params.set("include_test", "true");
    const qs = params.toString();
    return request<LeadLogItem[]>(`/api/dashboard/${tenantId}/leads${qs ? `?${qs}` : ""}`);
  },

  listLeadMessages: (tenantId: string, leadId: string) =>
    request<LeadMessageItem[]>(`/api/dashboard/${tenantId}/leads/${leadId}/messages`),

  approveDraft: (
    tenantId: string,
    leadId: string,
    messageId: string,
    editedContent?: string
  ) =>
    request<LeadMessageItem>(
      `/api/dashboard/${tenantId}/leads/${leadId}/drafts/${messageId}/approve`,
      {
        method: "POST",
        body: JSON.stringify(
          editedContent !== undefined ? { edited_content: editedContent } : {}
        ),
      }
    ),

  sendOwnerReply: (
    tenantId: string,
    leadId: string,
    payload: { content: string; hand_back_to_ai: boolean }
  ) =>
    request<{
      message: LeadMessageItem;
      lead_state: LeadState;
      escalation_reason: string | null;
    }>(`/api/dashboard/${tenantId}/leads/${leadId}/reply`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getChatHistory: (tenantId: string, customerPhone: string) =>
    request<WebChatHistoryResponse>(
      `/api/chat/${tenantId}/history?customer_phone=${encodeURIComponent(customerPhone)}`
    ),

  resetChatHistory: (tenantId: string, customerPhone: string) =>
    request<{ status: string; deleted: boolean }>(
      `/api/chat/${tenantId}/history?customer_phone=${encodeURIComponent(customerPhone)}`,
      { method: "DELETE" }
    ),

  sendChatMessage: (
    tenantId: string,
    payload: { customer_phone: string; customer_name?: string; message: string }
  ) =>
    request<WebChatMessageResponse>(`/api/chat/${tenantId}/messages`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  adminCosts: (group_by: AdminCostGroup = "day", tenantId?: string) => {
    const qs = new URLSearchParams({ group_by });
    if (tenantId) qs.set("tenant_id", tenantId);
    return request<AdminCostRow[]>(`/api/admin/costs?${qs.toString()}`);
  },
  adminTenants: () => request<AdminTenantSummary[]>("/api/admin/tenants?limit=500"),
  adminTenant: (id: string) => request<AdminTenantDetail>(`/api/admin/tenants/${id}`),
  adminLeads: (id: string) => request<AdminLeadRow[]>(`/api/admin/tenants/${id}/leads`),
  adminChat: (id: string, leadId: string) =>
    request<AdminChatMessage[]>(`/api/admin/tenants/${id}/leads/${leadId}/messages`),
  adminHealth: () => request<AdminHealth>("/api/admin/health"),
  adminAudit: () => request<AdminAuditRow[]>("/api/admin/audit"),
  adminSuspend: (id: string, reason: string) =>
    request<{ ok: boolean }>(`/api/admin/tenants/${id}/suspend`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  adminReactivate: (id: string) =>
    request<{ ok: boolean }>(`/api/admin/tenants/${id}/reactivate`, { method: "POST" }),
  adminPatchPlan: (id: string, patch: AdminPlanPatch) =>
    request<{ ok: boolean }>(`/api/admin/tenants/${id}/plan`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  adminImpersonate: (id: string) =>
    request<{ ok: boolean }>(`/api/admin/tenants/${id}/impersonate`, { method: "POST" }),
  stopImpersonation: () =>
    request<unknown>("/api/auth/stop-impersonation", { method: "POST" }),

  getAdminOverview: () => request<AdminOverviewResponse>("/api/admin/overview"),

  listPublicBusinesses: (q?: string, limit = 30) => {
    const qs = new URLSearchParams();
    if (q && q.trim()) qs.set("q", q.trim());
    if (limit) qs.set("limit", String(limit));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<{ businesses: PublicBusinessSummary[] }>(`/api/public/businesses${suffix}`);
  },

  getPublicBusiness: (slug: string) =>
    request<PublicBusinessProfile>(`/api/public/${encodeURIComponent(slug)}`),

  createPublicVisitorSession: (slug: string, existingToken?: string) =>
    request<PublicVisitorSession>(`/api/public/${encodeURIComponent(slug)}/session`, {
      method: "POST",
      body: JSON.stringify(existingToken ? { visitor_token: existingToken } : {}),
    }),

  getPublicChatHistory: (slug: string, visitorToken: string) =>
    request<PublicChatHistoryResponse>(`/api/public/${encodeURIComponent(slug)}/history`, {
      headers: { "X-Visitor-Token": visitorToken },
    }),

  sendPublicChatMessage: (
    slug: string,
    visitorToken: string,
    payload: { message: string; customer_name?: string; customer_phone?: string }
  ) =>
    request<PublicChatMessageResponse>(`/api/public/${encodeURIComponent(slug)}/messages`, {
      method: "POST",
      headers: { "X-Visitor-Token": visitorToken },
      body: JSON.stringify(payload),
    }),

  sendPublicChatImage: (
    slug: string,
    visitorToken: string,
    payload: { file: File; message?: string; customer_name?: string; customer_phone?: string }
  ) => {
    const form = new FormData();
    form.append("image", payload.file);
    if (payload.message) form.append("message", payload.message);
    if (payload.customer_name) form.append("customer_name", payload.customer_name);
    if (payload.customer_phone) form.append("customer_phone", payload.customer_phone);
    return request<PublicChatMessageResponse>(
      `/api/public/${encodeURIComponent(slug)}/messages/image`,
      {
        method: "POST",
        headers: { "X-Visitor-Token": visitorToken },
        body: form,
      }
    );
  },

  bookPublicToken: (
    slug: string,
    visitorToken: string,
    payload: {
      slot_start_iso: string;
      slot_end_iso: string;
      customer_name: string;
      customer_phone: string;
      reason?: string;
      service_name?: string;
    }
  ) =>
    request<PublicChatMessageResponse>(`/api/public/${encodeURIComponent(slug)}/book-token`, {
      method: "POST",
      headers: { "X-Visitor-Token": visitorToken },
      body: JSON.stringify(payload),
    }),
  listAppointments: (tenantId: string, params?: { start?: string; days?: number }) => {
    const qs = new URLSearchParams();
    if (params?.start) qs.set("start", params.start);
    if (params?.days) qs.set("days", String(params.days));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<AppointmentListResponse>(`/api/dashboard/${tenantId}/appointments${suffix}`);
  },

  createAppointment: (tenantId: string, payload: AppointmentCreatePayload) =>
    request<OwnerAppointmentItem>(`/api/dashboard/${tenantId}/appointments`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  cancelAppointment: (tenantId: string, appointmentId: string) =>
    request<OwnerAppointmentItem>(
      `/api/dashboard/${tenantId}/appointments/${appointmentId}/cancel`,
      { method: "POST" }
    ),

  rescheduleAppointment: (
    tenantId: string,
    appointmentId: string,
    payload: { start_iso: string; end_iso?: string; duration_minutes?: number }
  ) =>
    request<OwnerAppointmentItem>(`/api/dashboard/${tenantId}/appointments/${appointmentId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  getDayCalendar: (tenantId: string, params?: { date?: string; duration_minutes?: number }) => {
    const qs = new URLSearchParams();
    if (params?.date) qs.set("date", params.date);
    if (params?.duration_minutes) qs.set("duration_minutes", String(params.duration_minutes));
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<DayCalendarResponse>(`/api/dashboard/${tenantId}/appointments/day${suffix}`);
  },

  approveAppointment: (tenantId: string, appointmentId: string) =>
    request<OwnerAppointmentItem>(
      `/api/dashboard/${tenantId}/appointments/${appointmentId}/approve`,
      { method: "POST" }
    ),

  getDeskQueue: (tenantId: string, params?: { queue_date?: string; session_key?: string }) => {
    const qs = new URLSearchParams();
    if (params?.queue_date) qs.set("queue_date", params.queue_date);
    if (params?.session_key) qs.set("session_key", params.session_key);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<QueueSnapshotResponse>(`/api/desk/${tenantId}/queue${suffix}`);
  },

  updateDeskConfig: (
    tenantId: string,
    payload: {
      booking_mode?: BookingMode;
      require_booking_approval?: boolean;
      avg_token_minutes?: number;
      queue_paused?: boolean;
      queue_sessions?: QueueSessionItem[];
    }
  ) =>
    request<QueueSnapshotResponse>(`/api/desk/${tenantId}/config`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  approveDeskToken: (tenantId: string, tokenId: string) =>
    request<{ token: QueueTokenItem; alert: QueueAlertItem }>(
      `/api/desk/${tenantId}/tokens/${tokenId}/approve`,
      { method: "POST" }
    ),

  rejectDeskToken: (tenantId: string, tokenId: string) =>
    request<QueueTokenItem>(`/api/desk/${tenantId}/tokens/${tokenId}/reject`, {
      method: "POST",
    }),

  skipDeskToken: (tenantId: string, tokenId: string) =>
    request<QueueTokenItem>(`/api/desk/${tenantId}/tokens/${tokenId}/skip`, {
      method: "POST",
    }),

  createDeskWalkin: (
    tenantId: string,
    payload: {
      customer_name: string;
      customer_phone: string;
      session_key?: string;
      queue_date?: string;
      notes?: string;
    }
  ) =>
    request<{ token: QueueTokenItem; wa_me_url: string }>(
      `/api/desk/${tenantId}/tokens/walkin`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),

  advanceDeskQueue: (
    tenantId: string,
    payload?: { queue_date?: string; session_key?: string }
  ) =>
    request<{ snapshot: QueueSnapshotResponse; alerts: QueueAlertItem[] }>(
      `/api/desk/${tenantId}/queue/next`,
      {
        method: "POST",
        body: JSON.stringify(payload ?? {}),
      }
    ),

  getPublicQueue: (slug: string, params?: { session_key?: string; phone?: string }) => {
    const qs = new URLSearchParams();
    if (params?.session_key) qs.set("session_key", params.session_key);
    if (params?.phone) qs.set("phone", params.phone);
    const suffix = qs.toString() ? `?${qs}` : "";
    return request<PublicQueueResponse>(
      `/api/public/${encodeURIComponent(slug)}/queue${suffix}`
    );
  },

  requestPublicToken: (
    slug: string,
    payload: { customer_name: string; customer_phone: string; session_key?: string; notes?: string }
  ) =>
    request<{
      token_id: string;
      status: string;
      session_key: string;
      session_label: string;
      queue_date: string;
      clinic_wa_me_url: string | null;
    }>(`/api/public/${encodeURIComponent(slug)}/queue/request`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  authorizeOAuth: (payload: {
    redirect_uri: string;
    code_challenge: string;
    code_challenge_method?: "S256";
    site_name?: string;
    state?: string;
  }) =>
    request<{
      code: string;
      redirect_to: string;
      state: string | null;
      origin: string;
      site_name: string;
      business_name: string;
      public_slug: string;
    }>("/api/oauth/authorize", {
      method: "POST",
      body: JSON.stringify({ code_challenge_method: "S256", ...payload }),
    }),

  listWebsiteConnections: (tenantId: string) =>
    request<{
      connections: Array<{
        id: string;
        site_name: string;
        origin: string;
        publishable_key_prefix: string;
        is_active: boolean;
        last_used_at: string | null;
        revoked_at: string | null;
        created_at: string;
      }>;
    }>(`/api/dashboard/${tenantId}/websites`),

  createWebsiteConnection: (
    tenantId: string,
    payload: { site_name: string; origin: string }
  ) =>
    request<{
      connection: {
        id: string;
        site_name: string;
        origin: string;
        publishable_key_prefix: string;
        is_active: boolean;
        last_used_at: string | null;
        revoked_at: string | null;
        created_at: string;
      };
      publishable_key: string;
    }>(`/api/dashboard/${tenantId}/websites`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  revokeWebsiteConnection: (tenantId: string, connectionId: string) =>
    request<{
      id: string;
      site_name: string;
      origin: string;
      publishable_key_prefix: string;
      is_active: boolean;
      last_used_at: string | null;
      revoked_at: string | null;
      created_at: string;
    }>(`/api/dashboard/${tenantId}/websites/${connectionId}`, {
      method: "DELETE",
    }),

  validateReturnUrl: (slug: string, url: string) =>
    request<{ allowed: boolean; url: string | null; site_name: string | null }>(
      `/api/public/${encodeURIComponent(slug)}/validate-return?url=${encodeURIComponent(url)}`
    ),
};
