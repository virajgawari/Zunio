import type { Metadata } from "next";
import Link from "next/link";
import { TrustPage } from "@/components/TrustPage";
import { SITE } from "@/lib/site";
import { ADDON, PLANS } from "@/lib/plans";

export const metadata: Metadata = { title: `Pricing · ${SITE.productName}` };

export default function PricingPage() {
  return (
    <TrustPage
      title="Pricing"
      intro={
        <p>
          Simple monthly plans, priced by how many AI replies your business needs. India: start with a ₹1 trial for 7 days via UPI AutoPay.
          Outside India: a 7-day trial, billed in USD.
        </p>
      }
    >
      <div className="grid gap-4 lg:grid-cols-3">
        {PLANS.map((p) => (
          <div
            key={p.tier}
            data-testid={`pricing-${p.tier}`}
            className={`relative rounded-xl border bg-white p-5 ${p.popular ? "border-[#1B4332] ring-1 ring-[#1B4332]" : "border-[#E6DFD5]"}`}
          >
            {p.popular && (
              <span className="absolute right-4 top-4 rounded-full bg-[#1B4332] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                Most popular
              </span>
            )}
            <p className="text-xs font-semibold uppercase tracking-wide text-[#7A7268]">{p.name}</p>
            <p className="font-display mt-2 text-3xl font-semibold text-[#1F1C18]">
              {p.inr}
              <span className="text-sm font-normal text-[#7A7268]">/month</span>
            </p>
            <p className="text-xs text-[#7A7268]">or {p.usd}/month outside India</p>
            <ul className="mt-4 space-y-2">
              {p.points.map((pt) => (
                <li key={pt} className="flex gap-2">
                  <span aria-hidden className="mt-0.5 text-[#1B4332]">✓</span>
                  <span>{pt}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div
        data-testid="pricing-addon"
        className="rounded-xl border border-[#E6DFD5] bg-[#FBF8F3] p-5 text-sm"
      >
        <p className="font-semibold text-[#1F1C18]">Need more replies this month?</p>
        <p className="mt-1">
          Add <strong>{ADDON.replies.toLocaleString("en-IN")} extra AI replies for {ADDON.inr}</strong>{" "}
          (or {ADDON.usd} outside India). They last until the end of the month. If you ever run out,
          customers are politely pointed to call you, so nobody is left hanging.
        </p>
        <p className="mt-2 text-xs text-[#7A7268]">
          An AI reply is one message our assistant writes to a customer. Messages you type yourself
          are always free.
        </p>
      </div>
      <p data-testid="pricing-coming-soon" className="text-sm text-[#3D3832]">
        <span className="mr-2 rounded-full bg-[#EFEAE2] px-2 py-0.5 text-[11px] font-semibold text-[#6B645C]">
          Coming soon
        </span>
        WhatsApp inbox and Google Calendar sync.
      </p>
      <p className="text-xs text-[#7A7268]">
        Prices exclude GST, which is added where applicable. Cancel any time.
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
