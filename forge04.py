"""Offline preparation and review of a two-model Forge experiment."""
import argparse
import json
from pathlib import Path
import re

import batch

CLASSES = ("BrickMod", "BrickBlocks", "BrickItems")
BASES = {"snow": "snow_block", "packed_ice": "packed_ice"}


def recipes():
    for stem, base in BASES.items():
        for suffix, source, pattern, count in [
            ("bricks", "minecraft:" + base, ["##", "##"], 4),
            ("brick_slab", f"experiment:{stem}_bricks", ["###"], 6),
            ("brick_stairs", f"experiment:{stem}_bricks", ["#  ", "## ", "###"], 4),
        ]:
            name = stem + "_" + suffix
            yield name, dict(type="minecraft:crafting_shaped", pattern=pattern,
                             key={"#": {"item": source}},
                             result={"item": "experiment:" + name, "count": count})


def prepare(root):
    specs = dict(recipes())
    tasks = [dict(id=name, max_output_tokens=1024, input=(
        "Minecraft Java 1.20.1. Return only one crafting_shaped recipe as raw JSON. "
        "Exactly type (minecraft:crafting_shaped), pattern, key, result. "
        f"Use # for {v['key']['#']['item']} (item object), pattern {json.dumps(v['pattern'])}. "
        f"Result item experiment:{name}, count {v['result']['count']}. No extra fields."))
        for name, v in specs.items()]
    java = dict(id="module", max_output_tokens=6144, input=(
        "Return ONLY a JSON object mapping exactly BrickMod, BrickBlocks, BrickItems "
        "(no extensions) to three complete escaped Java source strings. No markdown. "
        "Java 17 Forge 47.x Minecraft 1.20.1 official mappings, package experiment. "
        "One public class per file named after its key. BrickMod is @Mod(\"experiment\") "
        "and wires both deferred registers to the mod bus. BrickBlocks registers six blocks, "
        "BrickItems registers matching BlockItems referencing those registry objects. "
        "Both use exactly these literal paths once each in register calls: "
        + ", ".join(specs) + ". Copy vanilla snow block or packed ice properties by family. "
        "Use Block for bricks, SlabBlock and lazy Forge StairBlock referencing the matching "
        "brick default state. No other dependencies or files, no networking, I/O or reflection."))
    root.mkdir(parents=True)
    for name, data, model in [("java", [java], "gpt-6.3-astra"), ("recipes", tasks, "gpt-6-luna")]:
        folder = root / name
        folder.mkdir()
        (folder / "input.jsonl").write_bytes(batch.prepare(data, model))
        print(folder, model, len(data))


def validate(module, outputs):
    if set(module) != set(CLASSES) or set(outputs) != set(dict(recipes())):
        raise ValueError("Unexpected class or recipe IDs")
    for name, src in module.items():
        if not (re.search(r"\bpackage\s+experiment\s*;", src)
                and re.search(r"\bpublic\s+(?:final\s+)?class\s+" + name + r"\b", src)):
            raise ValueError(name)
    for name, expected in recipes():
        if outputs[name] != expected or type(outputs[name]["result"]["count"]) is not int:
            raise ValueError("Recipe mismatch: " + name)
        for cls in CLASSES[1:]:
            if len(re.findall(r'\.register\s*\(\s*"' + name + r'"\s*,', module[cls])) != 1:
                raise ValueError(f"Expected one literal registration: {cls} {name}")


def check(root):
    data = {}
    for name in ("java", "recipes"):
        folder = root / name
        batch.report(folder)
        if batch.verify(folder):
            raise SystemExit("Incomplete: " + name)
        data[name] = json.loads((folder / "results.json").read_bytes())
    module = json.loads(data["java"]["module"])
    outputs = {k: json.loads(v) for k, v in data["recipes"].items()}
    validate(module, outputs)
    dest = root / "review"
    dest.mkdir()
    for group, entries, ext in [("java/experiment", module, ".java"),
                                ("resources/data/experiment/recipes", outputs, ".json")]:
        folder = dest / group
        folder.mkdir(parents=True)
        for k, v in entries.items():
            (folder / (k + ext)).write_text(v if ext == ".java" else json.dumps(v, indent=2),
                                            encoding="utf8")
    print("3 source headers and 6 recipes with matching literal IDs checked; not compiled.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "check"])
    p.add_argument("root", type=Path)
    args = p.parse_args()
    (prepare if args.action == "prepare" else check)(args.root)
