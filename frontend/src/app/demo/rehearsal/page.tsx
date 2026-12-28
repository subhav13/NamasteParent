import type { Metadata } from "next";
import { RehearsalPage } from "@/components/rehearsal/RehearsalPage";

export const metadata: Metadata = { title: "Twelve difficult calls" };

export default function Page() {
  return <RehearsalPage />;
}
