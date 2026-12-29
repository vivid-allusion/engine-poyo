# engine-poyo

Engine for **PoYo** (https://poyo.ai): image, video and audio models through
one key, `POYO_API_KEY`. The uniform interface the Generators call instead of
talking to PoYo directly.

Scaffolded by `new_engine.py`; every entry comes from the model's own page in
PoYo's docs (`api-manual/<series>/<page>.json`).

| Endpoint | Media | Words go in |
|---|---|---|
| `seedream-4.5` | IMG | `prompt` |
| `seedream-4.5-edit` | IMG | `prompt` |
| `nano-banana-2` | IMG | `prompt` |
| `nano-banana` | IMG | `prompt` |
| `nano-banana-edit` | IMG | `prompt` |
| `nano-banana-2-edit` | IMG | `prompt` |
| `nano-banana-pro` | IMG | `prompt` |
| `nano-banana-pro-edit` | IMG | `prompt` |
| `nano-banana-2-new` | IMG | `prompt` |
| `nano-banana-2-new-edit` | IMG | `prompt` |
| `nano-banana-2-official` | IMG | `prompt` |
| `nano-banana-2-official-edit` | IMG | `prompt` |
| `seedance-2` | VID | `prompt` |
| `kling-3.0/standard` | VID | `prompt` |
| `midjourney-variation` | IMG | none |
| `midjourney-upscale` | IMG | none |
| `midjourney-reroll` | IMG | none |
| `midjourney-zoom` | IMG | none |
| `midjourney-pan` | IMG | none |
| `midjourney-remix` | IMG | none |
| `midjourney-describe` | LLM | none |
| `elevenlabs-v3-tts` | AUD | `text` |
| `elevenlabs-music` | AUD | `text` |
| `seed-audio-1.5` | AUD | `prompt` |
| `seed-audio-1.5-video-dubbing` | AUD | `prompt` |
| `seed-audio-1.5-video-translation` | VID | none |
| `upload-and-cover-audio` | AUD | `prompt` |
| `add-vocals` | AUD | `prompt` |
| `generate-mashup` | AUD | `prompt` |
| `minimax-music-2.6` | AUD | `prompt` |

A local picture is uploaded to PoYo's storage first and its URL goes into
`image_urls`; a web address is sent as it is.

## The interface

```python
from engine_poyo import Engine, InputFile

engine = Engine(profile, output_dir, api_key=None, on_progress=None)
results = engine.run([InputFile(path=..., prompt=...)])
```

`Engine.__init__` is pure. `run()` returns one result per input file, or one
per saved asset, and never raises for a per-file failure — `EngineError` is
reserved for pre-flight (missing endpoint, bad concurrency, missing key).

## Setup

```
export POYO_API_KEY=...
pip install -r requirements.txt
```

Base URL: `https://api.poyo.ai`

## Tests

```
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```

Two suites run: this engine's own tests, and the shared conformance suite
(`engine-conformance`) that every engine in the fleet must pass. Passing it is
the gate.

## Before this ships

- [ ] fill in `[pricing]` in each catalogue entry from the provider's page;
- [ ] prove one real call per endpoint and record it with
      `engine-mgmt/tools/engine_status.py record`, then `write`;
- [ ] check the `[general]` block of each entry against the provider's schema —
      a media key the scaffold could not recognise is a 400 waiting to happen.

## Scope

Image, video and audio (`engine-mgmt/SCOPE.md`). 3D and chat models are left out.

## Video models

One endpoint file per PoYo video model of the FLUX 3 to Kling O3 pages
(`engine_poyo/endpoints/VID-Models/`), with the settings, the picture, video
and sound inputs and their limits taken from each page's `.json` at
`https://docs.poyo.ai/api-manual/video-series/<page>.json`.

`flux-3/keyframes-to-video` and `flux-3-max/keyframes-to-video` take only
pictures, sent as `keyframes`: each picture is uploaded first and placed on a
frame (24 fps), spread evenly from frame 0 to the last frame of the clip.
