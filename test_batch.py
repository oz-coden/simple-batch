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

    def test_java(self):
        tasks = json.loads(Path("examples/forge.json").read_bytes())
        self.assertEqual(len(tasks), 10)
        (self.run_dir / "input.jsonl").write_bytes(batch.prepare(tasks, "mock"))
        rows = []
        for t in tasks:
            text = "package experiment; public class " + t["id"] + " {}"
            message = dict(type="message", content=[dict(type="output_text", text=text)])
            body = dict(status="completed", output=[message], model="mock",
                        usage=dict(input_tokens=1, output_tokens=2))
            rows.append(dict(custom_id=t["id"], response=dict(status_code=200, body=body)))
        (self.run_dir / "output.jsonl").write_bytes(batch.encode(rows))
        (self.run_dir / "error.jsonl").write_bytes(b"")
        self.assertEqual(batch.report(self.run_dir)["mock"], [10, 20, 0])
        self.assertEqual(batch.export_java(self.run_dir), [])
        self.assertEqual(len(list((self.run_dir / "review").glob("*.java"))), 10)
        with self.assertRaises(FileExistsError):
            batch.export_java(self.run_dir)

    def test_forge04(self):
        import forge04
        root = self.run_dir / "04"
        forge04.prepare(root)
        recipes = dict(forge04.recipes())
        self.assertEqual(len(recipes), 6)
        regs = "".join(f'r.register("{k}", value);' for k in recipes)
        module = {k: "package experiment; public class " + k + " {" + regs + "}"
                  for k in forge04.CLASSES}
        forge04.validate(module, recipes)
        for name, answers in [("java", {"module": module}), ("recipes", recipes)]:
            folder = root / name
            rows = []
            for key, value in answers.items():
                msg = dict(type="message", content=[dict(type="output_text", text=json.dumps(value))])
                body = dict(status="completed", output=[msg])
                rows.append(dict(custom_id=key, response=dict(status_code=200, body=body)))
            (folder / "output.jsonl").write_bytes(batch.encode(rows))
            (folder / "error.jsonl").touch()
        forge04.check(root)
        self.assertEqual(len(list((root / "review").rglob("*.java"))), 3)
        module["BrickItems"] = module["BrickItems"].replace("snow_bricks", "bad")
        with self.assertRaises(ValueError):
            forge04.validate(module, recipes)
        recipes["snow_bricks"]["result"]["count"] = 1
        with self.assertRaisesRegex(ValueError, "Recipe mismatch"):
            forge04.validate(module, recipes)

    def test_audit_handoff(self):
        import forge08
        root = self.run_dir / "08"
        forge08.prepare(root)
        for folder, count in [("terra", 5), ("astra", 1)]:
            path = root / folder
            rows = []
            for line in (path / "input.jsonl").read_bytes().splitlines():
                key = json.loads(line)["custom_id"]
                def src(cls):
                    return "package com.oz_coden.anachronism; public class " + cls + " {}"
                text = json.dumps({c: src(c) for c in ("Anachronism", "BrickCatalog")}) if key == "core" else src(key)
                msg = dict(type="message", content=[dict(type="output_text", text=text)])
                body = dict(status="completed", output=[msg])
                rows.append(dict(custom_id=key, response=dict(status_code=200, body=body)))
            self.assertEqual(len(rows), count)
            (path / "output.jsonl").write_bytes(batch.encode(rows[::-1]))
            (path / "error.jsonl").touch()
        with patch("batch.api") as api:
            forge08.audit(root)
            api.assert_not_called()
        self.assertEqual(len(list((root / "review").glob("*.java"))), 7)
        body = json.loads((root / "audit/input.jsonl").read_bytes())["body"]
        self.assertEqual(body["model"], "gpt-6.3-astra")
        self.assertIn("public class SnowBricks", body["input"])
        with self.assertRaises(FileExistsError):
            forge08.audit(root)

    @patch("batch.api")
    def test_changed_prompt_same_id(self, api):
        api.side_effect = [{"id": "f"}, {"id": "b"}]
        batch.submit(self.run_dir)
        (self.run_dir / "input.jsonl").write_bytes(batch.prepare(self.tasks, "different"))
        with self.assertRaisesRegex(ValueError, "Input changed"):
            batch.verify(self.run_dir)

    def test_zip_interruption(self):
        archive = self.run_dir / "results.zip"
        with self.assertRaises(KeyboardInterrupt):
            with batch.staged_zip(archive):
                raise KeyboardInterrupt
        self.assertFalse(archive.exists())
        with batch.staged_zip(archive) as z:
            z.writestr("test", "ok")
        with self.assertRaises(FileExistsError):
            with batch.staged_zip(archive):
                pass

    def test_report_write_premium(self):
        details = dict(cache_write_tokens=3395, cache_write_tokens_details=dict(ttl_30m_tokens=3395))
        usage = dict(input_tokens=3398, output_tokens=5030, input_tokens_details=details)
        body = dict(model="gpt-6.3-astra", usage=usage)
        (self.run_dir / "output.jsonl").write_bytes(batch.encode([dict(response=dict(body=body))]))
        with patch("builtins.print") as show:
            batch.report(self.run_dir)
            show.assert_any_call("Estimated batch USD 0.1175870000")
