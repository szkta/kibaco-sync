"""新しい版の確認のテスト（GitHub には接続しない）。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import updates


class UpdateTest(unittest.TestCase):
    def check(self, tag, current="v1.2.0"):
        res = mock.Mock(json=lambda: {"tag_name": tag})
        with mock.patch("requests.get", return_value=res), mock.patch.object(updates, "VERSION", current):
            return updates.newer_version()

    def test_compare(self):
        self.assertEqual(self.check("v1.10.0"), "v1.10.0")
        for tag in ("v1.2.0", "v1.1.9", "", "beta"):
            self.assertIsNone(self.check(tag))

    def test_offline(self):
        with mock.patch("requests.get", side_effect=OSError):
            self.assertIsNone(updates.newer_version())

    def test_notify_once(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(updates, "UPDATE_STATE", Path(tmp) / "s.json"), \
                mock.patch.object(updates, "newer_version", return_value="v2.0.0") as check, \
                mock.patch.object(updates.time, "time", return_value=1e6) as now:
            self.assertEqual(updates.version_to_notify(), "v2.0.0")
            self.assertIsNone(updates.version_to_notify())
            self.assertEqual(check.call_count, 1)  # 1 日以内は調べない
            now.return_value += 2 * 86400
            self.assertIsNone(updates.version_to_notify())  # 同じ版は 1 回だけ
            check.return_value = "v2.0.1"
            now.return_value += 2 * 86400
            self.assertEqual(updates.version_to_notify(), "v2.0.1")


if __name__ == "__main__":
    unittest.main()
