import type { Metadata } from "next";
import { DraftNotice, TrustPage, TrustSection } from "@/components/TrustPage";
import { SITE, SITE_IS_DRAFT, SUPPORT_CONTACT_TEXT } from "@/lib/site";

export const metadata: Metadata = { title: `Privacy Policy · ${SITE.productName}` };

const isDraft = SITE_IS_DRAFT;

export default function PrivacyPage() {
  return (
    <TrustPage
      title="Privacy Policy"
      intro={
        <>
          <p>
            {SITE.productName} is operated by {SITE.legalName} (Udyam Registration No.{" "}
            {SITE.udyamNumber}) (&quot;we&quot;, &quot;us&quot;). This policy explains what
            information we handle when a business uses {SITE.productName}, and when that
            business&apos;s customers chat with it or book an appointment.
          </p>
          {isDraft && (
            <div className="mt-4">
              <DraftNotice />
            </div>
          )}
        </>
      }
    >
      <TrustSection heading="Who this covers">
        <p>
          <strong>Businesses</strong> (clinics, salons, consultants and similar) that sign up to
          use {SITE.productName}. <strong>Their customers</strong>, who message the business
          through its booking link, website chat or WhatsApp number. For customer data, the
          business decides why it is collected; we process it on the business&apos;s behalf.
        </p>
      </TrustSection>

      <TrustSection heading="What we collect">
        <ul className="list-disc space-y-1 pl-5">
          <li>
            Business account details: business name, owner name, email, password (stored hashed),
            timezone, working hours and services.
          </li>
          <li>Documents and price lists the business uploads so the assistant can answer.</li>
          <li>
            Customer details given when booking: name and mobile number, plus the appointment
            time and service.
          </li>
          <li>Chat messages exchanged with the assistant, to reply and to show the business.</li>
          <li>
            WhatsApp connection details, if the business connects WhatsApp. Access tokens are
            stored encrypted.
          </li>
          <li>Billing status. Card and UPI details are handled by the payment provider, not us.</li>
        </ul>
      </TrustSection>

      <TrustSection heading="How we use it">
        <ul className="list-disc space-y-1 pl-5">
          <li>To answer customer questions from the business&apos;s own price list and documents.</li>
          <li>To book, remind and manage appointments.</li>
          <li>To notify the business owner about new bookings and conversations that need them.</li>
          <li>To run billing, keep the service secure and fix problems.</li>
        </ul>
        <p>We do not sell personal data or use it for advertising.</p>
      </TrustSection>

      <TrustSection heading="Service providers we share data with">
        <p>
          Only as needed to run the service: cloud database hosting (Neon PostgreSQL), AI
          language-model APIs (OpenAI, Google Gemini, Groq, and OpenRouter) that generate replies,
          Meta (for WhatsApp messages when connected), transactional email delivery (Resend, for
          owner notifications and password resets), and payment processors (Razorpay or Dodo
          Payments for subscriptions). Some providers may process data outside India under
          appropriate contractual and security safeguards.
        </p>
      </TrustSection>

      <TrustSection heading="How long we keep it">
        <p>
          We keep account, chat, and appointment records while your account is active so your team
          can view history and manage bookings. A business can delete uploaded documents from its
          dashboard at any time. When an account is closed or deleted, associated records are
          deleted or anonymized within 30 days unless longer retention is required by law.
        </p>
      </TrustSection>

      <TrustSection heading="Your rights">
        <p>
          You can ask to access, correct or delete your personal data, or withdraw consent, as
          provided under India&apos;s Digital Personal Data Protection Act, 2023. Data deletion
          requests sent to our support email are fulfilled within 7 days. If you are a customer of a
          business using {SITE.productName}, you can also contact that business directly.
        </p>
      </TrustSection>

      <TrustSection heading="Contact & grievances">
        <p>
          Legal entity: {SITE.legalName} (Udyam Registration No.: {SITE.udyamNumber})
          <br />
          Email:{" "}
          {SITE.supportEmail ? (
            <a href={`mailto:${SITE.supportEmail}`} className="underline">
              {SITE.supportEmail}
            </a>
          ) : (
            SUPPORT_CONTACT_TEXT
          )}
          <br />
          Phone:{" "}
          <a href={`tel:${SITE.supportPhone.replace(/\s+/g, "")}`} className="underline">
            {SITE.supportPhone}
          </a>
          <br />
          Grievance officer: {SITE.grievanceOfficer}
          <br />
          Registered address: {SITE.address}
        </p>
      </TrustSection>
    </TrustPage>
  );
}
