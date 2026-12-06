"use client";

import FaqAccordion from "./FaqAccordion";
import FeatureGrid from "./FeatureGrid";
import FinalCta from "./FinalCta";
import Hero from "./Hero";
import HowItWorks from "./HowItWorks";
import PricingPreview from "./PricingPreview";
import StatsBand from "./StatsBand";

export default function MarketingHome() {
  return (
    <main className="overflow-x-clip">
      <Hero />
      <StatsBand />
      <HowItWorks />
      <FeatureGrid />
      <PricingPreview />
      <FaqAccordion />
      <FinalCta />
    </main>
  );
}
