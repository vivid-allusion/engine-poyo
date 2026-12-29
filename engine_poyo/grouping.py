"""Settings the catalogue marks with ``group`` and ``field`` are sent as one object, e.g. xAI TTS 1's ``output_format``."""

from __future__ import annotations

from .catalog import EndpointSpec


def group_params(payload: dict, spec: EndpointSpec) -> None:
    """Move each flat setting into ``payload[group][field]``; ``only_when = {key = value}`` drops it unless that setting matches."""
    flat = dict(payload)
    for key, param in spec.params.items():
        if not isinstance(param, dict) or "group" not in param or key not in flat:
            continue
        del payload[key]
        if any(flat.get(k) != v for k, v in (param.get("only_when") or {}).items()):
            continue
        value = flat[key]
        payload.setdefault(param["group"], {})[param["field"]] = int(value) if str(value).isdigit() else value
