import "@fontsource-variable/inter";
import type { Metadata, Viewport } from "next";
import { OneSound } from "@/components/ui/OneSound";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "NamasteParent", template: "%s · NamasteParent" },
  description: "A friendly AI check-in call for your family, so you know when to call them yourself.",
};

export const viewport: Viewport = { themeColor: "#002045" };

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-dvh font-sans">
        <OneSound />
        {children}
      </body>
    </html>
  );
}
