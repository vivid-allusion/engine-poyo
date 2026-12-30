# engine-poyo

> **Unofficial.** This is an independent, open-source client for PoYo AI's documented API. PoYo AI did not make it and does not endorse or sponsor it, and we are not affiliated with PoYo AI. The engine is named after the service it connects to. PoYo AI and the model names used here belong to their owners. You use PoYo AI with your own account and your own key, under PoYo AI's own terms.
>
> PoYo AI is an independent seller of other makers' models, and its terms (dated 23 December 2026) do not say whether it has those makers' permission to sell them. Its privacy policy (dated 10 January 2025) says your prompts and other data may be processed by outside AI model providers solely to carry out your requests, and it does not name those providers.

Engine for **PoYo** (https://poyo.ai): image, video and audio models through
one key, `POYO_API_KEY`. The uniform interface the Generators call instead of
talking to PoYo directly.

One TOML per model under `engine_poyo/endpoints/`, written from the model's own page in PoYo's docs
(https://docs.poyo.ai): 95 for pictures, 93 for video and 28 for sound, and Midjourney's picture description.

`python scripts/refresh_models.py` rewrites the picture TOMLs from PoYo's docs (`--docs DIR` reads a saved copy
instead of https://docs.poyo.ai). It touches only `IMG-Models`.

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

## Scope

Image, video and audio. 3D and chat models are left out.

## Video models

One endpoint file per PoYo video model of the FLUX 3 to Kling O3 pages
(`engine_poyo/endpoints/VID-Models/`), with the settings, the picture, video
and sound inputs and their limits taken from each page's `.json` at
`https://docs.poyo.ai/api-manual/video-series/<page>.json`.

`flux-3/keyframes-to-video` and `flux-3-max/keyframes-to-video` take only
pictures, sent as `keyframes`: each picture is uploaded first and placed on a
frame (24 fps), spread evenly from frame 0 to the last frame of the clip.
