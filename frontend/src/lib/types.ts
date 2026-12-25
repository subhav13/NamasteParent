export type CallStatus = "pending" | "in-progress" | "processing" | "completed" | "failed";

export interface DynamicReschedule {
  rescheduled_at?: string;
  scheduled_for?: string;
  delay_minutes?: number;
  reason?: string;
}

/** A check-in's summary and worries in another language. */
export interface NoteTranslation {
  language: string;
  summary: string;
  concerns: string[];
}

/** The latest call row embedded in each parent from GET /api/parents. */
export interface LatestCall {
  id: string;
  created_at: string;
  status: CallStatus;
  summary?: string | null;
  failure_reason?: string | null;
  extracted_data?: {
    mood?: string | null;
    dynamic_reschedule?: DynamicReschedule | null;
  } | null;
  translation?: NoteTranslation | null;
}

export interface Parent {
  id: string;
  name: string;
  phone_number: string;
  child_name?: string | null;
  medical_context?: string | null;
  takes_medications: boolean;
  daily_call_time: string;
  timezone?: string | null;
  language: string;
  paused_until?: string | null;
  next_call_at?: string | null;
  ad_hoc_calls_remaining?: number | null;
  call_logs?: LatestCall[];
}

export interface CallLog {
  id: string;
  created_at: string;
  status: CallStatus;
  is_ad_hoc?: boolean;
  attempt_count?: number;
  transcript?: string | null;
  summary?: string | null;
  failure_reason?: string | null;
  recording_url?: string | null;
  mood?: string | null;
  medicine_status?: string | null;
  medicines_taken?: string[];
  medicines_pending?: string[];
  breakfast_items?: string[];
  lunch_items?: string[];
  dinner_items?: string[];
  snacks_items?: string[];
  skipped_meals?: string[];
  sleep?: string | null;
  concerns?: string[];
  mobility_issues?: string[];
  vitality_score?: number | null;
  dynamic_reschedule?: DynamicReschedule | null;
  translation?: NoteTranslation | null;
}

export interface TrendPoint {
  date: string;
  mood_score: number | null;
  nutrition_score: number | null;
  medication_score: number | null;
  sleep_score: number | null;
  concerns_count: number | null;
}

export type Gender = "male" | "female" | "other" | "prefer_not_to_say";

export interface Profile {
  id: string;
  name: string | null;
  email: string | null;
  phone_number: string | null;
  age: number | null;
  gender: Gender | null;
  reading_language: string;
}

export interface ProfileUpdate {
  name?: string;
  phone_number?: string;
  age?: number;
  gender?: Gender;
  reading_language?: string;
}

export interface ParentPayload {
  name: string;
  phone_number: string;
  child_name: string;
  medical_context: string;
  takes_medications: boolean;
  daily_call_time: string;
  call_frequency: "daily";
  timezone: string;
  language: string;
  consent_confirmed: boolean;
}

export type ParentUpdate = Partial<Omit<ParentPayload, "name">>;

export interface TriggerCallResult {
  message: string;
  call_id: string;
  log_id: string;
}

/** What signing in returns. */
export interface Session {
  access_token: string;
  token_type: string;
  user: { id: string; email: string; name: string | null };
}
