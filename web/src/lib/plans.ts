// Mirrors backend/app/services/billing.py (PLAN_CATALOG, PRO_FEATURES): keep both in step.
export type PlanTier = "starter" | "pro";

export interface PlanInfo {
  tier: PlanTier;
  name: string;
  inr: string;
  usd: string;
  popular?: boolean;
  points: string[];
}

export const PLANS: PlanInfo[] = [
  {
    tier: "starter",
    name: "Starter",
    inr: "₹999",
    usd: "$39",
    points: [
      "Answers price and FAQ questions from your own rate card",
      "English, Hindi, Marathi and Hinglish",
      "Booking link, website chat and counter QR standee",
      "Up to 1,000 WhatsApp conversations a month",
      "Booking confirmations and appointment reminders",
      "Owner dashboard: approve or edit replies, walk-ins, reschedule",
      "Alert on WhatsApp when a customer needs you",
    ],
  },
  {
    tier: "pro",
    name: "Pro",
    inr: "₹2,499",
    usd: "$89",
    popular: true,
    points: [
      "Everything in Starter",
      "Unlimited WhatsApp conversations and leads",
      "Google Calendar sync",
      "Automatic follow-ups for customers who go quiet",
      "Daily owner digest on WhatsApp (rolling out)",
      "Priority support",
    ],
  },
];
