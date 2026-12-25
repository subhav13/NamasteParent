import type { Metadata } from "next";
import { DemoBanner } from "@/components/demo/DemoBanner";

export const metadata: Metadata = { title: "Dashboard" };

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <DemoBanner />
      {children}
    </>
  );
}
