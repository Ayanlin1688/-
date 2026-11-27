"""Safety checks for replica history storage accounting."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ui.pages.history_page import HistoryPage


class ReplicaDirectoryStorageTests(unittest.TestCase):
    def test_skips_junction_child_without_creating_a_windows_junction(self):
        with tempfile.TemporaryDirectory() as temporary:
            project_dir = Path(temporary) / 'project'
            junction_dir = project_dir / 'external-media'
            junction_dir.mkdir(parents=True)
            (project_dir / 'owned.mp4').write_bytes(b'owned')
            (junction_dir / 'external.mp4').write_bytes(b'external')

            def mocked_is_junction(path):
                return path == junction_dir

            with patch.object(type(project_dir), 'is_junction', mocked_is_junction,
                              create=True):
                size = HistoryPage._replica_directory_size(project_dir)

            self.assertEqual(size, len(b'owned'))

    def test_skips_project_directory_when_it_is_a_junction(self):
        with tempfile.TemporaryDirectory() as temporary:
            project_dir = Path(temporary) / 'project'
            project_dir.mkdir()
            (project_dir / 'owned.mp4').write_bytes(b'owned')

            def mocked_is_junction(path):
                return path == project_dir

            with patch.object(type(project_dir), 'is_junction', mocked_is_junction,
                              create=True):
                size = HistoryPage._replica_directory_size(project_dir)

            self.assertEqual(size, 0)


if __name__ == '__main__':
    unittest.main()
