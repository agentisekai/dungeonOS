BEGIN;

-- Persistent bounded job queue for multi-dungeon orchestration (`dungeon_os`)
-- Safe for concurrent coordinators/workers via `FOR UPDATE SKIP LOCKED`.

CREATE TABLE IF NOT EXISTS dungeon_queue (
    job_id TEXT PRIMARY KEY,
    dungeon_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'QUEUED'
        CHECK (status IN ('QUEUED', 'RUNNING', 'PAUSED_CHECKPOINT', 'CLEARED', 'ANDON', 'FAILED')),
    priority INTEGER NOT NULL DEFAULT 100,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    worker_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 2,
    andon_reason TEXT,
    result_summary JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_dungeon_queue_ready
    ON dungeon_queue (priority ASC, created_at ASC)
    WHERE status = 'QUEUED';

-- Upgrade databases initialized before checkpoint pausing was introduced.
ALTER TABLE dungeon_queue DROP CONSTRAINT IF EXISTS dungeon_queue_status_check;
ALTER TABLE dungeon_queue ADD CONSTRAINT dungeon_queue_status_check
    CHECK (status IN ('QUEUED', 'RUNNING', 'PAUSED_CHECKPOINT', 'CLEARED', 'ANDON', 'FAILED'));

COMMIT;
