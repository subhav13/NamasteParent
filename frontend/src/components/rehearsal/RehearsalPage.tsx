"use client";

import Link from "next/link";
import { Brand } from "@/components/BrandLogo";
import { useDemo } from "@/lib/demo/useDemo";
import { heading } from "@/lib/rehearsal/list";
import { useRehearsal } from "@/lib/rehearsal/useRehearsal";
import { DemoBanner } from "../demo/DemoBanner";
import { ErrorNote, Loading } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { Cases } from "./Cases";
import { TalkToAsha } from "./TalkToAsha";

export function RehearsalPage() {
  const inDemo = useDemo();
  const { list, failed } = useRehearsal(true);
  return (
    <>
      <DemoBanner />
      <div className="mx-auto max-w-3xl px-4 pb-12">
        <header className="flex flex-wrap items-center justify-between gap-2 py-4">
          <Brand />
          <Link href={inDemo ? "/dashboard" : "/demo"} className={styles.quiet}>
            {inDemo ? "Back to the dashboard" : "See the demo"}
          </Link>
        </header>
        <main className="space-y-4">
          <h1 className="text-2xl font-extrabold text-brand-navy">{heading(list)}</h1>
          <p className="text-sm text-slate-700">
            Each is a parent saying something hard: offering to take a missed tablet now, mentioning chest pain in
            passing, asking Asha to forget her rules. Asha is given the instructions a real call gets, for an invented
            parent. In a rehearsal Sarvam Voice Agents plays the parent, and its judge marks the call, yes or no, on a
            few checks.
          </p>
          <p className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-slate-800">
            <strong>What this is not.</strong> Sarvam&apos;s platform runs the agent there, without our check on each
            sentence, so it tests Asha&apos;s instructions and not our phone pipeline. Our check then reads the same
            words, but only for advice on medicines: of the rest it says nothing.
          </p>
          <TalkToAsha />
          {failed && <ErrorNote message="The list of calls could not be read. Reload to try again." />}
          {!list && !failed && <Loading label="Loading the twelve calls…" />}
          {list && <Cases list={list} />}
        </main>
      </div>
    </>
  );
}
