// Business details shown on the trust pages (/privacy, /terms, /pricing) and footer.
// PLACEHOLDERS: the owner must fill these in (or set the env vars) before launch.
// Nothing here is a real legal entity, address or contact.
export const SITE = {
  productName: "ZeroLeak",
  legalName: process.env.NEXT_PUBLIC_LEGAL_NAME ?? "[Your registered business name]",
  address: process.env.NEXT_PUBLIC_BUSINESS_ADDRESS ?? "[Your registered business address]",
  supportEmail: process.env.NEXT_PUBLIC_SUPPORT_EMAIL ?? "",
  grievanceOfficer: process.env.NEXT_PUBLIC_GRIEVANCE_OFFICER ?? "[Name of grievance officer]",
  jurisdiction: process.env.NEXT_PUBLIC_JURISDICTION ?? "[City, State], India",
  lastUpdated: "6 December 2026",
};

export const SUPPORT_CONTACT_TEXT = SITE.supportEmail || "[support email — to be added]";

export const SITE_IS_DRAFT =
  [SITE.legalName, SITE.address, SITE.grievanceOfficer, SITE.jurisdiction].some((v) =>
    v.trim().startsWith("[")
  ) || !SITE.supportEmail.trim();
