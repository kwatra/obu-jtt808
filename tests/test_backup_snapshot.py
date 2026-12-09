from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from deploy.aws.dashboard import remote_release


class SnapshotBackupTests(unittest.TestCase):
    def test_backup_finishes_with_consistent_rows_while_wal_writes_continue(self):
        steps = []
        test = self
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.sqlite3"
            with closing(sqlite3.connect(path)) as writer:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("CREATE TABLE samples(id INTEGER PRIMARY KEY, payload BLOB)")
                writer.executemany("INSERT INTO samples(payload) VALUES (?)",
                                   [(b"x" * 4096,)] * 512)
                writer.commit()

                class ConcurrentSource(sqlite3.Connection):
                    def backup(self, target, **kwargs):
                        def progress(status, remaining, total):
                            steps.append(remaining)
                            test.assertLessEqual(len(steps), 8,
                                                 "Concurrent writes restarted the backup")
                            writer.execute("INSERT INTO samples(payload) VALUES (?)", (b"new",))
                            writer.commit()

                        return super().backup(target, progress=progress, **kwargs)

                with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True,
                                             factory=ConcurrentSource)) as source, \
                        closing(sqlite3.connect(":memory:")) as target:
                    source.execute("PRAGMA query_only=ON")
                    remote_release.snapshot_backup(source, target)
                    self.assertGreater(len(steps), 1)
                    self.assertEqual(steps[-1], 0)
                    self.assertEqual(target.execute("SELECT COUNT(*) FROM samples").fetchone()[0], 512)
                    self.assertEqual(writer.execute("SELECT COUNT(*) FROM samples").fetchone()[0],
                                     512 + len(steps))
                    self.assertFalse(source.in_transaction)

    def test_failed_copy_releases_the_read_snapshot_and_propagates_error(self):
        class FailingSource(sqlite3.Connection):
            def backup(self, target, **kwargs):
                raise OSError("synthetic backup write failure")

        with closing(sqlite3.connect(":memory:", factory=FailingSource)) as source, \
                closing(sqlite3.connect(":memory:")) as target:
            source.execute("CREATE TABLE samples(id INTEGER)")
            with self.assertRaisesRegex(OSError, "synthetic backup write failure"):
                remote_release.snapshot_backup(source, target)
            self.assertFalse(source.in_transaction)


if __name__ == "__main__":
    unittest.main()
