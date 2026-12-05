import type { Metadata } from "next";
import Link from "next/link";
import { TrustPage } from "@/components/TrustPage";
import { SITE } from "@/lib/site";

export const metadata: Metadata = { title: `Pricing · ${SITE.productName}` };

// Mirrors backend/app/services/billing.py: keep both in step.
const PLANS = [
  {
    tier: "Starter",
    inr: "₹999",
    usd: "$39",
    points: [
      "Booking link, website chat and counter QR code",
      "Answers from your own price list",
      "Up to 1,000 WhatsApp conversations a month",
      "Appointment reminders",
    ],
  },
  {
    tier: "Pro",
    inr: "₹2,499",
    usd: "$89",
    points: [
      "Everything in Starter",
      "Unlimited leads",
      "Priority follow-ups and daily digest",
      "Calendar sync",
    ],
  },
];

export default function PricingPage() {
  return (
    <TrustPage
      title="Pricing"
      intro={
        <p>
          Simple monthly plans. India: start with a ₹1 trial for 7 days via UPI AutoPay.
          Outside India: a 7-day trial, billed in USD.
        </p>
      }
    >
      <div className="grid gap-4 sm:grid-cols-2">
        {PLANS.map((p) => (
          <div
            key={p.tier}
            data-testid={`pricing-${p.tier.toLowerCase()}`}
            className="rounded-xl border border-[#E6DFD5] bg-white p-5"
          >
            <p className="text-xs font-semibold uppercase tracking-wide text-[#7A7268]">{p.tier}</p>
            <p className="font-display mt-2 text-3xl font-semibold text-[#1F1C18]">
              {p.inr}
              <span className="text-sm font-normal text-[#7A7268]">/month</span>
            </p>
            <p className="text-xs text-[#7A7268]">or {p.usd}/month outside India</p>
            <ul className="mt-4 list-disc space-y-1 pl-5">
              {p.points.map((pt) => (
                <li key={pt}>{pt}</li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <p className="text-xs text-[#7A7268]">
        WhatsApp messaging fees charged by Meta, if any, are separate. [Owner: confirm whether
        prices include GST.]
      </p>
      <Link
        href="/onboarding"
        className="inline-block rounded-md bg-[#1B4332] px-4 py-2 text-sm font-medium text-white hover:bg-[#143326]"
      >
        Start your trial &rarr;
      </Link>
    </TrustPage>
  );
}
