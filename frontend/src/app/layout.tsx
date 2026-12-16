import type { Metadata, Viewport } from "next";
import "./globals.css";
import { AuthProvider } from "@/lib/auth";

export const metadata: Metadata = {
  title: {
    default: "JARVIS X Enterprise — AI Operating Platform for Companies",
    template: "%s · JARVIS X Enterprise",
  },
  description:
    "One AI platform that becomes the intelligent digital assistant and operations partner of an entire company. Agents, CRM, HR, finance, workflows, documents and secure computer control — in English, Urdu and Roman Urdu.",
  keywords: [
    "AI platform",
    "enterprise automation",
    "AI agents",
    "CRM",
    "HR software",
    "workflow automation",
    "Urdu AI",
    "multi-tenant SaaS",
  ],
  openGraph: {
    title: "JARVIS X Enterprise",
    description:
      "The AI Operating Platform for Modern Companies — agents, automation and operations in one system.",
    type: "website",
    locale: "en_US",
  },
  robots: { index: true, follow: true },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#000000",
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-[100] focus:rounded-lg focus:bg-zinc-500 focus:px-4 focus:py-2 focus:text-black"
        >
          Skip to content
        </a>
        <AuthProvider>{children}</AuthProvider>
      </body>
    </html>
  );
}
