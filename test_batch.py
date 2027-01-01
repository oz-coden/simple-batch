import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batch


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = Path(tmp.name)
        self.tasks = json.loads(Path("examples/recipes.json").read_bytes())
        (self.run_dir / "input.jsonl").write_bytes(batch.prepare(self.tasks, "mock"))

    def test_duplicate_input(self):
        with self.assertRaises(ValueError):
            batch.prepare(self.tasks * 2, "mock")

    @patch("batch.api")
    def test_submit_once(self, api):
        api.side_effect = [{"id": "file_test"}, {"id": "batch_test"}]
        batch.submit(self.run_dir)
        with self.assertRaises(FileExistsError):
            batch.submit(self.run_dir)
        self.assertEqual(api.call_count, 2)

    def test_results(self):
        def result(key):
            message = dict(type="message", content=[dict(type="output_text", text=key)])
            body = dict(status="completed", output=[message])
            return dict(custom_id=key, response=dict(status_code=200, body=body))

        out = self.run_dir / "output.jsonl"
        err = self.run_dir / "error.jsonl"
        err.write_bytes(b"")
        out.write_bytes(batch.encode([result("ice"), result("snow")]))
        self.assertEqual(batch.verify(self.run_dir), [])
        out.write_bytes(batch.encode([result("ice")]))
        self.assertEqual(batch.verify(self.run_dir)[0]["custom_id"], "snow")
        err.write_bytes(batch.encode([dict(custom_id="snow", error="timeout")]))
        self.assertEqual(len(batch.verify(self.run_dir)), 1)
        err.write_bytes(batch.encode([result("ice")]))
        with self.assertRaises(ValueError):
            batch.verify(self.run_dir)
