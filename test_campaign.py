import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from zipfile import ZipFile
import campaign as c


class CampaignTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "test"
        c.prepare(c.BASE / "plans/phase2.json", self.root)

    @patch.dict("os.environ", OPENAI_API_KEY="offline")
    def test_flow(self):
        paths = c.folders(self.root)
        self.assertEqual([len((p/"input.jsonl").read_bytes().splitlines()) for p in paths], [1,3,2,5,2])
        files = {}
        def api(url, body=None):
            if url == "files":
                fid = str(len(files))
                files[fid] = body
                return {"id": fid}
            if url == "batches":
                return {"id": body["input_file_id"]}
            fid = url.split("/")[1]
            if url.startswith("batches/"):
                return dict(status="completed", input_file_id=fid, output_file_id=fid)
            msg = dict(type="message", content=[dict(type="output_text", text="ok")])
            response = dict(status_code=200, body=dict(status="completed", output=[msg]))
            return c.batch.encode(dict(custom_id=json.loads(r)["custom_id"], response=response)
                                  for r in files[fid].splitlines())
        with patch("batch.api", side_effect=api):
            c.submit(self.root)
            c.submit(self.root)
            self.assertEqual(len(files), 5)
            c.poll(paths[0])
            self.assertFalse((paths[0]/"results.json").exists())
            c.wait(self.root)
        with ZipFile(self.root.with_suffix(".zip")) as z:
            self.assertEqual(len(z.namelist()), 15)

    def test_modified(self):
        (self.root/"14/input.jsonl").write_text("changed")
        with self.assertRaises(ValueError):
            c.folders(self.root)

    @patch.dict("os.environ", OPENAI_API_KEY="offline")
    def test_uncertain(self):
        (self.root/"10/attempt").touch()
        with patch("batch.api") as api, self.assertRaises(SystemExit):
            c.submit(self.root)
        api.assert_not_called()

    def test_failed_group_preserves_bundle(self):
        for folder in c.folders(self.root):
            (folder / "job").write_text("batch")
            (folder / "upload").write_text("f")
        with patch("batch.api", return_value=dict(status="failed", input_file_id="f")):
            with self.assertRaisesRegex(SystemExit, "Failed groups"):
                c.wait(self.root)
        self.assertTrue(self.root.with_suffix(".zip").exists())

    def test_embedded_sources(self):
        plan = self.root / "compact.json"
        root = self.root / "next"
        plan.write_text(json.dumps({"_sources": {"src/A.java": "内容", "B": "skip"},
            "36": [{"id":"demo", "input":"inspect", "include":["src/A.java"]}]}))
        c.prepare(plan, root)
        row = json.loads((root / "36/input.jsonl").read_bytes())
        self.assertEqual(row["body"]["input"], "inspect\n--- src/A.java ---\n内容")
        self.assertNotIn("include", row["body"])

    def test_invalid_embedded_references(self):
        plan = self.root / "bad.json"
        root = self.root / "next"
        for refs in [["batch.py"], ["A","A"], "A", [None]]:
            plan.write_text(json.dumps({"_sources":{"A":"test"},
                "36":[{"id":"bad", "input":"inspect", "include":refs}]}))
            with self.assertRaises(ValueError):
                c.prepare(plan, root)
            self.assertFalse(root.exists())
