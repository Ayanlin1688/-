"""Regression coverage for replica project archive persistence."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.replica_repository import ReplicaRepository


class ReplicaArchiveTests(unittest.TestCase):
    def test_old_database_migrates_and_archive_round_trip_persists(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'replica.sqlite3'
            connection = sqlite3.connect(path)
            connection.executescript(
                """
                CREATE TABLE replica_projects (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL,
                    reference_video_path TEXT NOT NULL DEFAULT '',
                    product_images_json TEXT NOT NULL DEFAULT '[]',
                    prompt TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '',
                    ratio TEXT NOT NULL DEFAULT '16:9', duration INTEGER NOT NULL DEFAULT 5,
                    resolution TEXT NOT NULL DEFAULT '720p', language TEXT NOT NULL DEFAULT 'zh-CN',
                    task_id TEXT NOT NULL DEFAULT '', result_path TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    last_progress REAL NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT '',
                    result_url TEXT NOT NULL DEFAULT '', task_history_json TEXT NOT NULL DEFAULT '[]',
                    claim_token TEXT NOT NULL DEFAULT ''
                );
                INSERT INTO replica_projects(
                    id,title,status,created_at,updated_at
                ) VALUES ('legacy-id','旧项目','draft','2026-12-18T00:00:00+00:00','2026-12-18T00:00:00+00:00');
                """
            )
            connection.commit()
            connection.close()

            repository = ReplicaRepository(path)
            self.assertEqual(repository.get('legacy-id').get('archived'), 0)
            self.assertTrue(repository.archive('legacy-id'))
            self.assertEqual(repository.get('legacy-id').get('archived'), 1)
            self.assertEqual(repository.list_projects(include_archived=False), [])
            self.assertEqual(repository.list_projects(include_archived=True)[0]['id'], 'legacy-id')
            self.assertTrue(repository.restore('legacy-id'))
            self.assertEqual(repository.get('legacy-id').get('archived'), 0)
            self.assertEqual(repository.list_projects(include_archived=False)[0]['id'], 'legacy-id')


if __name__ == '__main__':
    unittest.main()
