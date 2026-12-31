"""Write the picture, sound, video and text model TOMLs from PoYo's docs.

    python scripts/refresh_models.py             # reads https://docs.poyo.ai
    python scripts/refresh_models.py --docs DIR  # reads a saved copy of it

Each model in a page's model list gets one TOML (pictures in IMG-Models, sound in AUD-Models, video in VID-Models,
the music text tools stay in LLM-Models); one whose model is gone is deleted. A family whose pages are not in
the folder is left alone. A TOML that exists keeps its labels, notes, slots and settings; PoYo's page only
drops what it no longer lists and adds choices. A list that is a front part of the page's list follows the page; any other list is a
narrowed one and keeps what it has. A flat setting that is part of a nested one (audio_setting.format as format) follows it.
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
AUD = ENDPOINTS / "AUD-Models"
LLM = ENDPOINTS / "LLM-Models"
VID = ENDPOINTS / "VID-Models"
VIDEO_TOOLS = ["video-translator", "video-background-removal", "video-upscaler"]
VIDEO_MUSIC = ["music-series/create-music-video", "music-series/seed-audio-1-5-video-translation"]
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
            keys.setdefault(k, schema(doc, v) | ({"x-required": True} if k in node.get("required", []) else {}))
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

    schemas = doc.get("components", {}).get("schemas", {})
    if "SubmitRequest" in schemas or "Request" in schemas:
        walk(schemas.get("SubmitRequest") or schemas["Request"])
    return list(dict.fromkeys(ids)), keys


def choices(s: dict) -> list:
    return [c for c in s.get("enum") or (s.get("items") or {}).get("enum") or [] if c is not None]


def update(param: dict, s: dict, add: bool = True) -> None:
    """Drop what PoYo no longer takes and add its new choices to a setting."""
    page_choices = choices(s)
    if param.get("options") and page_choices:
        page_text = [str(c) for c in page_choices]
        kept = [o for o in param["options"] if str(o["value"]) in page_text]
        have = {str(o["value"]) for o in kept}
        if add and have == set(page_text[:len(have)]):
            # PoYo takes some choices in both cases (480p, 480P); one case is enough.
            seen = {h.lower() for h in have}
            kept += [{"value": c, "label": str(c)} for c in page_choices if str(c).lower() not in seen]
        param["options"] = kept
        if str(param.get("default")) not in [str(o["value"]) for o in kept] and "default" in param:
            param["default"] = next((c for c in [s.get("default")] if str(c) in page_text), kept[0]["value"])
    if "min" in param and "minimum" in s:
        param["min"] = max(param["min"], s["minimum"])
    if "max" in param and "maximum" in s:
        param["max"] = min(param["max"], s["maximum"])


def setting(keys: dict, k: str) -> dict | None:
    """A page's setting, or the part of a nested one that k names (format or audio_setting_format)."""
    if k in keys:
        return keys[k]
    for outer, s in keys.items():
        for sub, v in (s.get("properties") or {}).items():
            if k in (sub, f"{outer}_{sub}"):
                return v
    return None


def new_model(model: str, label: str, keys: dict, category: str = "IMG") -> dict:
    """A first TOML for a model, from what its page lists."""
    slug = re.sub(r"[^a-z0-9]+", "-", model.lower()).strip("-")
    words = next((k for k in ("prompt", "text", "content") if k in keys), None)
    general = {"kind": {"AUD": "audio", "VID": "video"}.get(category, "image"), "prompt": "required" if words else "none"}
    if words and words != "prompt":
        general["prompt_param"] = words
    if "image_urls" in keys:
        general |= {"image_url_param": "image_urls", "media_lists": ["image_urls"]}
    params = {}
    for k, s in keys.items():
        if k in (words, "image_urls"):
            continue
        kind = "select" if choices(s) else {"integer": "integer", "number": "number", "boolean": "boolean"}.get(s.get("type"), "text")
        p = {"label": k.replace("_", " ").capitalize(), "type": kind}
        if s.get("x-required"):
            p["required"] = True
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
    out = {"id": slug, "label": label, "category": category, "platform": "poyo", "endpoint": model,
           "description": f"{label} through PoYo.", "pricing": {"note": PRICE}, "general": general}
    return out | ({"params": params} if params else {})


def value(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def toml(t: dict) -> str:
    def table(name: str, d: dict, out: list[str]) -> None:
        if name and any(not isinstance(v, dict) for v in d.values()):
            out += ["", f"[{name}]"]
        for k, v in d.items():
            if isinstance(v, dict) and name not in ("", "params"):
                inline = ", ".join(f"{a} = {value(b)}" for a, b in v.items())
                out.append(f"{k} = {{ {inline} }}")
                continue
            if isinstance(v, dict):
                continue
            if v and isinstance(v, list) and isinstance(v[0], dict):
                rows = [f"  {{ value = {value(o['value'])}, label = {value(o['label'])} }}," for o in v]
                out += [f"{k} = [", *rows, "]"]
            else:
                out.append(f"{k} = {value(v)}")
        for k, v in d.items():
            if isinstance(v, dict) and name in ("", "params"):
                table(f"{name}.{k}" if name else k, v, out)

    out: list[str] = []
    table("", t, out)
    return "\n".join(out) + "\n"


def write(pages: list, old: dict, folder: Path, category: str) -> dict:
    """The TOML text of each model on these pages: kept ones updated, new ones made, in folder."""
    files = {}
    for title, ids, keys in pages:
        for model in ids:
            if model in old:
                t = tomllib.loads(old[model].read_text(encoding="utf-8"))
                for k in list(t.get("params", {})):
                    s = setting(keys, k)
                    if s is not None:
                        # A video page shared by several models lists choices some of them lack: their lists stay narrowed.
                        update(t["params"][k], s, category != "VID" or len(ids) == 1)
                    elif not (k == "second_voice" and "speakers" in keys):
                        del t["params"][k]
                files[old[model]] = toml(t)
            else:
                t = new_model(model, title if len(ids) == 1 else model, keys, category)
                files[folder / f"{t['id']}.toml"] = toml(t)
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--docs", type=Path, metavar="DIR", help="folder holding a saved copy of docs.poyo.ai")
    docs = parser.parse_args().docs
    if docs:
        found = {p.relative_to(docs / "api-manual").with_suffix("").as_posix() for p in (docs / "api-manual").rglob("*.json")}
    else:
        found = set(re.findall(r"/api-manual/([\w./-]+)\.json", read(None, "llms.txt")))
    skip = {"query-music-detail", "music-series/music-webhook"}
    skip |= set(VIDEO_MUSIC)
    music = sorted(n for n in found if n.startswith("music-series/") and not n.endswith("overview") and n not in skip)
    video = sorted(n for n in found if re.fullmatch(r"video-series/[\w.-]+", n) and not n.endswith("overview"))
    video_paths = [f"api-manual/{n}.json" for n in video + [f"tools-series/{t}" for t in VIDEO_TOOLS] + VIDEO_MUSIC] if video else []
    paths = [f"api-manual/{n}.json" for n in sorted(found) if re.fullmatch(r"image-series/[\w.-]+", n) and not n.endswith("overview")] + [TOOL]
    pages, music_pages = [], []
    for p in paths:
        doc = json.loads(read(docs, p))
        pages.append((doc["info"]["title"], *page(doc)))
    video_pages = []
    for p in video_paths:
        doc = json.loads(read(docs, p))
        video_pages.append((doc["info"]["title"], *page(doc)))
    for n in music:
        doc = json.loads(read(docs, f"api-manual/{n}.json"))
        music_pages.append((doc["info"]["title"], *page(doc)))
    # Pictures that stay in another folder (Midjourney Describe) are not written here.
    elsewhere = {tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"] for f in ENDPOINTS.glob("*/*.toml") if f.parent != IMG}
    old = {}
    for f in IMG.glob("*.toml"):
        old[tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"]] = f
    files = write([(t, [m for m in ids if m not in elsewhere], k) for t, ids, k in pages], old, IMG, "IMG")
    if not files:
        sys.exit("no picture models found; nothing changed")
    if music_pages:
        pictures = {m for _, ids, _ in pages for m in ids}
        music_old = {}
        for f in [*AUD.glob("*.toml"), *LLM.glob("*.toml")]:
            endpoint = tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"]
            if endpoint not in pictures:
                music_old[endpoint] = f
        old |= music_old
        files |= write(music_pages, music_old, AUD, "AUD")
    if video_pages:
        video_old = {}
        for f in VID.glob("*.toml"):
            video_old[tomllib.loads(f.read_text(encoding="utf-8"))["endpoint"]] = f
        old |= video_old
        files |= write(video_pages, video_old, VID, "VID")
    for f in old.values():
        if f not in files:
            f.unlink()
    for f, text in files.items():
        f.write_text(text, encoding="utf-8", newline="\n")
    print(f"{len(files)} models written")


if __name__ == "__main__":
    main()
