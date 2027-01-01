"""Prepare and track independent Astra batches from a JSON plan."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time

import batch

BASE = Path(__file__).resolve().parent
PUBLIC = {"batch.py", "campaign.py", "forge09.py"}
END = {"completed", "failed", "expired", "cancelled"}


def prepare(plan, root):
    payloads = {}
    groups = json.loads(plan.read_bytes())
    # Shared text is embedded in the plan. Labels never resolve to local files.
    sources = groups.pop("_sources", {})
    if not groups or not isinstance(sources, dict) or not all(
        isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_./-]+", k)
        for k, v in sources.items()
    ):
        raise ValueError("Invalid campaign or embedded sources")
    for name, tasks in groups.items():
        if not re.fullmatch("[0-9]{2,4}", name):
            raise ValueError(name)
        for task in tasks:
            refs = task.pop("include", [])
            if not isinstance(refs, list) or not all(
                isinstance(key, str) and key in sources for key in refs
            ) or len(set(refs)) != len(refs):
                raise ValueError(f"Invalid source references in {task['id']}")
            for key in refs:
                task["input"] += f"\n--- {key} ---\n{sources[key]}"
            for file in task.pop("public_sources", []):
                if file not in PUBLIC or (BASE / file).is_symlink():
                    raise ValueError(file)
                source = (BASE / file).read_text(encoding="utf8")
                task["input"] += f"\n--- {file} ---\n{source}"
        payloads[name] = batch.prepare(tasks, "gpt-6.3-astra")
        print(name, len(tasks), len(payloads[name]), "bytes")
    root.mkdir(parents=True)
    checks = {}
    for name, data in payloads.items():
        (root / name).mkdir()
        (root / name / "input.jsonl").write_bytes(data)
        checks[name] = hashlib.sha256(data).hexdigest()
    (root / "manifest.json").write_text(json.dumps(checks))


def folders(root):
    paths = []
    for name, digest in json.loads((root / "manifest.json").read_bytes()).items():
        if not re.fullmatch("[0-9]{2,4}", name):
            raise ValueError(name)
        path = root / name
        if hashlib.sha256((path / "input.jsonl").read_bytes()).hexdigest() != digest:
            raise ValueError(f"Modified input: {path}")
        paths.append(path)
    return paths


def submit(root):
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY")
    for path in folders(root):
        if (path / "job").exists():
            continue
        if (path / "attempt").exists():
            raise SystemExit(f"Check dashboard before retry: {path}")
        print(path, flush=True)
        batch.submit(path)


def poll(path, download=False):
    if not (path / "job").exists():
        print(path, "check dashboard" if (path / "attempt").exists() else "not submitted")
        return False
    job = batch.api("batches/" + (path / "job").read_text().strip())
    if job["input_file_id"] != (path / "upload").read_text().strip():
        raise ValueError(f"Upload mismatch: {path}")
    print(path, job["status"], job.get("request_counts"), flush=True)
    if not download or job["status"] not in END:
        return False
    for kind in ("output", "error"):
        fid = job.get(kind + "_file_id")
        data = batch.api(f"files/{fid}/content") if fid else b""
        (path / (kind + ".jsonl")).write_bytes(data)
    batch.report(path)
    if batch.verify(path) or job["status"] != "completed":
        print(path, "review failures", job.get("errors"))
        return "failed"
    return True


def wait(root):
    paths = folders(root)
    if not all((p / "job").exists() for p in paths):
        raise SystemExit("Finish submission first")
    pending = paths[:]
    failed = []
    while pending:
        for path in pending.copy():
            result = poll(path, True)
            if result == "failed":
                failed.append(path.name)
            if result:
                pending.remove(path)
        if pending:
            time.sleep(30)
    archive = root.parent / (root.name + ".zip")
    with batch.staged_zip(archive) as z:
        for path in paths:
            for name in ("input.jsonl", "output.jsonl", "error.jsonl"):
                z.write(path / name, path.name + "/" + name)
    print(archive)
    if failed:
        raise SystemExit("Failed groups: " + ", ".join(failed))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "submit", "status", "wait"])
    p.add_argument("root", type=Path)
    p.add_argument("--plan", type=Path, default=BASE / "plans/phase2.json")
    p.add_argument("--confirm", action="store_true")
    args = p.parse_args()
    if args.action == "prepare":
        prepare(args.plan, args.root)
    elif args.action == "submit":
        if not args.confirm:
            p.error("Paid submission requires --confirm")
        submit(args.root)
    elif args.action == "status":
        for folder in sorted(args.root.rglob("input.jsonl")):
            poll(folder.parent)
    else:
        wait(args.root)
