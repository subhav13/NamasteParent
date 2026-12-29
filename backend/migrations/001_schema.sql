-- NamasteParent schema for SQLite and Cloudflare D1. Safe to run more than once.
-- Only the API reaches this database, and it checks who owns what.
-- Timestamps are UTC text, always the same width, so comparing the text compares the moments.
-- Apply it with `python -m app.migrate` from backend/. A local SQLite file is set up at startup.

CREATE TABLE IF NOT EXISTS users (
    id           TEXT PRIMARY KEY NOT NULL,
    email        TEXT NOT NULL UNIQUE,
    name         TEXT,
    phone_number TEXT,
    age          INTEGER,
    gender       TEXT,
    deleted_at   TEXT CHECK (deleted_at GLOB '????-??-??T??:??:??.??????+00:00'),
    deleted_by   TEXT,
    -- Columns added after a table was first released go last, and into ADDED_COLUMNS in backends.py.
    reading_language TEXT
) STRICT;

-- Kept apart from `users`, so that reading a user can never return a password hash.
CREATE TABLE IF NOT EXISTS user_credentials (
    user_id       TEXT PRIMARY KEY NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    password_hash TEXT NOT NULL,
    token_version INTEGER NOT NULL DEFAULT 0
) STRICT;

CREATE TABLE IF NOT EXISTS parents (
    id                         TEXT PRIMARY KEY NOT NULL,
    user_id                    TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name                       TEXT NOT NULL,
    phone_number               TEXT NOT NULL,
    child_name                 TEXT NOT NULL DEFAULT '',
    age                        INTEGER,
    gender                     TEXT,
    medical_context            TEXT NOT NULL DEFAULT '',
    takes_medications          INTEGER NOT NULL DEFAULT 0 CHECK (takes_medications IN (0, 1)),
    daily_call_time            TEXT NOT NULL,
    call_frequency             TEXT NOT NULL DEFAULT 'daily',
    timezone                   TEXT NOT NULL DEFAULT 'Asia/Kolkata',
    verification_status        TEXT NOT NULL DEFAULT 'pending',
    consent_confirmed_at       TEXT CHECK (consent_confirmed_at GLOB '????-??-??T??:??:??.??????+00:00'),
    -- NULL means the parent has not been asked; calls are recorded only when true.
    allow_audio_recording      INTEGER CHECK (allow_audio_recording IN (0, 1)),
    call_count                 INTEGER NOT NULL DEFAULT 0,
    ad_hoc_calls_remaining     INTEGER NOT NULL DEFAULT 5 CHECK (ad_hoc_calls_remaining >= 0),
    ad_hoc_reset_month         TEXT NOT NULL DEFAULT (strftime('%Y-%m', 'now')),
    reschedule_count_this_week INTEGER NOT NULL DEFAULT 0,
    reschedule_window_start    TEXT CHECK (reschedule_window_start GLOB '????-??-??T??:??:??.??????+00:00'),
    next_call_at               TEXT CHECK (next_call_at GLOB '????-??-??T??:??:??.??????+00:00'),
    paused_until               TEXT CHECK (paused_until GLOB '????-??-??T??:??:??.??????+00:00'),
    is_active                  INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    deleted_at                 TEXT CHECK (deleted_at GLOB '????-??-??T??:??:??.??????+00:00'),
    deleted_by                 TEXT,
    created_at                 TEXT NOT NULL
                               DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'))
                               CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00'),
    -- NULL: the server's SARVAM_LANGUAGE.
    language                   TEXT,
    -- On how many days a week the family means to ring.
    weekly_call_goal           INTEGER NOT NULL DEFAULT 3 CHECK (weekly_call_goal BETWEEN 1 AND 7)
) STRICT;

CREATE INDEX IF NOT EXISTS idx_parents_user_id ON parents (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS unique_active_parent_phone
    ON parents (phone_number) WHERE is_active = 1;

CREATE TABLE IF NOT EXISTS call_logs (
    id             TEXT PRIMARY KEY NOT NULL,
    parent_id      TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    status         TEXT NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'in-progress', 'processing', 'completed', 'failed')),
    attempt_count  INTEGER NOT NULL DEFAULT 1,
    is_ad_hoc      INTEGER NOT NULL DEFAULT 0 CHECK (is_ad_hoc IN (0, 1)),
    transcript     TEXT,
    summary        TEXT,
    extracted_data TEXT CHECK (json_valid(extracted_data)),
    recording_url  TEXT,
    failure_reason TEXT,
    -- When the retry or call back that follows this call is due. NULL: nothing is waiting.
    next_retry_at  TEXT CHECK (next_retry_at GLOB '????-??-??T??:??:??.??????+00:00'),
    created_at     TEXT NOT NULL
                   DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now'))
                   CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00')
) STRICT;

CREATE INDEX IF NOT EXISTS idx_call_logs_parent_created ON call_logs (parent_id, created_at DESC);
-- The minute sweep looks for open and due calls; neither may scan the whole history.
CREATE INDEX IF NOT EXISTS idx_call_logs_status_created ON call_logs (status, created_at);
CREATE INDEX IF NOT EXISTS idx_call_logs_next_retry
    ON call_logs (status, next_retry_at) WHERE next_retry_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS parent_dynamic_memory (
    parent_id                  TEXT PRIMARY KEY NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    call_count                 INTEGER NOT NULL DEFAULT 0,
    rolling_short_term_context TEXT NOT NULL DEFAULT '',
    last_call_at               TEXT CHECK (last_call_at GLOB '????-??-??T??:??:??.??????+00:00')
) STRICT;

CREATE TABLE IF NOT EXISTS parent_daily_metrics (
    id               TEXT PRIMARY KEY NOT NULL,
    parent_id        TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    date             TEXT NOT NULL CHECK (date GLOB '????-??-??'),
    mood_score       INTEGER,
    nutrition_score  INTEGER,
    medication_score REAL,
    sleep_score      INTEGER,
    concerns_count   INTEGER NOT NULL DEFAULT 0,
    vitality_score   INTEGER,
    raw_report       TEXT CHECK (json_valid(raw_report)),
    coverage_report  TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(coverage_report)),
    coverage_score   INTEGER,
    report_state     TEXT NOT NULL DEFAULT 'partial',
    UNIQUE (parent_id, date)
) STRICT;

-- The days the family says they talked with this person. One row a day, so that saying it twice,
-- or sending a request again, cannot count twice. The companion's calls are never in here.
CREATE TABLE IF NOT EXISTS family_calls (
    parent_id  TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    day        TEXT NOT NULL CHECK (day GLOB '????-??-??'),  -- on the parent's calendar
    created_at TEXT NOT NULL CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00'),
    PRIMARY KEY (parent_id, day)
) STRICT;

-- A check-in note in a family's reading language, made once. The English is on the call.
CREATE TABLE IF NOT EXISTS call_translations (
    call_log_id TEXT NOT NULL REFERENCES call_logs (id) ON DELETE CASCADE,
    language    TEXT NOT NULL,
    summary     TEXT NOT NULL,
    concerns    TEXT NOT NULL CHECK (json_valid(concerns)),
    created_at  TEXT NOT NULL CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00'),
    PRIMARY KEY (call_log_id, language)
) STRICT;

-- Characters each account has had translated on request, by UTC day: the daily limit.
CREATE TABLE IF NOT EXISTS translation_usage (
    user_id    TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day        TEXT NOT NULL CHECK (day GLOB '????-??-??'),
    characters INTEGER NOT NULL,
    PRIMARY KEY (user_id, day)
) STRICT;

-- A document a family sent to be read. The document itself is never stored.
CREATE TABLE IF NOT EXISTS prescriptions (
    id         TEXT PRIMARY KEY NOT NULL,
    parent_id  TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('prescription', 'lab_report')),
    status     TEXT NOT NULL CHECK (status IN ('reading', 'review', 'confirmed', 'failed')),
    job_id     TEXT,                            -- Sarvam's, to ask how it is going
    draft      TEXT CHECK (json_valid(draft)),  -- what was read; never used in a call
    created_at TEXT NOT NULL CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00'),
    -- what a second model read in the same photo, or why it did not: to compare with the draft
    second_reading TEXT CHECK (json_valid(second_reading))
) STRICT;

CREATE INDEX IF NOT EXISTS idx_prescriptions_parent ON prescriptions (parent_id, created_at DESC);

-- Written only when a family member confirms: the only medicines a call can ask about by name.
CREATE TABLE IF NOT EXISTS care_reminders (
    id              TEXT PRIMARY KEY NOT NULL,
    parent_id       TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    prescription_id TEXT NOT NULL REFERENCES prescriptions (id) ON DELETE CASCADE,
    kind            TEXT NOT NULL CHECK (kind IN ('medicine', 'follow_up')),
    title           TEXT NOT NULL,             -- the medicine, or what to follow up
    strength        TEXT NOT NULL DEFAULT '',  -- shown to the family, never said in a call
    slots           TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(slots)),  -- ["after_dinner"]
    starts_on       TEXT NOT NULL CHECK (starts_on GLOB '????-??-??'),
    ends_on         TEXT CHECK (ends_on GLOB '????-??-??')  -- NULL: no end. A follow-up's date.
) STRICT;

CREATE INDEX IF NOT EXISTS idx_care_reminders_parent ON care_reminders (parent_id);

-- A question of the family's for the next call: the one text they confirmed, never their voice.
CREATE TABLE IF NOT EXISTS family_questions (
    id              TEXT PRIMARY KEY NOT NULL,
    parent_id       TEXT NOT NULL REFERENCES parents (id) ON DELETE CASCADE,
    text            TEXT NOT NULL,
    language        TEXT NOT NULL,
    -- waiting: for the next call. had: two calls had it and at least one was never checked.
    -- answered. returned: two calls put it with no answer, or three never got to it.
    status          TEXT NOT NULL DEFAULT 'waiting'
                    CHECK (status IN ('waiting', 'had', 'answered', 'returned')),
    unanswered      INTEGER NOT NULL DEFAULT 0,
    call_id         TEXT REFERENCES call_logs (id) ON DELETE SET NULL,  -- the last call that had it
    counted_call_id TEXT,  -- the last call it was settled for, so that one counts once
    answer          TEXT,  -- the parent's own line
    answer_to       TEXT,  -- what the companion said just before it
    created_at      TEXT NOT NULL CHECK (created_at GLOB '????-??-??T??:??:??.??????+00:00'),
    unchecked       INTEGER NOT NULL DEFAULT 0,  -- calls that had it and were never checked
    unreached       INTEGER NOT NULL DEFAULT 0   -- calls that had it and never got to it
) STRICT;

CREATE INDEX IF NOT EXISTS idx_family_questions_parent ON family_questions (parent_id, created_at);

-- Pages each account has had read, by UTC day: the daily limit.
CREATE TABLE IF NOT EXISTS document_usage (
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    day     TEXT NOT NULL CHECK (day GLOB '????-??-??'),
    pages   INTEGER NOT NULL,
    PRIMARY KEY (user_id, day)
) STRICT;

CREATE TABLE IF NOT EXISTS system_controls (
    id                     TEXT PRIMARY KEY NOT NULL CHECK (id = 'communications'),
    communications_stopped INTEGER NOT NULL DEFAULT 0 CHECK (communications_stopped IN (0, 1)),
    reason                 TEXT NOT NULL,
    updated_at             TEXT NOT NULL
                           DEFAULT (strftime('%Y-%m-%dT%H:%M:%f000+00:00', 'now')),
    updated_by             TEXT NOT NULL
) STRICT;

INSERT INTO system_controls (id, communications_stopped, reason, updated_by)
VALUES ('communications', 0, 'Initial state', 'migration')
ON CONFLICT (id) DO NOTHING;

-- Independent of the account lifetime. Deleting an account cannot reopen enrollment.
CREATE TABLE IF NOT EXISTS owner_enrollment (
    id INTEGER PRIMARY KEY CHECK (id = 1)
) STRICT;

-- A single operator grant, never seeded, replaced or replenished on startup.
CREATE TABLE IF NOT EXISTS owner_call (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    binding TEXT NOT NULL,
    expires INTEGER NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('PREPARED','ARMED','CONSUMED','DISPATCHED','STOPPED')),
    release_sha TEXT NOT NULL DEFAULT '',
    attempt TEXT,
    claimed INTEGER
) STRICT;

-- Writes are serialised, so the count cannot be passed by two inserts at once.
CREATE TRIGGER IF NOT EXISTS trg_max_parents_per_user
BEFORE INSERT ON parents
WHEN (SELECT count(*) FROM parents WHERE user_id = NEW.user_id AND is_active = 1) >= 4
BEGIN
    SELECT RAISE(ABORT, 'A user may have a maximum of 4 parents.');
END;

CREATE TRIGGER IF NOT EXISTS trg_create_parent_memory
AFTER INSERT ON parents
BEGIN
    INSERT INTO parent_dynamic_memory (parent_id) VALUES (NEW.id)
    ON CONFLICT (parent_id) DO NOTHING;
END;
