import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import pytest

from matgen_addon.generation import generator, imaging, providers
from matgen_addon.generation.errors import ProviderError
from matgen_addon.generation.jobs import Job
from matgen_addon.generation.providers import ProviderConfig

PNG = imaging.encode_png(np.full((2, 2, 3), 0.25, dtype=np.float32))


class _Handler(BaseHTTPRequestHandler):
    """A fake provider. The path decides how it behaves."""

    requests: list = []

    def log_message(self, *args):  # keep test output quiet
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"null")
        _Handler.requests.append((self.command, self.path, dict(self.headers), payload))

        if "no-credits" in self.path:
            self._send(402, b'{"error": "credits exhausted"}', "application/json")
        elif "bad-key" in self.path:
            self._send(401, b'{"error": {"message": "Invalid API key"}}', "application/json")
        elif self.path.endswith("/images/generations"):
            body = json.dumps({"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
            self._send(200, body.encode(), "application/json")
        elif self.path == "/image.png":
            self._send(200, PNG, "image/png")
        elif "json-url" in self.path:
            url = f"http://127.0.0.1:{self.server.server_port}/image.png"
            self._send(200, json.dumps({"images": [{"url": url}]}).encode(), "application/json")
        else:
            self._send(200, PNG, "image/png")

    do_POST = _handle
    do_GET = _handle


@pytest.fixture()
def server():
    _Handler.requests = []
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_registry():
    ids = [p.id for p in providers.list_providers()]
    assert ids == ["huggingface", "openai", "offline"]
    assert providers.get_provider("offline").requires_key is False
    with pytest.raises(KeyError):
        providers.get_provider("nope")


def test_offline_provider_is_deterministic_and_square():
    p = providers.get_provider("offline")
    a = p.generate("oak", 64, ProviderConfig())["basecolor"]
    b = p.generate("oak", 64, ProviderConfig())["basecolor"]
    c = p.generate("granite", 64, ProviderConfig())["basecolor"]
    assert a == b and a != c
    assert imaging.detect_format(a) == "png"


def test_offline_pattern_tiles_seamlessly():
    # Compare the seam (last row -> first row) with an ordinary neighbouring-row step.
    import struct
    import zlib

    data = providers.get_provider("offline").generate("brick", 128, ProviderConfig())["basecolor"]
    # reuse the decoder idea: IDAT is the only big chunk
    pos, idat = 8, b""
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        if data[pos + 4 : pos + 8] == b"IDAT":
            idat += data[pos + 8 : pos + 8 + length]
        pos += 12 + length
    img = np.frombuffer(zlib.decompress(idat), np.uint8).reshape(128, 1 + 128 * 3)[:, 1:]
    img = img.reshape(128, 128, 3).astype(np.float32)
    seam = np.abs(img[0] - img[-1]).mean()
    typical = np.abs(np.diff(img, axis=0)).mean()
    assert seam < typical * 3


def test_huggingface_request_shape(server):
    cfg = ProviderConfig(api_key="hf_x", model="some/model", base_url=f"{server}/models")
    out = providers.get_provider("huggingface").generate("a prompt", 512, cfg)
    assert imaging.detect_format(out["basecolor"]) == "png"
    method, path, headers, payload = _Handler.requests[-1]
    assert (method, path) == ("POST", "/models/some/model")
    assert headers["Authorization"] == "Bearer hf_x"
    assert payload == {"inputs": "a prompt", "parameters": {"width": 512, "height": 512}}


def test_openai_request_shape_and_b64_parsing(server):
    cfg = ProviderConfig(api_key="sk-x", model="gpt-image-1", base_url=server)
    out = providers.get_provider("openai").generate("a prompt", 512, cfg)
    assert out["basecolor"] == PNG
    _, path, headers, payload = _Handler.requests[-1]
    assert path == "/images/generations"
    assert headers["Authorization"] == "Bearer sk-x"
    assert payload["size"] == "1024x1024" and "response_format" not in payload

    cfg = ProviderConfig(api_key="sk-x", model="dall-e-2", base_url=server)
    providers.get_provider("openai").generate("a prompt", 500, cfg)
    payload = _Handler.requests[-1][3]
    assert payload["size"] == "512x512" and payload["response_format"] == "b64_json"


def test_json_response_with_image_url_is_downloaded(server):
    cfg = ProviderConfig(api_key="hf_x", model="json-url", base_url=f"{server}/models")
    out = providers.get_provider("huggingface").generate("p", 64, cfg)
    assert out["basecolor"] == PNG


def test_http_errors_become_friendly_messages(server):
    hf = providers.get_provider("huggingface")
    with pytest.raises(ProviderError, match="Out of credits"):
        hf.generate("p", 64, ProviderConfig(api_key="k", model="no-credits", base_url=f"{server}/m"))
    with pytest.raises(ProviderError, match="rejected.*Invalid API key"):
        hf.generate("p", 64, ProviderConfig(api_key="k", model="bad-key", base_url=f"{server}/m"))


def test_missing_key_is_reported_before_any_request():
    for pid in ("huggingface", "openai"):
        with pytest.raises(ProviderError, match="preferences"):
            providers.get_provider(pid).generate("p", 64, ProviderConfig())


def test_unreachable_host_is_reported():
    cfg = ProviderConfig(api_key="k", model="m", base_url="http://127.0.0.1:1/models", timeout=2)
    with pytest.raises(ProviderError, match="Could not reach"):
        providers.get_provider("huggingface").generate("p", 64, cfg)


def test_generate_raw_builds_prompt_and_requires_basecolor(server):
    cfg = ProviderConfig(api_key="k", model="m", base_url=f"{server}/models")
    out = generator.generate_raw("huggingface", "oak planks", 256, cfg)
    assert "basecolor" in out
    sent = _Handler.requests[-1][3]["inputs"]
    assert sent.startswith("oak planks, ") and "seamless" in sent

    with pytest.raises(ValueError):
        generator.generate_raw("offline", "   ", 64, ProviderConfig())


def test_job_returns_result_and_reraises_errors():
    job = Job(lambda x: (time.sleep(0.2), x * 2)[1], 21).start()
    with pytest.raises(RuntimeError):  # asked for the result too early
        job.result()
    deadline = time.time() + 2
    while not job.done and time.time() < deadline:
        time.sleep(0.01)
    assert job.result() == 42

    def boom():
        raise ProviderError("nope")

    failing = Job(boom).start()
    failing._finished.wait(2)
    with pytest.raises(ProviderError, match="nope"):
        failing.result()
