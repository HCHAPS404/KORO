import "@fontsource-variable/archivo/standard.css";
import "./globals.css";
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

export const metadata: Metadata = {
  title: "KORO live calls",
  description:
    "Watch KORO, a team of AI voice specialists, answer a phone call, hand it over and prove the work was done.",
};

export const viewport: Viewport = { width: "device-width", initialScale: 1 };

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
