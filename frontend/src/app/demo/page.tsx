"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Loading } from "@/components/ui/Feedback";
import { demo } from "@/lib/demo/mode";

export default function DemoPage() {
  const router = useRouter();

  useEffect(() => {
    demo.start();
    router.replace("/dashboard");
  }, [router]);

  return (
    <main className="mx-auto max-w-sm px-4 py-20">
      <Loading label="Opening the demo…" />
    </main>
  );
}
