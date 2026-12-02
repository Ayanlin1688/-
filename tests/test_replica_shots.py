"""Tests for the replica_shots table and repository methods."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from core.replica_repository import ReplicaRepository


class ReplicaShotsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.repository = ReplicaRepository(self.root / 'projects.sqlite3')
        self.project = self.repository.create(title='多镜项目')

    def tearDown(self):
        self.repository.close()
        self.temporary.cleanup()

    def test_table_created_with_expected_columns(self):
        with self.repository._connection() as connection:
            columns = [row[1] for row in connection.execute('PRAGMA table_info(replica_shots)').fetchall()]
        expected = {
            'id', 'project_id', 'shot_index', 'start', 'duration', 'status',
            'task_id', 'result_path', 'error', 'updated_at',
        }
        self.assertTrue(expected.issubset(set(columns)))

    def test_replace_shots_then_list_ordered_by_index(self):
        shots = [
            dict(index=1, start=5.0, duration=2.5),
            dict(index=0, start=0.0, duration=5.0),
            dict(index=2, start=7.5, duration=3.0),
        ]
        self.repository.replace_shots(self.project['id'], shots)
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual([shot['shot_index'] for shot in listed], [0, 1, 2])
        self.assertEqual(listed[0]['status'], 'draft')
        self.assertEqual(listed[1]['start'], 5.0)
        self.assertEqual(listed[2]['duration'], 3.0)

    def test_replace_shots_removes_previous_rows(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=1.0, duration=2.0)])
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]['start'], 1.0)

    def test_replace_shots_rejects_unknown_project(self):
        with self.assertRaises(ValueError):
            self.repository.replace_shots('missing-project', [dict(index=0, start=0.0, duration=1.0)])

    def test_replace_shots_rejects_duplicate_index_in_batch(self):
        with self.assertRaises(ValueError):
            self.repository.replace_shots(self.project['id'], [
                dict(index=0, start=0.0, duration=1.0),
                dict(index=0, start=1.0, duration=1.0),
            ])

    def test_claim_shot_from_draft_moves_to_submitting(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.assertTrue(self.repository.claim_shot(self.project['id'], 0))
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual(listed[0]['status'], 'submitting')

    def test_claim_shot_from_failed_moves_to_submitting(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.repository.update_shot(self.project['id'], 0, status='failed')
        self.assertTrue(self.repository.claim_shot(self.project['id'], 0))
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual(listed[0]['status'], 'submitting')

    def test_claim_shot_rejects_when_not_draft_or_failed(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.repository.claim_shot(self.project['id'], 0)
        self.assertFalse(self.repository.claim_shot(self.project['id'], 0))

    def test_claim_shot_missing_row_returns_false(self):
        self.assertFalse(self.repository.claim_shot(self.project['id'], 99))

    def test_record_shot_task_sets_queued_and_task_id(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.repository.claim_shot(self.project['id'], 0)
        self.assertTrue(self.repository.record_shot_task(self.project['id'], 0, 'task-123'))
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual(listed[0]['status'], 'queued')
        self.assertEqual(listed[0]['task_id'], 'task-123')

    def test_update_shot_arbitrary_fields(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.assertTrue(self.repository.update_shot(
            self.project['id'], 0, status='succeeded', result_path='out.mp4', error=''))
        listed = self.repository.list_shots(self.project['id'])
        self.assertEqual(listed[0]['status'], 'succeeded')
        self.assertEqual(listed[0]['result_path'], 'out.mp4')

    def test_update_shot_rejects_invalid_status(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        with self.assertRaises(ValueError):
            self.repository.update_shot(self.project['id'], 0, status='not-a-status')

    def test_update_shot_rejects_unknown_field(self):
        self.repository.replace_shots(self.project['id'], [dict(index=0, start=0.0, duration=1.0)])
        with self.assertRaises(ValueError):
            self.repository.update_shot(self.project['id'], 0, bogus_field='x')

    def test_update_shot_missing_row_returns_false(self):
        self.assertFalse(self.repository.update_shot(self.project['id'], 99, status='failed'))

    def test_recoverable_shots_returns_only_in_flight_statuses(self):
        other = self.repository.create(title='第二项目')
        self.repository.replace_shots(self.project['id'], [
            dict(index=0, start=0.0, duration=1.0),
            dict(index=1, start=1.0, duration=1.0),
            dict(index=2, start=2.0, duration=1.0),
        ])
        self.repository.replace_shots(other['id'], [dict(index=0, start=0.0, duration=1.0)])
        self.repository.claim_shot(self.project['id'], 0)
        self.repository.claim_shot(self.project['id'], 1)
        self.repository.record_shot_task(self.project['id'], 1, 'task-1')
        self.repository.update_shot(self.project['id'], 2, status='succeeded')
        self.repository.claim_shot(other['id'], 0)
        recoverable = self.repository.recoverable_shots()
        statuses = {(row['project_id'], row['shot_index']): row['status'] for row in recoverable}
        self.assertEqual(statuses[(self.project['id'], 0)], 'submitting')
        self.assertEqual(statuses[(self.project['id'], 1)], 'queued')
        self.assertEqual(statuses[(other['id'], 0)], 'submitting')
        self.assertNotIn((self.project['id'], 2), statuses)

    def test_unique_constraint_on_project_and_shot_index(self):
        with self.repository._connection() as connection:
            with self.assertRaises(sqlite3.IntegrityError):
                with connection:
                    connection.execute(
                        "INSERT INTO replica_shots(project_id, shot_index, start, duration, status, updated_at) "
                        "VALUES(?,?,?,?,'draft',?)",
                        (self.project['id'], 0, 0.0, 1.0, '2024-01-01'))
                    connection.execute(
                        "INSERT INTO replica_shots(project_id, shot_index, start, duration, status, updated_at) "
                        "VALUES(?,?,?,?,'draft',?)",
                        (self.project['id'], 0, 1.0, 1.0, '2024-01-01'))


if __name__ == '__main__':
    unittest.main()
