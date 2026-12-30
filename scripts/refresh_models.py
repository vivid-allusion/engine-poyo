"""Write the picture model TOMLs from PoYo's docs.

    python scripts/refresh_models.py             # reads https://docs.poyo.ai
    python scripts/refresh_models.py --docs DIR  # reads a saved copy of it

Each model in a page's model list gets one TOML in IMG-Models; one whose model is gone is deleted. A TOML that
exists keeps its labels, notes, slots and settings; PoYo's page only drops what it no longer lists and adds
choices. A list that is a front part of the page's list follows the page; any other list is a narrowed one
and keeps what it has.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENDPOINTS = ROOT / "engine_poyo" / "endpoints"
IMG = ENDPOINTS / "IMG-Models"
LIVE = "https://docs.poyo.ai"
TOOL = "api-manual/tools-series/image-translator.json"
PRICE = "unset — take the price from the provider's own pricing page before shipping"


def read(docs: Path | None, path: str) -> str:
    if docs:
        return (docs / path).read_text(encoding="utf-8")
    with urllib.request.urlopen(f"{LIVE}/{path}", timeout=60) as r:
        return r.read().decode("utf-8")


def schema(doc: dict, node):
    while isinstance(node, dict) and "$ref" in node:
        node = doc["components"]["schemas"][node["$ref"].split("/")[-1]]
    return node


def page(doc: dict) -> tuple[list[str], dict]:
    """The model ids of one page and the schema of each setting it lists."""
    ids, keys = [], {}

    def settings(node):
        node = schema(doc, node)
        for k, v in (node.get("properties") or {}).items():
            keys.setdefault(k, schema(doc, v))
        for part in ("oneOf", "anyOf", "allOf"):
            for n in node.get(part) or []:
                settings(n)

    def walk(node):
        node = schema(doc, node)
        props = node.get("properties") or {}
        if "model" in props:
            model = schema(doc, props["model"])
            ids.extend(model.get("enum") or ([model["const"]] if "const" in model else []))
        if "input" in props:
            settings(props["input"])
        for part in ("oneOf", "anyOf", "allOf"):
            for n in node.get(part) or []:
                walk(n)

    walk(doc["components"]["schemas"]["SubmitRequest"])
    return list(dict.fromkeys(ids)), keys


def choices(s: dict) -> list:
    return s.get("enum") or (s.get("items") or {}).get("enum") or []


def update(param: dict, s: dict) -> None:
    """Drop what PoYo no longer takes and add its new choices to a setting."""
    page_choices = choices(s)
    if param.get("options") and page_choices:
        page_text = [str(c) for c in page_choices]
        kept = [o for o in param["options"] if str(o["value"]) in page_text]
        have = {str(o["value"]) for o in kept}
        if have == set(page_text[:len(have)]):
            kept += [{"value": c, "label": str(c)} for c in page_choices if str(c) not in have]
        param["options"] = kept
        if str(param.get("default")) not in [str(o["value"]) for o in kept] and "default" in param:
            param["default"] = next((c for c in [s.get("default")] if str(c) in page_text), kept[0]["value"])
    if "min" in param and "minimum" in s:
        param["min"] = max(param["min"], s["minimum"])
    if "max" in param and "maximum" in s:
        param["max"] = min(param["max"], s["maximum"])


def new_model(model: str, label: str, keys: dict) -> dict:
    """A first TOML for a model, from what its page lists."""
    slug = re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")
    general = {"kind": "image", "prompt": "required" if "prompt" in keys else "none"}
    if "image_urls" in keys:
        general |= {"image_url_param": "image_urls", "media_lists": ["image_urls"]}
    params = {}
    for k, s in keys.items():
        if k in ("prompt", "image_urls"):
            continue
        kind = "select" if choices(s) else {"integer": "integer", "number": "number", "boolean": "boolean"}.get(s.get("type"), "text")
        p = {"label": k.replace("_", " ").capitalize(), "type": kind}
        if "default" in s:
            p["default"] = s["default"]
        if choices(s):
            p["options"] = [{"value": c, "label": str(c)} for c in choices(s)]
        for bound, name in (("min", "minimum"), ("max", "maximum")):
            if name in s:
                p[bound] = s[name]
        if s.get("description"):
            p["note"] = s["description"]
        params[k] = p
    out = {"id": slug, "label": label, "category": "IMG", "platform": "poyo", "endpoint": model,
           "description": f"{label} through PoYo.", "pricing": {"note": PRICE}, "general": general}
    return out | ({"params": params} if params else {})


def value(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def toml(t: dict) -> str:
    def table(name: str, d: dict, out: list[str]) -> None:
        if name and any(not isinstance(v, dict) for v in d.values()):
            out += ["", f"[{name}]"]
        for k, v in d.items():
            if isinstance(v, dict):
                continue
            if v and isinstance(v, list) and isinstance(v[0], dict):
                rows = [f"  {{ value = {value(o['value'])}, label = {value(o['label'])} }}," for o in v]
                out += [f"{k} = [", *rows, "]"]
            else:
                out.append(f"{k} = {value(v)}")
        for k, v in d.items():
            if isinstance(v, dict):
                table(f"{name}.{k}" if name else k, v, out)

    out: list[str] = []
    table("", t, out)
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--docs", type=Path, metavar="DIR", help="folder holding a saved copy of docs.poyo.ai")
    docs = parser.parse_args().docs
    if docs:
        names = sorted(p.stem for p in (docs / "api-manual/image-series").glob("*.json"))
    else:
        names = sorted(set(re.findall(r"/api-manual/image-series/([\w.-]+)\.md", read(None, "llms.txt"))) - {"overview"})
    paths = [f"api-manual/image-series/{n}.json" for n in names] + [TOOL]
    pages = []
    for p in paths:
        doc = json.loads(read(docs, p))
        pages.append((doc["info"]["title"], *page(doc)))
    # Pictures that stay in another folder (Midjourney Describe) are not written here.
    elsewhere = {tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"] for f in ENDPOINTS.glob("*/*.toml") if f.parent != IMG}
    old = {}
    for f in IMG.glob("*.toml"):
        old[tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"]] = f
    files = {}
    for title, ids, keys in pages:
        for model in ids:
            if model in elsewhere:
                continue
            if model in old:
                t = tomllib.loads(old[model].read_text(encoding="utf-8"))
                for k in list(t.get("params", {})):
                    if k in keys:
                        update(t["params"][k], keys[k])
                    else:
                        del t["params"][k]
                files[old[model]] = toml(t)
            else:
                t = new_model(model, title if len(ids) == 1 else model, keys)
                files[IMG / f"{t['id']}.toml"] = toml(t)
    if not files:
        sys.exit("no picture models found; nothing changed")
    for f in old.values():
        if f not in files:
            f.unlink()
    for f, text in files.items():
        f.write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(files)} IMG models written")


if __name__ == "__main__":
    main()
