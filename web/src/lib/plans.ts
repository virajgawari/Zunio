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
      "Try follow-ups free: up to 50 a month (unlimited on Pro)",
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
      "Unlimited WhatsApp conversations and leads (fair use: about 5 lakh AI tokens a month)",
      "Google Calendar sync",
      "Unlimited automatic follow-ups for customers who go quiet",
      "Daily owner digest on WhatsApp (rolling out)",
      "Bookings-won and after-hours revenue report (ROI) every week (rolling out)",
      "Priority support",
    ],
  },
];
