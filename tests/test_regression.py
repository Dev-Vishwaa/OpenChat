from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from verification import regression


class Regression(unittest.TestCase):
    def test_only_source_edits_count(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name in ("frontend","backend","output"):
                (root/name).mkdir()
            before=regression.snapshot(root)
            for name in ("backend/.env","output/app.js","backend/chat.json"):
                (root/name).write_text("synthetic")
            self.assertEqual(regression.snapshot(root),before)
            (root/"frontend/app.js").write_text("change")
            self.assertNotEqual(regression.snapshot(root),before)

    def test_coalescing_and_second_change(self):
        run=Mock(return_value={"backend":{"status":"passed"}})
        save=Mock()
        scan=Mock(side_effect=[1,2,3,3,4,4,4,StopIteration()])
        with self.assertRaises(StopIteration):
            regression.watch(scan,run,save,lambda _:None)
        self.assertEqual(run.call_count,2)
        self.assertEqual(save.call_count,4)
