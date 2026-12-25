"use client";

import { useMemo } from "react";
import { CALL_LANGUAGES, languageLabel } from "@/lib/languages";
import { EARLIEST_CALL_TIME, timeZoneOptions } from "@/lib/schedule";
import type { ParentFormErrors, ParentFormValues } from "@/lib/validation";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";

interface Props {
  values: ParentFormValues;
  errors: ParentFormErrors;
  editing: boolean;
  needsConsent: boolean;
  onChange: (changes: Partial<ParentFormValues>) => void;
}

export function ParentFormFields({ values, errors, editing, needsConsent, onChange }: Props) {
  const zones = useMemo(() => timeZoneOptions(values.timeZone), [values.timeZone]);
  return (
    <>
      <Field label="Their name" error={errors.name} hint={editing ? "The name cannot be changed." : undefined}>
        {(control) => (
          <input {...control} className={styles.input} value={values.name} maxLength={100} disabled={editing} autoComplete="off" required onChange={(event) => onChange({ name: event.target.value })} />
        )}
      </Field>
      <Field label="Your name, as they know you" error={errors.childName} hint="The companion says who asked it to call.">
        {(control) => (
          <input {...control} className={styles.input} value={values.childName} maxLength={100} autoComplete="given-name" required onChange={(event) => onChange({ childName: event.target.value })} />
        )}
      </Field>
      <Field label="Their phone number" error={errors.phone} hint="With country code, for example +91.">
        {(control) => (
          <input {...control} type="tel" inputMode="tel" className={styles.input} value={values.phone} autoComplete="off" required onChange={(event) => onChange({ phone: event.target.value })} />
        )}
      </Field>
      <Field label="Language they speak" hint="The companion calls them in this language.">
        {(control) => (
          <select {...control} className={styles.input} value={values.language} onChange={(event) => onChange({ language: event.target.value })}>
            {CALL_LANGUAGES.map((language) => (
              <option key={language.code} value={language.code}>
                {languageLabel(language)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Daily call time" error={errors.callTime}>
          {(control) => (
            <input {...control} type="time" min={EARLIEST_CALL_TIME} className={styles.input} value={values.callTime} required onChange={(event) => onChange({ callTime: event.target.value })} />
          )}
        </Field>
        <Field label="Their time zone" error={errors.timeZone}>
          {(control) => (
            <select {...control} className={styles.input} value={values.timeZone} onChange={(event) => onChange({ timeZone: event.target.value })}>
              {zones.map((zone) => (
                <option key={zone}>{zone}</option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <Field label="Things the companion should know (optional)" hint="Health conditions, interests, how to address them.">
        {(control) => (
          <textarea {...control} rows={4} maxLength={2000} className={styles.input} value={values.notes} onChange={(event) => onChange({ notes: event.target.value })} />
        )}
      </Field>
      <label className="flex min-h-11 items-center gap-3 text-sm font-semibold text-slate-700">
        <input type="checkbox" className="size-5 shrink-0 accent-brand-navy" checked={values.takesMedicines} onChange={(event) => onChange({ takesMedicines: event.target.checked })} />
        They take medicines (the companion may ask about them)
      </label>
      {needsConsent && (
        <div>
          <label className="flex min-h-11 items-start gap-3 rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm font-semibold text-slate-800">
            <input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-brand-navy" checked={values.consent} aria-invalid={Boolean(errors.consent)} aria-describedby={errors.consent ? "consent-error" : undefined} required onChange={(event) => onChange({ consent: event.target.checked })} />
            I have asked them and they are happy to receive these calls.
          </label>
          {errors.consent && (
            <p id="consent-error" className="mt-1 text-xs font-medium text-red-700">
              {errors.consent}
            </p>
          )}
        </div>
      )}
    </>
  );
}
