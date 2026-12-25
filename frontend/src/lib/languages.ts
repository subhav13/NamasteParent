/** The languages a parent can be called in and the family can read. Mirrors backend/app/languages.py. */

export interface Language {
  code: string;
  name: string; // in English
  native: string; // in its own script
}

export const CALL_LANGUAGES: Language[] = [
  { code: "hi-IN", name: "Hindi", native: "हिन्दी" },
  { code: "bn-IN", name: "Bengali", native: "বাংলা" },
  { code: "ta-IN", name: "Tamil", native: "தமிழ்" },
  { code: "te-IN", name: "Telugu", native: "తెలుగు" },
  { code: "mr-IN", name: "Marathi", native: "मराठी" },
  { code: "gu-IN", name: "Gujarati", native: "ગુજરાતી" },
  { code: "kn-IN", name: "Kannada", native: "ಕನ್ನಡ" },
  { code: "ml-IN", name: "Malayalam", native: "മലയാളം" },
  { code: "pa-IN", name: "Punjabi", native: "ਪੰਜਾਬੀ" },
  { code: "od-IN", name: "Odia", native: "ଓଡ଼ିଆ" },
];

/** The family may also read in English, which is not offered for calls. */
export const READING_LANGUAGES: Language[] = [
  ...CALL_LANGUAGES,
  { code: "en-IN", name: "English", native: "English" },
];

export const DEFAULT_CALL_LANGUAGE = "hi-IN";
export const DEFAULT_READING_LANGUAGE = "en-IN";

export function languageName(code: string): string {
  return READING_LANGUAGES.find((language) => language.code === code)?.name ?? code;
}

/** For a list of choices: "Tamil · தமிழ்". */
export function languageLabel({ name, native }: Language): string {
  return name === native ? name : `${name} · ${native}`;
}
