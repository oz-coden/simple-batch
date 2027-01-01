"""Small file-based OpenAI Responses batch runner."""
import argparse
import hashlib
import tempfile
from contextlib import contextmanager
from zipfile import ZipFile, ZIP_DEFLATED
import json
import os
import re
import secrets
from pathlib import Path
from urllib.request import Request, urlopen

ENDPOINT = "/v1/responses"


def api(path, body=None):
    headers = {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}
    if isinstance(body, bytes):
        boundary = secrets.token_hex(24)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="purpose"\r\n\r\nbatch\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="tasks.jsonl"\r\n'
                'Content-Type: application/jsonl\r\n\r\n').encode() + body + f'\r\n--{boundary}--\r\n'.encode()
    elif body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    with urlopen(Request("https://api.openai.com/v1/" + path, body, headers), timeout=120) as r:
        return r.read() if path.endswith("/content") else json.load(r)


def encode(rows):
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()


def prepare(tasks, model):
    rows = {}
    for t in tasks:
        key = t["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key) or key in rows:
            raise ValueError(f"invalid or duplicate id: {key}")
        if not isinstance(t["input"], str) or not t["input"].strip():
            raise ValueError(key)
        rows[key] = dict(custom_id=key, method="POST", url=ENDPOINT,
                         body=dict(model=model, input=t["input"], max_output_tokens=t.get("max_output_tokens", 2048)))
    if not rows:
        raise ValueError("empty tasks")
    return encode(rows.values())


@contextmanager
def staged_zip(destination):
    # Publish only a closed archive, without overwriting existing files.
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "archive.zip"
        with ZipFile(path, "x", ZIP_DEFLATED) as z:
            yield z
        if os.name == "nt":
            os.rename(path, destination)
        else:
            os.link(path, destination)


def submit(run):
    payload = (run / "input.jsonl").read_bytes()
    with (run / "attempt").open("x") as marker:
        marker.write("Check dashboard before retrying.\n")
    (run / "input.sha256").write_text(hashlib.sha256(payload).hexdigest())
    fid = api("files", payload)["id"]
    (run / "upload").write_text(fid)
    job = api("batches", dict(input_file_id=fid, endpoint=ENDPOINT, completion_window="24h"))
    (run / "job").write_text(job["id"])
    print(job["id"])


def verify(run):
    payload = (run / "input.jsonl").read_bytes()
    stamp = run / "input.sha256"
    if stamp.exists() and stamp.read_text().strip() != hashlib.sha256(payload).hexdigest():
        raise ValueError(f"Input changed since submission: {run}")
    source = [json.loads(line) for line in payload.splitlines()]
    expected = {r["custom_id"]: r for r in source}
    results = {}
    for name in ("output", "error"):
        for line in (run / (name + ".jsonl")).read_bytes().splitlines():
            row = json.loads(line)
            key = row["custom_id"]
            if key not in expected or key in results:
                raise ValueError(f"unexpected or repeated result: {key}")
            response = row.get("response") or {}
            body = response.get("body") or {}
            parts = [c["text"] for m in body.get("output", []) if m["type"] == "message"
                     for c in m["content"] if c["type"] == "output_text"]
            ok = (name == "output" and not row.get("error") and response.get("status_code") == 200
                  and body.get("status") == "completed" and any(p.strip() for p in parts))
            results[key] = "\n".join(parts) if ok else None
    failed = [k for k in expected if not results.get(k)]
    (run / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf8")
    print(f"{len(expected)-len(failed)}/{len(expected)} OK", failed)
    return [expected[k] for k in failed]


def report(run):
    totals = {}
    for line in (run / "output.jsonl").read_bytes().splitlines():
        body = (json.loads(line).get("response") or {}).get("body") or {}
        usage = body.get("usage")
        if not usage:
            continue
        model = body.get("model", "unknown")
        counts = totals.setdefault(model, [0, 0, 0])
        counts[0] += usage["input_tokens"]
        counts[1] += usage["output_tokens"]
        counts[2] += (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
    for model, (inp, out, cached) in totals.items():
        print(f"{model}: input={inp} cached={cached} output={out} total={inp+out}")
        rates = {"gpt-5.4-mini": (0.375, 0.0375, 2.25),
                 "gpt-6-luna": (0.05, 0.005, 0.25),
                 "gpt-6.1-terra": (0.5, 0.025, 2.5),
                 "gpt-6.2-sol": (1, 0.05, 5),
                 "gpt-6.3-astra": (4, 0.2, 20)}
        name = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)
        if name in rates:
            fresh, hit, generated = rates[name]
            usd = ((inp-cached)*fresh + cached*hit + out*generated)/1_000_000
            print(f"Estimated batch USD {usd:.9f}")
    return totals


def export_java(run):
    failed = verify(run)
    results = json.loads((run / "results.json").read_bytes())
    dest = run / "review"
    dest.mkdir()
    for key, source in results.items():
        if not source:
            continue
        if (not re.fullmatch("[A-Z][a-zA-Z0-9]*", key)
                or key.upper() in {"CON", "PRN", "AUX", "NUL"}
                or re.fullmatch("(COM|LPT)[0-9]", key.upper())
                or not re.search(r"(?m)^package\s+experiment\s*;", source)
                or not re.search(r"\bpublic\s+(?:final\s+)?class\s+" + key + r"\b", source)
                or chr(96)*3 in source):
            print("Check format:", key)
            failed.append({"custom_id": key})
            continue
        with (dest / (key + ".java")).open("x", encoding="utf8") as file:
            file.write(source)
    return failed


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("prepare", "submit", "status", "collect", "verify", "repair", "report", "java"):
        s = sub.add_parser(cmd)
        s.add_argument("run", type=Path)
        if cmd == "prepare":
            s.add_argument("tasks", type=Path)
            s.add_argument("--model", required=True)
        if cmd == "submit":
            s.add_argument("--confirm", required=True, action="store_true")
        if cmd == "repair":
            s.add_argument("destination", type=Path)
            s.add_argument("--model")
    a = p.parse_args()
    run = a.run
    if a.cmd == "prepare":
        data = prepare(json.loads(a.tasks.read_bytes()), a.model)
        run.mkdir(parents=True)
        (run / "input.jsonl").write_bytes(data)
    elif a.cmd == "report":
        report(run)
        if verify(run):
            raise SystemExit(1)
    elif a.cmd == "java":
        if export_java(run):
            raise SystemExit(1)
    elif a.cmd == "submit":
        if not os.getenv("OPENAI_API_KEY"):
            p.error("set OPENAI_API_KEY")
        submit(run)
    elif a.cmd in ("status", "collect"):
        jid = (run / "job").read_text().strip()
        job = api("batches/" + jid)
        if job["input_file_id"] != (run / "upload").read_text().strip():
            p.error("input file mismatch")
        print(job["status"], job.get("request_counts"), job.get("errors"))
        if a.cmd == "collect":
            if job["status"] not in ("completed", "expired", "cancelled", "failed"):
                p.error("job still active")
            for name in ("output", "error"):
                fid = job.get(name + "_file_id")
                (run / (name + ".jsonl")).write_bytes(api(f"files/{fid}/content") if fid else b"")
    else:
        failed = verify(run)
        if failed and a.cmd == "repair":
            if a.model:
                for row in failed:
                    row["body"]["model"] = a.model
            a.destination.mkdir(parents=True)
            (a.destination / "input.jsonl").write_bytes(encode(failed))
        elif failed:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
