-- NamasteParent schema for Supabase. Safe to run more than once.
-- All writes go through the API (service role). Signed-in users may only read their own rows.

CREATE TABLE IF NOT EXISTS public.users (
    id           uuid PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
    name         text,
    email        text,
    phone_number text,
    age          integer,
    gender       text,
    deleted_at   timestamptz,
    deleted_by   uuid
);

CREATE TABLE IF NOT EXISTS public.parents (
    id                         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                    uuid NOT NULL REFERENCES public.users (id) ON DELETE CASCADE,
    name                       text NOT NULL,
    phone_number               text NOT NULL,
    child_name                 text NOT NULL DEFAULT '',
    age                        integer,
    gender                     text,
    medical_context            text NOT NULL DEFAULT '',
    takes_medications          boolean NOT NULL DEFAULT false,
    daily_call_time            text NOT NULL,
    call_frequency             text NOT NULL DEFAULT 'daily',
    timezone                   text NOT NULL DEFAULT 'Asia/Kolkata',
    verification_status        text NOT NULL DEFAULT 'pending',
    consent_confirmed_at       timestamptz,
    -- NULL means the parent has not been asked; calls are recorded only when true.
    allow_audio_recording      boolean DEFAULT NULL,
    call_count                 integer NOT NULL DEFAULT 0,
    ad_hoc_calls_remaining     integer NOT NULL DEFAULT 5 CHECK (ad_hoc_calls_remaining >= 0),
    ad_hoc_reset_month         text NOT NULL DEFAULT to_char(now() AT TIME ZONE 'utc', 'YYYY-MM'),
    reschedule_count_this_week integer NOT NULL DEFAULT 0,
    reschedule_window_start    timestamptz,
    next_call_at               timestamptz,
    paused_until               timestamptz,
    is_active                  boolean NOT NULL DEFAULT true,
    deleted_at                 timestamptz,
    deleted_by                 uuid,
    created_at                 timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_parents_user_id ON public.parents (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS unique_active_parent_phone
    ON public.parents (phone_number) WHERE is_active;

CREATE TABLE IF NOT EXISTS public.call_logs (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id      uuid NOT NULL REFERENCES public.parents (id) ON DELETE CASCADE,
    status         text NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending', 'in-progress', 'processing', 'completed', 'failed')),
    attempt_count  integer NOT NULL DEFAULT 1,
    is_ad_hoc      boolean NOT NULL DEFAULT false,
    transcript     text,
    summary        text,
    extracted_data jsonb,
    recording_url  text,
    created_at     timestamptz NOT NULL DEFAULT now()
);

-- Added after the table: ALTER keeps a second run of this file working on an older database.
ALTER TABLE public.call_logs ADD COLUMN IF NOT EXISTS failure_reason text;
-- When the retry or call back that follows this call is due. NULL: nothing is waiting.
ALTER TABLE public.call_logs ADD COLUMN IF NOT EXISTS next_retry_at timestamptz;
CREATE INDEX IF NOT EXISTS idx_call_logs_next_retry
    ON public.call_logs (next_retry_at) WHERE next_retry_at IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_call_logs_parent_created
    ON public.call_logs (parent_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_call_logs_status ON public.call_logs (status);

CREATE TABLE IF NOT EXISTS public.parent_dynamic_memory (
    parent_id                  uuid PRIMARY KEY REFERENCES public.parents (id) ON DELETE CASCADE,
    call_count                 integer NOT NULL DEFAULT 0,
    rolling_short_term_context text NOT NULL DEFAULT '',
    last_call_at               timestamptz
);

CREATE TABLE IF NOT EXISTS public.parent_daily_metrics (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id        uuid NOT NULL REFERENCES public.parents (id) ON DELETE CASCADE,
    date             date NOT NULL,
    mood_score       smallint,
    nutrition_score  smallint,
    medication_score real,
    sleep_score      smallint,
    concerns_count   smallint NOT NULL DEFAULT 0,
    vitality_score   integer,
    raw_report       jsonb,
    coverage_report  jsonb NOT NULL DEFAULT '{}'::jsonb,
    coverage_score   smallint,
    report_state     text NOT NULL DEFAULT 'partial',
    UNIQUE (parent_id, date)
);

CREATE TABLE IF NOT EXISTS public.system_controls (
    id                     text PRIMARY KEY CHECK (id = 'communications'),
    communications_stopped boolean NOT NULL DEFAULT false,
    reason                 text NOT NULL,
    updated_at             timestamptz NOT NULL DEFAULT now(),
    updated_by             text NOT NULL
);

INSERT INTO public.system_controls (id, communications_stopped, reason, updated_by)
VALUES ('communications', false, 'Initial state', 'migration')
ON CONFLICT (id) DO NOTHING;

-- Functions and triggers ------------------------------------------------------

CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    INSERT INTO public.users (id, email, name, phone_number)
    VALUES (
        NEW.id,
        NEW.email,
        COALESCE(NEW.raw_user_meta_data ->> 'full_name', NEW.raw_user_meta_data ->> 'name'),
        NEW.phone
    )
    ON CONFLICT (id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- Accounts created before this script ran.
INSERT INTO public.users (id, email, phone_number)
SELECT id, email, phone FROM auth.users
ON CONFLICT (id) DO NOTHING;

CREATE OR REPLACE FUNCTION public.enforce_max_parents()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    -- Serialise inserts per user so two requests cannot both pass the count.
    PERFORM 1 FROM public.users WHERE id = NEW.user_id FOR UPDATE;
    IF (SELECT count(*) FROM public.parents WHERE user_id = NEW.user_id AND is_active) >= 4 THEN
        RAISE EXCEPTION 'A user may have a maximum of 4 parents.' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_max_parents_per_user ON public.parents;
CREATE TRIGGER trg_max_parents_per_user
    BEFORE INSERT ON public.parents
    FOR EACH ROW EXECUTE FUNCTION public.enforce_max_parents();

CREATE OR REPLACE FUNCTION public.create_parent_memory()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
BEGIN
    INSERT INTO public.parent_dynamic_memory (parent_id) VALUES (NEW.id)
    ON CONFLICT (parent_id) DO NOTHING;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_create_parent_memory ON public.parents;
CREATE TRIGGER trg_create_parent_memory
    AFTER INSERT ON public.parents
    FOR EACH ROW EXECUTE FUNCTION public.create_parent_memory();

CREATE OR REPLACE FUNCTION public.increment_parent_call_count(
    p_parent_id uuid,
    p_new_context text
)
RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = '' AS $$
    UPDATE public.parent_dynamic_memory
    SET call_count = call_count + 1,
        rolling_short_term_context = p_new_context,
        last_call_at = now()
    WHERE parent_id = p_parent_id;
$$;

REVOKE ALL ON FUNCTION public.handle_new_user() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.enforce_max_parents() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.create_parent_memory() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.increment_parent_call_count(uuid, text)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.increment_parent_call_count(uuid, text) TO service_role;

-- Row level security ----------------------------------------------------------
-- No INSERT, UPDATE or DELETE policies on purpose: a client that could write directly could,
-- for example, reset its own call allowance.

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.parents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.call_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.parent_dynamic_memory ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.parent_daily_metrics ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.system_controls ENABLE ROW LEVEL SECURITY;

REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON
    public.users, public.parents, public.call_logs,
    public.parent_dynamic_memory, public.parent_daily_metrics
    FROM anon, authenticated;
REVOKE ALL ON public.system_controls FROM anon, authenticated;
GRANT SELECT ON
    public.users, public.parents, public.call_logs,
    public.parent_dynamic_memory, public.parent_daily_metrics
    TO authenticated;
GRANT ALL ON
    public.users, public.parents, public.call_logs,
    public.parent_dynamic_memory, public.parent_daily_metrics, public.system_controls
    TO service_role;

DROP POLICY IF EXISTS "owner can read" ON public.users;
CREATE POLICY "owner can read" ON public.users
    FOR SELECT USING ((SELECT auth.uid()) = id);

DROP POLICY IF EXISTS "owner can read" ON public.parents;
CREATE POLICY "owner can read" ON public.parents
    FOR SELECT USING ((SELECT auth.uid()) = user_id);

DROP POLICY IF EXISTS "owner can read" ON public.call_logs;
CREATE POLICY "owner can read" ON public.call_logs
    FOR SELECT USING (EXISTS (
        SELECT 1 FROM public.parents p
        WHERE p.id = call_logs.parent_id AND p.user_id = (SELECT auth.uid())
    ));

DROP POLICY IF EXISTS "owner can read" ON public.parent_dynamic_memory;
CREATE POLICY "owner can read" ON public.parent_dynamic_memory
    FOR SELECT USING (EXISTS (
        SELECT 1 FROM public.parents p
        WHERE p.id = parent_dynamic_memory.parent_id AND p.user_id = (SELECT auth.uid())
    ));

DROP POLICY IF EXISTS "owner can read" ON public.parent_daily_metrics;
CREATE POLICY "owner can read" ON public.parent_daily_metrics
    FOR SELECT USING (EXISTS (
        SELECT 1 FROM public.parents p
        WHERE p.id = parent_daily_metrics.parent_id AND p.user_id = (SELECT auth.uid())
    ));
