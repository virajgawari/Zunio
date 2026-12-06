// Mirrors backend/app/services/billing.py (TIER_REPLY_LIMITS, ADDON_PACK, PRO_FEATURES): keep both in step.
export type PlanTier = "starter" | "growth" | "business";

export interface PlanInfo {
  tier: PlanTier;
  name: string;
  inr: string;
  usd: string;
  replies: number;
  popular?: boolean;
  points: string[];
}

export const ADDON = { replies: 1000, inr: "₹299", usd: "$5" } as const;

const CORE = [
  "Answers price and FAQ questions from your own rate card",
  "English, Hindi, Marathi and Hinglish",
  "Booking link, website chat and counter QR standee",
  "Booking confirmations and appointment reminders",
  "Owner dashboard: approve or edit replies, walk-ins, reschedule",
  "Unlimited automatic follow-ups for customers who go quiet",
];

export const PLANS: PlanInfo[] = [
  {
    tier: "starter",
    name: "Starter",
    inr: "₹2,499",
    usd: "$49",
    replies: 5000,
    points: ["5,000 AI replies a month", ...CORE, "Website sync: up to 50 pages"],
  },
  {
    tier: "growth",
    name: "Growth",
    inr: "₹4,999",
    usd: "$99",
    replies: 12000,
    popular: true,
    points: [
      "12,000 AI replies a month (fits a busy single-location business)",
      "Everything in Starter",
      "Weekly owner report: bookings won and after-hours revenue",
      "Website sync: up to 200 pages",
      "Priority support",
    ],
  },
  {
    tier: "business",
    name: "Business",
    inr: "₹9,999",
    usd: "$199",
    replies: 30000,
    points: [
      "30,000 AI replies a month for high-volume businesses",
      "Everything in Growth",
      "Website sync: up to 1,000 pages",
      "Best per-reply price",
    ],
  },
];

/** Legacy "pro" tenants are Growth. */
export function normalizeTier(tier: string | null | undefined): PlanTier {
  const t = (tier ?? "starter").toLowerCase();
  if (t === "pro") return "growth";
  return t === "growth" || t === "business" ? t : "starter";
}
