"""FLUX 3 keyframes-to-video takes each picture with the frame it sits on, not a bare URL list."""

from __future__ import annotations


def add_keyframes(payload: dict) -> None:
    """Turn ``keyframes`` (uploaded picture URLs) into ``{image_url, frame_index}``, spread evenly over the clip at 24 fps."""
    urls = payload.get("keyframes")
    if not urls:
        return
    last = int(payload.get("duration", 5)) * 24
    steps = max(len(urls) - 1, 1)
    payload["keyframes"] = [{"image_url": url, "frame_index": round(i * last / steps)} for i, url in enumerate(urls)]
