"""Run independent implementation and tooling jobs. Never execute replies."""
import argparse
import json
import os
import time
from pathlib import Path

import batch
from forge08 import CONTRACT, FAMILIES, PLAIN, write

GROUPS = ("blocks", "assets", "tooling")
EXTRA = {
    "TuffShapes": ("tuff", "TUFF"),
    "CalciteShapes": ("calcite", "CALCITE"),
}
CHISELED = {"chiseled_tuff": "TUFF", "chiseled_tuff_bricks": "TUFF",
            "chiseled_packed_ice": "PACKED_ICE"}


def recipes():
    inputs = {"snow_bricks": "snow_block", "packed_ice_bricks": "packed_ice",
              "polished_calcite": "calcite", "polished_tuff": "tuff", "tuff_bricks": "tuff"}
    for full, stem, _ in FAMILIES.values():
        yield inputs[full], full, 1
        for shape in ("slab", "stairs", "wall"):
            yield inputs[full], stem + "_" + shape, 2 if shape == "slab" else 1
    for stem, _ in EXTRA.values():
        for shape in ("slab", "stairs", "wall"):
            yield stem, stem + "_" + shape, 2 if shape == "slab" else 1
    for name, base in CHISELED.items():
        yield base.lower(), name, 1


def prepare(root):
    root.mkdir(parents=True)
    tasks = []
    for cls, (stem, base) in EXTRA.items():
        prompt = CONTRACT + PLAIN + f"""
Implement {cls}. Register exactly {stem}_slab, {stem}_stairs and {stem}_wall via
c.add with literal IDs and lazy SlabBlock, StairBlock and WallBlock factories.
Copy properties from Blocks.{base} in each. Forge stairs use a supplier of the
vanilla base default state. Do not register the vanilla base. No overrides."""
        tasks.append(dict(id=cls, input=prompt, max_output_tokens=4096))
    tasks.append(dict(id="ChiseledBlocks", max_output_tokens=4096, input=CONTRACT + PLAIN +
                      " Implement ChiseledBlocks. Use one literal c.add per path and a lazy plain Block "
                      "with properties copied from the corresponding Blocks constant: " + json.dumps(CHISELED)))
    write(root / "blocks", tasks, "gpt-6.1-terra")
    ids = [name for _, name, _ in recipes()]
    spec = """Java 17 Forge 47.3.0 Minecraft 1.20.1 official mappings. Package com.oz_coden.anachronism.
Return only a JSON object mapping exactly BuildingTab and BuildingLoot to complete
Java source strings. No markdown. No other project classes. BuildingTab exposes
public static void add(BuildCreativeModeTabContentsEvent event, List<Block> blocks)
to append provided blocks in order only in CreativeModeTabs.BUILDING_BLOCKS.
BuildingLoot extends BlockLootSubProvider, public constructor accepting List<Block>,
copy defensively, override getKnownBlocks and generate. Drop self except SlabBlock
uses createSlabItemTable for double slabs. No event subscriptions, no IO, no reflection.
The caller supplies exactly these registered blocks after registration: """
    write(root / "assets", [dict(id="support", input=spec + json.dumps(ids),
                                 max_output_tokens=6144)], "gpt-6.3-astra")
    # Only the public interface and synthetic cases are sent, never user run data.
    spec = """Return JSON with exactly two keys pricing.py and test_pricing.py containing
complete Python 3.10 source strings. Standard library, unittest. No I/O, network or exec.
Implement a standalone module for simple-batch. Public function estimate(model: str,
usage: dict) -> decimal.Decimal for short Batch API requests. Strip optional -YYYY-MM-DD.
Unknown models raise KeyError. usage includes input_tokens and output_tokens (already
includes reasoning), optional input_tokens_details with cached_tokens, cache_write_tokens
and cache_write_tokens_details.ttl_30m_tokens and ttl_12h_tokens. Input total includes
hits and writes. Reject negative, noninteger, inconsistent counts or unknown write TTL.
Rates per million fresh/hit/output/30m/12h in USD:
gpt-6.3-astra 4/.2/20/5/10; gpt-6.2-sol 1/.05/5/1.25/2.5;
gpt-6.1-terra .5/.025/2.5/.625/1.25; gpt-6-luna .05/.005/.25/.0625/.125;
gpt-5.4-mini .375/.0375/2.25/no writes. Test Astra 3398 input with 3395
30m writes and 5030 output = 0.117587 USD, mixed TTLs, cached hits, invalid data."""
    write(root / "tooling", [dict(id="pricing", input=spec, max_output_tokens=6144)], "gpt-6.3-astra")
    dest = root / "data/anachronism/recipes"
    dest.mkdir(parents=True)
    for src, name, count in recipes():
        recipe = dict(type="minecraft:stonecutting", ingredient={"item": "minecraft:" + src},
                      result="anachronism:" + name, count=count)
        (dest / (name + "_from_stonecutting.json")).write_text(json.dumps(recipe, indent=2))
    print("29 stonecutting recipes prepared. Review the three input.jsonl files before submitting.")


def submit(root):
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY")
    for name in GROUPS:
        folder = root / name
        if (folder / "job").exists():
            continue
        if (folder / "attempt").exists():
            raise SystemExit(f"Check dashboard for uncertain submission: {name}")
        print(name, flush=True)
        batch.submit(folder)


def collect(folder):
    jid = (folder / "job").read_text().strip()
    job = batch.api("batches/" + jid)
    if job["input_file_id"] != (folder / "upload").read_text().strip():
        raise ValueError("Input file mismatch")
    print(folder.name, job["status"], job.get("request_counts"), flush=True)
    if job["status"] not in ("completed", "failed", "expired", "cancelled"):
        return False
    for kind in ("output", "error"):
        fid = job.get(kind + "_file_id")
        (folder / (kind + ".jsonl")).write_bytes(batch.api(f"files/{fid}/content") if fid else b"")
    batch.report(folder)
    if batch.verify(folder) or job["status"] != "completed":
        print("Incomplete; see error.jsonl and job errors", job.get("errors"))
        return "failed"
    return True


def wait(root):
    pending = list(GROUPS)
    failed = []
    while pending:
        for name in pending.copy():
            result = collect(root / name)
            if result == "failed":
                failed.append(name)
            if result:
                pending.remove(name)
        if pending:
            time.sleep(30)
    archive = root.with_suffix(".zip")
    with batch.staged_zip(archive) as z:
        for group in GROUPS:
            for file in ("input.jsonl", "output.jsonl", "error.jsonl"):
                z.write(root / group / file, group + "/" + file)
        for namespace in ("anachronism", "futurify"):
            for path in (root / "data" / namespace / "recipes").glob("*_from_stonecutting.json"):
                z.write(path, path.relative_to(root))
    print(archive)
    if failed:
        raise SystemExit("Failed groups: " + ", ".join(failed))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "submit", "wait"])
    p.add_argument("root", type=Path)
    p.add_argument("--confirm", action="store_true")
    args = p.parse_args()
    if args.action == "submit" and not args.confirm:
        p.error("Paid submission requires --confirm")
    {"prepare": prepare, "submit": submit, "wait": wait}[args.action](args.root)
