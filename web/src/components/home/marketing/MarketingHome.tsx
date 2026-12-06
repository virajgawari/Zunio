"use client";

import CursorFollower from "./CursorFollower";
import FaqAccordion from "./FaqAccordion";
import FeatureGrid from "./FeatureGrid";
import FinalCta from "./FinalCta";
import Hero from "./Hero";
import HowItWorks from "./HowItWorks";
import Marquee from "./Marquee";
import PricingPreview from "./PricingPreview";
import StatsBand from "./StatsBand";
import StickyCta from "./StickyCta";


export default function MarketingHome() {
  return (
    <main className="overflow-x-clip">
      <CursorFollower />
      <StickyCta />
      <Hero />
      <Marquee />
      <StatsBand />
      <HowItWorks />
      <FeatureGrid />
      <PricingPreview />
      <FaqAccordion />
      <FinalCta />
    </main>
  );
}
