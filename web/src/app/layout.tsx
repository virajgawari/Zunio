import type { Metadata } from "next";
import localFont from "next/font/local";
import type { ReactNode } from "react";
import { SessionProvider } from "@/components/SessionProvider";
import { SiteFooter } from "@/components/SiteFooter";
import { TopNav } from "@/components/TopNav";
import "./globals.css";

// Self-hosted (latin, variable) so builds never fetch from Google Fonts.
const plusJakarta = localFont({
  src: "./fonts/plus-jakarta-sans.woff2",
  weight: "400 700",
  variable: "--font-sans",
  display: "swap",
});

const fraunces = localFont({
  src: "./fonts/fraunces.woff2",
  weight: "500 700",
  variable: "--font-display",
  display: "swap",
});

const jetbrainsMono = localFont({
  src: "./fonts/jetbrains-mono.woff2",
  weight: "400 500",
  variable: "--font-mono",
  display: "swap",
});

export const metadata: Metadata = {
  title: "ZeroLeak — AI Front Desk & Booking",
  description:
    "Instant verified rate-card answers and 24/7 appointment booking for local clinics, salons, spas, and consultants.",
  manifest: "/manifest.json",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html
      lang="en"
      className={`${plusJakarta.variable} ${fraunces.variable} ${jetbrainsMono.variable}`}
    >
      <body className="min-h-screen bg-[#F6F3EE] font-sans text-[#1F1C18] selection:bg-[#1B4332] selection:text-white">
        <SessionProvider>
          <div className="flex min-h-screen flex-col">
            <TopNav />
            <div className="min-w-0 flex-1">{children}</div>
            <SiteFooter />
          </div>
        </SessionProvider>
      </body>
    </html>
  );
}
