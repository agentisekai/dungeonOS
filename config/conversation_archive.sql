-- The conversation archive: every chat turn with Fox is saved here before it is shown as saved.
-- One table in the install's own database. Safe to run again.
CREATE TABLE IF NOT EXISTS public.provenance_events (
    event_id uuid DEFAULT gen_random_uuid() NOT NULL PRIMARY KEY,
    correlation_id uuid NOT NULL,
    parent_event_id uuid REFERENCES public.provenance_events(event_id),
    actor_node text NOT NULL,
    subsystem text NOT NULL,
    event_type text NOT NULL,
    subject_ref text NOT NULL,
    input_hash text,
    output_hash text,
    gate_verdict jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_provenance_correlation ON public.provenance_events USING btree (correlation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_provenance_subject ON public.provenance_events USING btree (subject_ref);
