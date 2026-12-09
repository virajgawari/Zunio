// Business details shown on the trust pages (/privacy, /terms, /pricing) and footer.
// Defaults are populated from the Udyam Registration Certificate (UDYAM-MH-33-0866139)
// and can be overridden via NEXT_PUBLIC_* environment variables.
export const SITE = {
  productName: "ZeroLeak",
  legalName: process.env.NEXT_PUBLIC_LEGAL_NAME ?? "ZEROLEAK",
  udyamNumber: process.env.NEXT_PUBLIC_UDYAM_NUMBER ?? "UDYAM-MH-33-0866139",
  address:
    process.env.NEXT_PUBLIC_BUSINESS_ADDRESS ??
    "A-06, Radhe Govind Nagar, Near Motiram Park, B-cabin road, Ambernath, Thane, Maharashtra 421501, India",
  supportEmail: process.env.NEXT_PUBLIC_SUPPORT_EMAIL ?? "support@zeroleak.co.in",
  supportPhone: process.env.NEXT_PUBLIC_SUPPORT_PHONE ?? "+91 9271924497",
  grievanceOfficer: process.env.NEXT_PUBLIC_GRIEVANCE_OFFICER ?? "Viraj Gawari",
  jurisdiction: process.env.NEXT_PUBLIC_JURISDICTION ?? "Thane, Maharashtra, India",
  lastUpdated: "9 December 2026",
};

export const SUPPORT_CONTACT_TEXT = SITE.supportEmail || "[support email — to be added]";

export const SITE_IS_DRAFT =
  [SITE.legalName, SITE.address, SITE.grievanceOfficer, SITE.jurisdiction].some((v) =>
    v.trim().startsWith("[")
  ) || !SITE.supportEmail.trim();
