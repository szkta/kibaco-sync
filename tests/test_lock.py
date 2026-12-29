"""二重起動を防ぐロックのテスト。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sync


class LockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock = Path(tmp.name) / "sync.lock"
        patch = mock.patch.object(sync, "LOCK_FILE", self.lock)
        patch.start()
        self.addCleanup(patch.stop)

    def test_free(self):
        self.assertTrue(sync._acquire_lock())
        self.assertEqual(self.lock.read_text(), str(os.getpid()))

    def test_running_then_killed(self):
        proc = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(proc.stdin.close)
        self.lock.write_text(str(proc.pid))
        self.assertFalse(sync._acquire_lock())
        proc.kill()
        proc.wait()
        self.assertTrue(sync._acquire_lock())

    def test_old(self):
        self.lock.write_text(str(os.getpid()))
        os.utime(self.lock, (0, 0))
        self.assertTrue(sync._acquire_lock())


if __name__ == "__main__":
    unittest.main()
