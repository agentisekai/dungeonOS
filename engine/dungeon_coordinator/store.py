"""Persistent queue isolated from legacy boards and other Dungeon OS jobs."""
from __future__ import annotations
import json
from pathlib import Path
import re

from dsh.queue import DungeonJob, PostgresQueueStore


class RunnerStore(PostgresQueueStore):
    def __init__(self, config):
        super().__init__(dbname=config['database'])
        self.schema = config['schema']
        if not re.fullmatch(r'[a-z][a-z0-9_]{0,62}', self.schema):
            raise ValueError('Invalid runner schema')
        self.kernel_root = Path(config['kernel_root'])

    def _exec_sql(self, sql):
        return super()._exec_sql(f'SET search_path TO {self.schema}; ' + sql)

    def ensure_schema(self, schema_path=None):
        sql = (schema_path or self.kernel_root / 'infra/sql/002_dungeon_queue.sql').read_text()
        super()._exec_sql(f'CREATE SCHEMA IF NOT EXISTS {self.schema}')
        self._exec_sql(sql)

    def list_jobs(self):
        rows = self._exec_sql("SELECT COALESCE(json_agg(t), '[]') FROM (SELECT * FROM dungeon_queue ORDER BY created_at DESC LIMIT 100) t")
        return json.loads(rows)

    def recover_interrupted(self):
        """Only the service holding the runtime lease may park orphaned work."""
        self._exec_sql("UPDATE dungeon_queue SET status='PAUSED_CHECKPOINT', worker_id=NULL, payload=jsonb_set(payload,'{pause_at_checkpoint}','true'::jsonb,true), andon_reason='WORKER_RESTARTED: resume from the last verified checkpoint' WHERE status='RUNNING'")
