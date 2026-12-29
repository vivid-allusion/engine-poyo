"""The four answers the conformance suite needs from this engine: PoYo's task envelopes, faked."""

from __future__ import annotations

from engine_conformance import Behaviours, Call, Connector, Provider


class PoyoConnector(Connector):
    package = "engine_poyo"

    #: Every PoYo model takes no prompt-less run, so there is no prompt_none entry.
    entries = {
        "text_to_image": "IMG-Models/seedream-4-5.toml",
        "image_to_video": "VID-Models/seedance-2.toml",
        "prompt_optional": "VID-Models/kling-3-0-standard.toml",
    }

    provider_modules = ()

    def install(self, monkeypatch, behaviours: Behaviours) -> Provider:
        provider = Provider()
        state = {"submit": list(behaviours.submit_errors), "polls": 0}

        class FakeClient:
            def request_json(self, method, path, payload=None, *, headers=None, params=None):
                if method == "POST":
                    # The suite reads prompt and settings at the top level.
                    flat = {**payload["input"], "model": payload["model"]}
                    provider.calls.append(Call(kind="submit", payload=flat, path=path))
                    if behaviours.submit_error is not None:
                        raise behaviours.submit_error
                    if state["submit"]:
                        raise state["submit"].pop(0)
                    return {"code": 200, "data": {"task_id": "task-1", "status": "not_started"}}

                provider.calls.append(Call(kind="poll", path=path))
                if behaviours.poll_error is not None:
                    raise behaviours.poll_error
                statuses = behaviours.poll_statuses
                index = min(state["polls"], len(statuses) - 1)
                state["polls"] += 1
                status = {"succeeded": "finished"}.get(statuses[index], statuses[index])
                data = {"task_id": "task-1", "status": status}
                if status == "finished":
                    data["files"] = [{"file_url": u, "file_type": "image"} for u in behaviours.result_urls]
                return {"code": 200, "data": data}

            def download(self, url):
                provider.downloads.append(url)
                provider.calls.append(Call(kind="download", url=url))
                if behaviours.download_error is not None:
                    raise behaviours.download_error
                return behaviours.result_bytes

        fake = FakeClient()
        monkeypatch.setattr(self.engine_class(), "_client", lambda _self: fake)
        return provider
