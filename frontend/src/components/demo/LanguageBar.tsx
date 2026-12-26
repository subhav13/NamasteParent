"use client";

import { Languages } from "lucide-react";
import { api } from "@/lib/api";
import { READING_LANGUAGES, languageLabel } from "@/lib/languages";
import { htmlLang } from "@/lib/translation";

/** In the demo: every saved note, read in another language at once. */
export function LanguageBar({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  async function choose(code: string) {
    await api.updateProfile({ reading_language: code });
    onChange(code);
  }

  return (
    <div role="group" aria-label="Read the notes in" className="flex items-center gap-2">
      <Languages size={18} className="shrink-0 text-brand-amber" aria-hidden="true" />
      <div className="flex gap-1 overflow-x-auto py-1">
        {READING_LANGUAGES.map((language) => (
          <button
            key={language.code}
            type="button"
            lang={htmlLang(language.code)}
            aria-label={languageLabel(language)}
            aria-pressed={language.code === value}
            className="min-h-11 shrink-0 rounded-full border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-800 aria-pressed:border-brand-navy aria-pressed:bg-brand-navy aria-pressed:text-white"
            onClick={() => void choose(language.code)}
          >
            {language.native}
          </button>
        ))}
      </div>
    </div>
  );
}
