"""Request-body construction — pure functions, no I/O.

Split out of ``engine.py`` so the mapping from (profile, catalogue entry, input
file) to a provider request is testable on its own.

The rules, all of them learned from a provider rejecting a payload:

* a profile parameter the endpoint does not declare is dropped **with a visible
  warning** — the provider's per-field message is easy to miss in a batch;
* an unset value (``""``, nothing, an empty list) is omitted, never sent: an
  empty ``negative_prompt`` is a different request from no negative prompt;
* media goes to the key the catalogue declares, and a model that declares no
  media input **refuses** media loudly rather than guessing a key;
* a key that accepts one URL and is handed two refuses loudly rather than
  dropping one.
"""

from __future__ import annotations

from typing import Any

from .catalog import NON_PAYLOAD_KEYS, EndpointSpec
from .datatypes import EngineError, InputFile
from .grouping import group_params
from .keyframes import add_keyframes

_TRUE = {"true", "yes", "1", "on"}
_FALSE = {"false", "no", "0", "off"}


def compose_prompt(profile: dict, item: InputFile) -> str:
    """``prompt_prefix`` + the file's prompt + ``prompt_suffix``, trimmed."""
    prefix = profile.get("prompt_prefix", "") or ""
    suffix = profile.get("prompt_suffix", "") or ""
    return f"{prefix}{item.prompt}{suffix}".strip()


def primary_key(profile: dict, spec: EndpointSpec) -> str:
    """Primary media key: the profile's, then the catalogue's, then a default."""
    for value in (profile.get("image_url_param"), spec.image_url_param):
        if value:
            return str(value)
    return "image_url"


def declared_media_key(profile: dict, spec: EndpointSpec) -> str:
    """The media key the catalogue declares — empty when the model takes none.

    Deliberately separate from :func:`primary_key`: the profile may carry a
    default the model does not accept, and "does this model take media at all"
    must be answered by the catalogue, not by a fallback.
    """
    return str(profile.get("image_url_param") or spec.image_url_param or "")


def build_input(
    profile: dict,
    spec: EndpointSpec,
    params: dict,
    prompt: str,
    item: InputFile,
) -> tuple[dict, list[str]]:
    """Build the provider's request body for one input file.

    Returns the body and any advisory warnings. Raises ``EngineError`` only for
    a request that cannot be made honestly (media where the model takes none,
    two URLs where one is allowed).
    """
    warnings: list[str] = []
    payload: dict[str, Any] = {}
    second_voice = params.get("second_voice")

    for key, value in params.items():
        if key in NON_PAYLOAD_KEYS or key == spec.prompt_param or key == "second_voice":
            continue
        if is_unset(value):
            continue
        if spec.known and not spec.declares(key):
            warnings.append(
                f"{spec.model} does not declare '{key}' — dropped "
                f"(the provider would reject it)"
            )
            continue
        payload[key] = encode_param(key, value, spec)

    if prompt and not spec.prompt_never:
        payload[spec.prompt_param] = prompt

    if payload.get("output_format") == "ogg_opus":
        payload.pop("sample_rate", None)  # PoYo's Ogg Opus is always 48000
    if spec.model == "minimax-music-2.6":
        _shape_minimax(payload)
    _add_speakers(payload, spec, second_voice)
    _add_media(payload, profile, spec, item)
    if spec.model == "qwen-image-2.1" and payload.get("size") == "auto" and not payload.get("image_urls"):
        del payload["size"]
        warnings.append(f"{spec.model} takes size 'auto' only with a picture — dropped")
    _add_duration(payload, profile, spec, item, warnings)
    add_keyframes(payload)
    group_params(payload, spec)
    if spec.declares("title") and payload.get("custom_mode", True) is not False and "title" not in payload:
        payload["title"] = item.path.stem[:80]
    if spec.model == "extend-music":
        _shape_extend_music(payload, spec)
    for key, param in spec.params.items():
        if isinstance(param, dict) and param.get("required") and key not in payload:
            if "default" not in param:
                raise EngineError(f"{spec.model} requires '{key}', and neither the profile nor the catalogue sets it")
            payload[key] = param["default"]
    if spec.model == "generate-persona" and ("vocal_start" in payload) != ("vocal_end" in payload):
        raise EngineError("generate-persona: vocal_start and vocal_end go together")
    if spec.model == "suno-voice-validate" and not payload["vocal_start_s"] < payload["vocal_end_s"]:
        raise EngineError("suno-voice-validate: vocal_start_s must be below vocal_end_s")
    if spec.model == "replace-section" and not payload["infill_end_s"] - payload["infill_start_s"] >= 10:
        raise EngineError("replace-section: the part to redo must end at least 10 seconds after it starts")
    return payload, warnings


def _shape_minimax(payload: dict) -> None:
    """MiniMax takes its audio settings nested, and refuses a song with neither lyrics nor a way to get them."""
    audio = {key: _to_int(payload.pop(key)) if key != "format" else payload.pop(key)
             for key in ("sample_rate", "bitrate", "format") if key in payload}
    if audio:
        payload["audio_setting"] = audio
    if payload.get("is_instrumental") is True:
        payload.pop("lyrics", None)
        payload.pop("lyrics_optimizer", None)
    elif "lyrics" not in payload:
        payload["lyrics_optimizer"] = True


def _shape_extend_music(payload: dict, spec: EndpointSpec) -> None:
    """Simple mode keeps the song's own settings, so PoYo takes only the song, the version and the flag."""
    if is_unset(payload.get("audio_id")):
        raise EngineError(f"{spec.model}: the song id (audio_id) is missing")
    if payload.get("default_param_flag", True) is False:
        for key in set(payload) - {"audio_id", "mv", "default_param_flag"}:
            del payload[key]
    elif payload.get("instrumental") is True:
        payload.pop(spec.prompt_param, None)


def _add_speakers(payload: dict, spec: EndpointSpec, second_voice: Any) -> None:
    """Two speakers: the words are 'Name: text' lines, the catalogue says how PoYo wants them."""
    style = (spec.params.get("second_voice") or {}).get("dialogue")
    if is_unset(second_voice) or second_voice == "none" or not style:
        return
    text = payload.get(spec.prompt_param, "")
    turns = []
    for line in text.splitlines():
        if line.strip():
            name, sep, said = line.partition(":")
            if not sep:
                raise EngineError(f"Two speakers need every line as 'Name: what they say', got: {line!r}")
            turns.append({"speaker_id": name.strip(), "text": said.strip()})
    names = list(dict.fromkeys(t["speaker_id"] for t in turns))
    if len(names) != 2:
        raise EngineError(f"Two speakers need exactly two names, found {len(names)}: {names}")
    voices = [payload.pop("voice", "Kore"), second_voice]
    payload["speakers"] = [{"speaker_id": n, "voice": v} for n, v in zip(names, voices)]
    if style == "turns":
        del payload[spec.prompt_param]
        payload["turns"] = turns


def is_unset(value: Any) -> bool:
    """True for a value that means "not set" rather than a real input."""
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, (list, dict, tuple)) and not value:
        return True
    return False


def encode_param(key: str, value: Any, spec: EndpointSpec) -> Any:
    """Coerce one scalar parameter to the type its catalogue entry declares."""
    if spec.is_list_param(key) and isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    param_type = spec.param_type(key)
    if param_type == "integer":
        return _to_int(value)
    if param_type == "number":
        return _to_float(value)
    if param_type == "boolean":
        return _to_bool(value)
    if param_type == "text" and not isinstance(value, str):
        return str(value)
    return value


def _add_media(payload: dict, profile: dict, spec: EndpointSpec, item: InputFile) -> None:
    declared = declared_media_key(profile, spec)
    if item.reference_urls:
        if spec.known and not declared:
            raise EngineError(
                f"{spec.model} takes no media input, but {item.path.name} carries "
                f"{len(item.reference_urls)} URL(s) — use a model that edits, "
                f"animates or continues them, or move them to that model's profile."
            )
        key = declared or primary_key(profile, spec)
        payload[key] = shape_media(key, item.reference_urls, spec)

    for slot, urls in (item.references or {}).items():
        if urls:
            payload[slot] = shape_media(slot, urls, spec)

    given = [key for key in spec.media_exclusive if payload.get(key)]
    if len(given) > 1:
        raise EngineError(f"{spec.model} takes {' or '.join(spec.media_exclusive)}, not several together: got {given}")

    for slot in spec.required_slots:
        if not payload.get(slot):
            raise EngineError(
                f"{spec.model} requires the '{slot}' input, but {item.path.name} "
                f"does not provide it"
            )


def _add_duration(
    payload: dict, profile: dict, spec: EndpointSpec, item: InputFile, warnings: list[str]
) -> None:
    duration = item.metadata.get("duration")
    if duration is None:
        return
    key = str(profile.get("duration_param_name") or spec.duration_param_name or "duration_seconds")
    if spec.known and not spec.declares(key):
        warnings.append(
            f"{spec.model} takes no '{key}' input — the output keeps the source length"
        )
        return
    payload[key] = encode_param(key, duration, spec)


def shape_media(key: str, urls: list[str], spec: EndpointSpec) -> str | list[str]:
    """Shape URLs for one media key.

    Array keys take the whole list. A single-URL key takes one and refuses to
    silently drop the rest — the provider can only accept one, so the media
    must never be discarded quietly.
    """
    if not urls:
        return []
    if spec.array_media(key):
        if len(urls) < spec.media_min.get(key, 0):
            raise EngineError(
                f"{spec.model} needs {spec.media_min[key]} item(s) in '{key}' but {len(urls)} were "
                f"provided — fix the markdown: {urls}"
            )
        limit = spec.media_max.get(key, spec.media_limit)
        if limit and len(urls) > limit:
            raise EngineError(
                f"{spec.model} takes {limit} item(s) in '{key}' but {len(urls)} were "
                f"provided — fix the markdown: {urls}"
            )
        return list(urls)
    if len(urls) > 1:
        raise EngineError(
            f"Param '{key}' accepts a single media URL but {len(urls)} were "
            f"provided — fix the markdown: {urls}"
        )
    return urls[0]


def _to_int(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return value


def _to_float(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return value


def _to_bool(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token in _TRUE:
        return True
    if token in _FALSE:
        return False
    return value
