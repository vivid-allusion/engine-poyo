"""PoYo's one task shape: submit, poll, collect.

    POST /api/generate/submit          -> {"code": 200, "data": {"task_id", "status"}}
    GET  /api/generate/status/<id>     -> {"code": 200, "data": {"status", "files", "error_message"}}

Kept apart from ``engine.py`` so the batch loop stays about control flow. The
caller passes its request functions, its emit hook and its timing.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable

from .transport import ProviderError

RequestFn = Callable[..., dict]
EmitFn = Callable[[str], None]

#: Statuses a task can still leave on its own.
LIVE_STATUSES = frozenset({"not_started", "running"})


def submit(
    request: RequestFn,
    path: str,
    body: dict,
    *,
    emit: EmitFn = lambda _msg: None,
    prefix: str = "",
) -> dict:
    """Submit one task and return ``{"id", "status"}``."""
    data = request("POST", path, body).get("data") or {}
    task_id = str(data.get("task_id") or "")
    if not task_id:
        raise ProviderError(200, "PoYo accepted the request but returned no task_id")
    emit(f"{prefix} 🧾 Task {task_id} accepted ({data.get('status') or 'not_started'})")
    return {"id": task_id, "status": data.get("status") or "not_started"}


def await_job(
    request: RequestFn,
    job: dict,
    *,
    status_path: str,
    poll_interval: float,
    timeout: float,
    emit: EmitFn = lambda _msg: None,
    prefix: str = "",
) -> dict:
    """Poll until the task is finished; return its ``data``."""
    job_id = job["id"]
    started = time.monotonic()
    last_status = str(job.get("status") or "")
    path = status_path.format(id=job_id)
    while True:
        if timeout and time.monotonic() - started > timeout:
            raise ProviderError(
                0,
                f"Task {job_id} did not finish within {timeout:.0f}s — it keeps "
                f"running at PoYo; collect it later with GET /{path}",
            )
        if poll_interval:
            time.sleep(poll_interval)
        data = request("GET", path).get("data") or {}
        status = str(data.get("status") or "")
        if status != last_status:
            last_status = status
            emit(f"{prefix} ⏳ Task {status}")
        if status in LIVE_STATUSES:
            continue
        if status != "finished":
            detail = data.get("error_message") or ""
            raise ProviderError(200, f"Task {job_id} ended as {status or 'unknown'}" + (f" — {detail}" if detail else ""))
        emit(f"{prefix} ✅ Task finished")
        return data


def output_urls(data: dict) -> list[str]:
    """The finished task's media; a file_type "other" (speech timestamps) or a Midjourney "grid" is not a take.

    Suno's files carry ``audio_url`` instead; their ``image_url`` is a cover picture, not a take.
    """
    return [
        str(f.get("file_url") or f.get("audio_url") or f.get("wav_url") or f["video_url"])
        for f in data.get("files") or []
        if isinstance(f, dict) and (f.get("file_url") or f.get("audio_url") or f.get("wav_url") or f.get("video_url")) and f.get("file_type") != "other"
        and (f.get("data") or {}).get("type") != "grid" and not f.get("track_type")
    ]


def output_texts(data: dict) -> list[str]:
    """The finished task's text entries (a description comes as text, not a file).

    The music text tools answer on Query Music Detail as text, style, timestampe_lyrics (PoYo's spelling), persona_id,
    validate_info, voice_id or is_available.
    """
    out = []
    for f in data.get("files") or []:
        if not isinstance(f, dict):
            continue
        if f.get("file_type") == "text" and isinstance((f.get("data") or {}).get("text"), str):
            out.append(str(f["data"]["text"]))
        else:
            out += [f[k] for k in ("text", "style", "timestampe_lyrics", "persona_id", "validate_info", "voice_id") if isinstance(f.get(k), str)]
            if isinstance(f.get("is_available"), bool):
                out.append("available" if f["is_available"] else "not available")
    return out


def cover_urls(data: dict) -> list[str]:
    """Generate Music Cover's pictures, nested in files[0].generate_cover."""
    return [str(c["file_url"]) for f in data.get("files") or [] if isinstance(f, dict) for c in f.get("generate_cover") or [] if c.get("file_url")]


def midi_texts(data: dict) -> list[str]:
    """Generate MIDI's midi_data object (files[0]) as JSON text."""
    return [json.dumps(f["midi_data"], ensure_ascii=False) for f in (data.get("files") or [])[:1] if isinstance(f, dict) and "midi_data" in f]


def subtitle_files(data: dict) -> list[tuple[str, str]]:
    """(name, url) of the file_type "other" files: the translation's two SRT files."""
    return [
        (str(f.get("name") or "subtitles"), str(f["file_url"]))
        for f in data.get("files") or []
        if isinstance(f, dict) and f.get("file_url") and f.get("file_type") == "other"
    ]


def transcript_url(data: dict) -> str:
    """Scribe's transcript.json (file_type "other"); empty when PoYo gave none."""
    return next((str(f["file_url"]) for f in data.get("files") or [] if isinstance(f, dict) and f.get("file_url") and f.get("file_type") == "other"), "")


def split_parts(data: dict) -> list[tuple[str, str]]:
    """(part, url) of a Suno split: separate_vocals and stem_split name parts ``<part>_url``; an empty URL is no part."""
    return [
        (name.removesuffix("_url"), str(url))
        for f in data.get("files") or []
        if isinstance(f, dict)
        for key in ("separate_vocals", "stem_split", "vocal_removal")
        for name, url in (f.get(key) or {}).items()
        if url
    ]


def stem_tracks(data: dict) -> list[tuple[str, str]]:
    """(track, url) of a Seed Audio stem separation; a repeated track_type is numbered so no track overwrites another."""
    tracks: list[tuple[str, str]] = []
    for f in data.get("files") or []:
        if not (isinstance(f, dict) and f.get("file_url") and f.get("track_type")):
            continue
        word = re.sub(r"[^\w-]+", "-", str(f["track_type"])).strip("-") or "track"
        name, n = word, 1
        while name in {t for t, _ in tracks}:
            n += 1
            name = f"{word}-{n}"
        tracks.append((name, str(f["file_url"])))
    return tracks
