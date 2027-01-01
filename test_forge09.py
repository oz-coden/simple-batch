import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import forge09 as f


class RunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "09"
        f.prepare(self.root)

    def test_recipes(self):
        paths = list(self.root.rglob("*_from_stonecutting.json"))
        self.assertEqual(len(paths), 29)
        recipes = [json.loads(p.read_bytes()) for p in paths]
        self.assertTrue(all(r["result"].startswith("anachronism:") for r in recipes))
        self.assertEqual(len({r["result"] for r in recipes}), 29)
        self.assertEqual(sum(r["count"] == 2 for r in recipes), 7)
        self.assertTrue(all(r["ingredient"]["item"].startswith("minecraft:") for r in recipes))

    @patch.dict(os.environ, OPENAI_API_KEY="mock")
    @patch("batch.api")
    def test_uncertain(self, api):
        api.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            f.submit(self.root)
        with self.assertRaises(SystemExit):
            f.submit(self.root)
        self.assertEqual(api.call_count, 1)

    @patch.dict(os.environ, OPENAI_API_KEY="mock")
    @patch("forge09.time.sleep")
    @patch("batch.api")
    def test_resume(self, api, sleep):
        calls = []
        def respond(path, body=None):
            calls.append(path)
            if path == "files":
                return {"id": "f"}
            if path == "batches":
                return {"id": "b"}
            if path == "batches/b":
                state = "in_progress" if calls.count(path) == 1 else "completed"
                return dict(input_file_id="f", status=state, output_file_id="out")
            self.assertEqual(path, "files/out/content")
            group = ["assets", "tooling", "blocks"][calls.count(path)-1]
            rows = (self.root / group / "input.jsonl").read_bytes().splitlines()
            msg = dict(type="message", content=[dict(type="output_text", text="mock")])
            response = dict(status_code=200, body=dict(status="completed", output=[msg]))
            return f.batch.encode(dict(custom_id=json.loads(r)["custom_id"], response=response)
                                  for r in rows)
        api.side_effect = respond
        f.submit(self.root)
        f.submit(self.root)
        self.assertEqual(calls.count("batches"), 3)
        f.wait(self.root)
        sleep.assert_called_once_with(30)
        with ZipFile(self.root.with_suffix(".zip")) as z:
            self.assertEqual(len(z.namelist()), 38)
            self.assertNotIn("blocks/job", z.namelist())
