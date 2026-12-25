import { DEFAULT_CALL_LANGUAGE } from "./languages";
import { DEFAULT_TIME_ZONE, EARLIEST_CALL_TIME } from "./schedule";
import type { Parent, ParentPayload, ParentUpdate } from "./types";

export interface ParentFormValues {
  name: string;
  childName: string;
  phone: string;
  callTime: string;
  timeZone: string;
  language: string;
  notes: string;
  takesMedicines: boolean;
  consent: boolean;
}

export type ParentFormErrors = Partial<Record<keyof ParentFormValues, string>>;

export function normalizePhone(value: string): string {
  return value.replace(/[\s\-().]/g, "");
}

export function phoneError(value: string): string | null {
  const phone = normalizePhone(value);
  if (!/^\+[1-9]\d{7,14}$/.test(phone)) {
    return "Enter the number with its country code, starting with +.";
  }
  if (phone.startsWith("+91") && !/^\+91\d{10}$/.test(phone)) {
    return "Indian numbers need 10 digits after +91.";
  }
  return null;
}

export function initialParentForm(parent?: Parent): ParentFormValues {
  return {
    name: parent?.name ?? "",
    childName: parent?.child_name ?? "",
    phone: parent?.phone_number ?? "+91",
    callTime: parent?.daily_call_time.slice(0, 5) ?? "09:00",
    timeZone: parent?.timezone || DEFAULT_TIME_ZONE,
    language: parent?.language ?? DEFAULT_CALL_LANGUAGE,
    notes: parent?.medical_context ?? "",
    takesMedicines: parent?.takes_medications ?? false,
    consent: false,
  };
}

export function phoneChanged(values: ParentFormValues, original?: Parent): boolean {
  return Boolean(original) && normalizePhone(values.phone) !== normalizePhone(original!.phone_number);
}

export function validateParentForm(values: ParentFormValues, original?: Parent): ParentFormErrors {
  const errors: ParentFormErrors = {};
  if (!original && !values.name.trim()) errors.name = "Enter their name.";
  if (!values.childName.trim()) errors.childName = "Enter the name they know you by.";
  const phone = phoneError(values.phone);
  if (phone) errors.phone = phone;
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(values.callTime)) {
    errors.callTime = "Pick a time.";
  } else if (values.callTime < EARLIEST_CALL_TIME) {
    errors.callTime = "Calls are only placed between 7:00 AM and midnight.";
  }
  if (!values.timeZone) errors.timeZone = "Pick a time zone.";
  if ((!original || phoneChanged(values, original)) && !values.consent) {
    errors.consent = "Please confirm they are happy to receive these calls.";
  }
  return errors;
}

export function toParentPayload(values: ParentFormValues): ParentPayload {
  return {
    name: values.name.trim(),
    phone_number: normalizePhone(values.phone),
    child_name: values.childName.trim(),
    medical_context: values.notes.trim(),
    takes_medications: values.takesMedicines,
    daily_call_time: values.callTime,
    call_frequency: "daily",
    timezone: values.timeZone,
    language: values.language,
    consent_confirmed: values.consent,
  };
}

/** Only changed fields are sent, so an unrelated edit never counts as a schedule change. */
export function toParentUpdate(values: ParentFormValues, original: Parent): ParentUpdate {
  const before = toParentPayload(initialParentForm(original));
  const after = toParentPayload(values);
  const update: ParentUpdate = {};
  if (after.phone_number !== before.phone_number) {
    update.phone_number = after.phone_number;
    update.consent_confirmed = values.consent;
  }
  if (after.child_name !== before.child_name) update.child_name = after.child_name;
  if (after.medical_context !== before.medical_context) {
    update.medical_context = after.medical_context;
  }
  if (after.takes_medications !== before.takes_medications) {
    update.takes_medications = after.takes_medications;
  }
  if (after.daily_call_time !== before.daily_call_time) {
    update.daily_call_time = after.daily_call_time;
  }
  if (after.timezone !== before.timezone) update.timezone = after.timezone;
  if (after.language !== before.language) update.language = after.language;
  return update;
}
