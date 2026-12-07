import type { Metadata } from "next";
import { PricingContent } from "@/components/PricingContent";
import { TrustPage } from "@/components/TrustPage";
import { SITE } from "@/lib/site";

export const metadata: Metadata = { title: `Pricing · ${SITE.productName}` };

export default function PricingPage() {
  return (
    <TrustPage
      title="Pricing"
      maxWidthClass="max-w-5xl"
      showLastUpdated={false}
      intro={
        <p>
          Simple monthly plans, priced by how many AI replies your business needs. India: start
          with a ₹1 trial for 7 days via UPI AutoPay. Outside India: a 7-day trial, billed in USD.
        </p>
      }
    >
      <PricingContent />
    </TrustPage>
  );
}
