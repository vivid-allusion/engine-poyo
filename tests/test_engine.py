"""The engine against a stand-in PoYo on 127.0.0.1: no key, nothing spent."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine_poyo import Engine, InputFile  # noqa: E402
from engine_poyo.catalog import load_catalog  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
SVG = b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>'
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"sound"


class StandIn:
    """Answers submit, status, upload and file downloads the way PoYo's docs say."""

    def __init__(self):
        self.calls = []
        self.submit_answer = None
        self.statuses = ["running", "finished"]
        self.files = [("image", "out.png")]
        self.error_message = None
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, body):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                stand_in.calls.append(("GET", self.path, dict(self.headers), None))
                if self.path.startswith("/files/"):
                    if self.path.endswith(".svg"):
                        return self._send(200, SVG)
                    return self._send(200, MP3 if self.path.endswith(".mp3") else PNG)
                status = stand_in.statuses.pop(0) if len(stand_in.statuses) > 1 else stand_in.statuses[0]
                files = [{"file_url": f"{stand_in.url}/files/{name}", "file_type": kind}
                         for kind, name in stand_in.files] if status == "finished" else []
                self._send(200, {"code": 200, "data": {"task_id": "t1", "status": status, "files": files,
                                                       "error_message": stand_in.error_message}})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/api/common/upload/stream":
                    stand_in.calls.append(("UPLOAD", self.path, dict(self.headers), raw))
                    return self._send(200, {"code": 200, "data": {"file_url": "https://storage.invalid/up.png"}})
                stand_in.calls.append(("POST", self.path, dict(self.headers), json.loads(raw)))
                code, body = stand_in.submit_answer or (200, {"code": 200, "data": {"task_id": "t1"}})
                self._send(code, body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def submits(self):
        return [call[3] for call in self.calls if call[0] == "POST"]


@pytest.fixture
def poyo(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.delenv(name, raising=False)
    stand_in = StandIn()
    yield stand_in
    stand_in.server.shutdown()


def run(poyo, tmp_path, endpoint, parameters=None, refs=(), prompt="a paper lantern", media_type="image"):
    profile = {"endpoint": endpoint, "media_type": media_type, "parameters": parameters or {},
               "base_url": poyo.url, "poll_interval": 0, "retry_base_delay": 0}
    item = InputFile(path=tmp_path / "take.md", prompt=prompt, reference_urls=[str(r) for r in refs])
    return Engine(profile, tmp_path / "out", api_key="test-key").run([item])


def test_a_prompt_is_submitted_polled_and_saved(poyo, tmp_path):
    results = run(poyo, tmp_path, "seedream-4.5", {"size": "16:9"})
    assert [r.status for r in results] == ["ok"]
    assert results[0].path.read_bytes() == PNG
    assert poyo.submits() == [{"model": "seedream-4.5", "input": {"size": "16:9", "prompt": "a paper lantern"}}]
    assert poyo.calls[0][2]["Authorization"] == "Bearer test-key"


def test_kling_always_sends_its_required_settings(poyo, tmp_path):
    poyo.files = [("video", "out.mp4")]
    run(poyo, tmp_path, "kling-3.0/standard", media_type="video")
    assert poyo.submits()[0]["input"] == {"prompt": "a paper lantern", "duration": 5,
                                          "multi_shots": False, "sound": True}


def test_speech_sends_text_and_keeps_the_sound_not_the_timestamps(poyo, tmp_path):
    poyo.files = [("audio", "speech.mp3"), ("other", "timestamps.json")]
    results = run(poyo, tmp_path, "elevenlabs-v3-tts", media_type="audio")
    assert poyo.submits()[0]["input"] == {"text": "a paper lantern"}
    assert [r.path.read_bytes() for r in results] == [MP3]


def test_a_local_picture_is_uploaded_and_a_web_address_is_not(poyo, tmp_path):
    still = tmp_path / "still.png"
    still.write_bytes(PNG)
    poyo.files = [("video", "out.mp4")]
    run(poyo, tmp_path, "seedance-2", refs=[still, "https://pictures.invalid/end.png"], media_type="video")
    uploads = [call for call in poyo.calls if call[0] == "UPLOAD"]
    assert len(uploads) == 1 and b'name="file"' in uploads[0][3] and PNG in uploads[0][3]
    assert poyo.submits()[0]["input"]["image_urls"] == ["https://storage.invalid/up.png",
                                                        "https://pictures.invalid/end.png"]


def test_a_failed_task_ends_the_take_with_poyos_message(poyo, tmp_path):
    poyo.statuses = ["running", "failed"]
    poyo.error_message = "content policy"
    results = run(poyo, tmp_path, "seedream-4.5")
    assert results[0].status == "error" and "content policy" in results[0].error_msg
    assert len(poyo.submits()) == 1


@pytest.mark.parametrize("answer", [
    (500, {"code": 500, "error": {"message": "internal error"}}),
    (200, {"code": 402, "error": {"message": "Insufficient credits"}}),
])
def test_a_refused_submit_is_not_resent(poyo, tmp_path, answer):
    poyo.submit_answer = answer
    results = run(poyo, tmp_path, "seedream-4.5")
    assert results[0].status == "error" and answer[1]["error"]["message"] in results[0].error_msg
    assert len(poyo.submits()) == 1
    assert not [call for call in poyo.calls if call[0] == "GET"]


def test_every_entry_is_a_poyo_model():
    catalog = load_catalog()
    assert len(catalog) >= 51
    assert all(spec.known and "/" not in spec.id for spec in catalog.specs())


@pytest.mark.parametrize("data", [
    b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
    b"\xef\xbb\xbf  \n<svg>",
    b'<?xml version="1.0"?>\n<svg viewBox="0 0 1 1"/>',
])
def test_svg_bytes_are_saved_as_svg(data):
    from engine_poyo.outputs import sniff_extension
    assert sniff_extension(data, "image") == ".svg"
    assert sniff_extension(b"<svgs are fun", "image") == ".txt"


def test_recraft_sends_its_palette_unchanged_and_saves_svg_as_svg(poyo, tmp_path):
    palette = [{"r": 255, "g": 183, "b": 77}]
    background = {"r": 245, "g": 230, "b": 220}
    poyo.files = [("image", "out.svg")]
    results = run(poyo, tmp_path, "recraft-v4.1-vector", {"size": "1:1", "colors": palette,
                                                         "background_color": background})
    assert poyo.submits()[0]["input"] == {"size": "1:1", "colors": palette, "background_color": background,
                                          "prompt": "a paper lantern"}
    assert results[0].path.suffix == ".svg"
