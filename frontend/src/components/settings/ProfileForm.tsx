"use client";

import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { READING_LANGUAGES, languageLabel } from "@/lib/languages";
import type { Gender, Profile, ProfileUpdate } from "@/lib/types";
import { normalizePhone, phoneError } from "@/lib/validation";
import { ErrorNote, StatusNote } from "../ui/Feedback";
import { Field } from "../ui/Field";
import { styles } from "../ui/styles";

const GENDERS: [Gender, string][] = [
  ["female", "Female"],
  ["male", "Male"],
  ["other", "Other"],
  ["prefer_not_to_say", "Prefer not to say"],
];

export function ProfileForm({ profile }: { profile: Profile }) {
  const [name, setName] = useState(profile.name ?? "");
  const [phone, setPhone] = useState(profile.phone_number ?? "");
  const [age, setAge] = useState(profile.age?.toString() ?? "");
  const [gender, setGender] = useState<Gender | "">(profile.gender ?? "");
  const [readingLanguage, setReadingLanguage] = useState(profile.reading_language);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const phoneProblem = phone ? (phoneError(phone) ?? undefined) : undefined;

  async function save(event: FormEvent) {
    event.preventDefault();
    if (phoneProblem) return;
    const update: ProfileUpdate = { reading_language: readingLanguage };
    if (name.trim()) update.name = name.trim();
    if (phone) update.phone_number = normalizePhone(phone);
    if (age) update.age = Number(age);
    if (gender) update.gender = gender;
    setBusy(true);
    setMessage("");
    setError("");
    try {
      await api.updateProfile(update);
      setMessage("Profile saved.");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save your profile.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className={`${styles.card} space-y-4`}>
      <h2 className="text-lg font-extrabold text-brand-navy">Profile</h2>
      <p className="break-words text-sm text-slate-600">Signed in as {profile.email ?? "your account"}</p>
      <StatusNote message={message} />
      {error && <ErrorNote message={error} />}
      <Field label="Name">
        {(control) => <input {...control} className={styles.input} autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} />}
      </Field>
      <Field label="Phone number (optional)" error={phoneProblem}>
        {(control) => <input {...control} type="tel" className={styles.input} autoComplete="tel" value={phone} onChange={(event) => setPhone(event.target.value)} />}
      </Field>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Age (optional)">
          {(control) => <input {...control} type="number" min={1} max={120} className={styles.input} value={age} onChange={(event) => setAge(event.target.value)} />}
        </Field>
        <Field label="Gender (optional)">
          {(control) => (
            <select {...control} className={styles.input} value={gender} onChange={(event) => setGender(event.target.value as Gender | "")}>
              <option value="">Not set</option>
              {GENDERS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <Field label="Read check-ins in" hint="Summaries and worries are machine translated. The English stays one click away.">
        {(control) => (
          <select {...control} className={styles.input} value={readingLanguage} onChange={(event) => setReadingLanguage(event.target.value)}>
            {READING_LANGUAGES.map((language) => (
              <option key={language.code} value={language.code}>
                {languageLabel(language)}
              </option>
            ))}
          </select>
        )}
      </Field>
      <button type="submit" className={styles.primary} disabled={busy || Boolean(phoneProblem)}>
        {busy ? "Saving…" : "Save profile"}
      </button>
    </form>
  );
}
