"""ComfyUI provider against a fake ComfyUI server (HTTP + a real WebSocket handshake)."""

import base64
import hashlib
import json
import struct
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pytest

from matgen_addon.generation import imaging, providers
from matgen_addon.generation.errors import ProviderError
from matgen_addon.generation.progress import Cancelled, Progress
from matgen_addon.generation.providers import ProviderConfig
from matgen_addon.generation.providers import comfyui

PNG = imaging.encode_png(np.full((2, 2, 3), 0.5, dtype=np.float32))
PNG_ROUGH = imaging.encode_png(np.full((2, 2, 3), 0.8, dtype=np.float32))


class FakeComfy:
    """Behaviour switches the tests flip, plus a record of what was sent."""

    def __init__(self):
        self.websocket = True
        self.checkpoints = ["sdxl.safetensors", "sd15.safetensors"]
        self.object_info_format = "old"
        self.reject_prompt = False
        self.fail_execution = False
        self.finish_after = 0.0  # seconds before /history reports the job done (None = never)
        self.outputs = {"9": {"images": [{"filename": "matgen_basecolor_00001_.png", "subfolder": "", "type": "output"}]}}
        self.files = {"matgen_basecolor_00001_.png": PNG}
        self.prompts = []
        self.paths = []
        self.submitted_at = None


def _make_handler(state: FakeComfy):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client closed its progress socket, which is fine

        def _ws_frame(self, obj):
            data = json.dumps(obj).encode()
            header = bytes([0x81]) + (bytes([len(data)]) if len(data) < 126 else bytes([126]) + struct.pack(">H", len(data)))
            self.wfile.write(header + data)
            self.wfile.flush()

        def do_GET(self):
            state.paths.append(("GET", self.path))
            url = urllib.parse.urlparse(self.path)
            if url.path == "/ws":
                if not state.websocket:
                    return self._json({"error": "no ws"}, 404)
                key = self.headers["Sec-WebSocket-Key"]
                accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
                self.wfile.write(
                    b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n"
                )
                self._ws_frame({"type": "status", "data": {"status": {"exec_info": {"queue_remaining": 1}}}})
                while state.submitted_at is None:
                    time.sleep(0.02)
                pid = "pid-1"
                self.wfile.write(bytes([0x82, 3]) + b"\x00\x01\x02")  # a binary preview frame, must be ignored
                self._ws_frame({"type": "execution_start", "data": {"prompt_id": pid}})
                for step in range(1, 5):
                    self._ws_frame({"type": "progress", "data": {"value": step, "max": 4, "prompt_id": pid}})
                    time.sleep(0.05)
                self._ws_frame({"type": "executing", "data": {"node": None, "prompt_id": pid}})
                time.sleep(1.0)
                return
            if url.path == "/system_stats":
                return self._json({"system": {}})
            if url.path == "/object_info/CheckpointLoaderSimple":
                spec = [state.checkpoints, {}] if state.object_info_format == "old" else ["COMBO", {"options": state.checkpoints}]
                return self._json({"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": spec}}}})
            if url.path.startswith("/history/"):
                pid = url.path.rsplit("/", 1)[1]
                done = state.finish_after is not None and time.monotonic() - state.submitted_at >= state.finish_after
                if not done:
                    return self._json({})
                if state.fail_execution:
                    status = {"status_str": "error", "completed": False,
                              "messages": [["execution_error", {"node_type": "KSampler", "exception_message": "out of memory"}]]}
                    return self._json({pid: {"outputs": {}, "status": status}})
                return self._json({pid: {"outputs": state.outputs, "status": {"status_str": "success", "completed": True}}})
            if url.path == "/queue":
                return self._json({"queue_running": [], "queue_pending": [[0, "other", {}], [1, "pid-1", {}]]})
            if url.path == "/view":
                name = urllib.parse.parse_qs(url.query)["filename"][0]
                body = state.files[name]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"null")
            state.paths.append(("POST", self.path))
            if self.path == "/prompt":
                if state.reject_prompt:
                    return self._json({
                        "error": {"type": "prompt_outputs_failed_validation", "message": "Prompt outputs failed validation"},
                        "node_errors": {"4": {"class_type": "CheckpointLoaderSimple",
                                              "errors": [{"message": "Value not in list", "details": "ckpt_name: 'x' not in []"}]}},
                    }, 400)
                state.prompts.append(payload)
                state.submitted_at = time.monotonic()
                return self._json({"prompt_id": "pid-1", "number": 1, "node_errors": {}})
            return self._json({})

    return Handler


@pytest.fixture()
def comfy():
    state = FakeComfy()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{httpd.server_port}"
    yield state
    httpd.shutdown()


class RecordingProgress(Progress):
    def __init__(self):
        super().__init__()
        self.history = []

    def set(self, stage, fraction=None):
        super().set(stage, fraction)
        self.history.append((stage, self.fraction))


def _run(state, progress=None, **kw):
    cfg = ProviderConfig(base_url=state.url, timeout=10, **kw)
    return providers.get_provider("comfyui").generate("oak planks", 512, cfg, progress)


def test_builtin_workflow_with_live_step_progress(comfy):
    comfy.finish_after = 0.6  # like real ComfyUI: history only has the job once it has run
    progress = RecordingProgress()
    out = _run(comfy, progress, steps=12, cfg=5.5)
    assert out == {"basecolor": PNG}

    sent = comfy.prompts[0]
    graph = sent["prompt"]
    assert graph["4"]["inputs"]["ckpt_name"] == "sdxl.safetensors"  # first installed one
    assert graph["6"]["inputs"]["text"] == "oak planks"
    assert graph["5"]["inputs"]["width"] == 512 and graph["5"]["inputs"]["height"] == 512
    assert graph["3"]["inputs"]["steps"] == 12 and graph["3"]["inputs"]["cfg"] == 5.5
    assert ("GET", f"/ws?clientId={sent['client_id']}") in comfy.paths  # same client id on socket and job

    fractions = [f for stage, f in progress.history if stage == "Generating" and f is not None]
    assert fractions == [0.25, 0.5, 0.75, 1.0]
    assert progress.history[-1][0] == "Downloading images from ComfyUI"


def test_polling_fallback_without_websocket(comfy):
    comfy.websocket = False
    comfy.finish_after = 1.0
    progress = RecordingProgress()
    assert _run(comfy, progress)["basecolor"] == PNG
    assert ("GET", "/queue") in comfy.paths
    assert any(stage == "Waiting in ComfyUI queue (1 ahead)" for stage, _ in progress.history)


def test_checkpoint_choice_and_new_object_info_format(comfy):
    comfy.object_info_format = "new"
    _run(comfy, model="sd15.safetensors")
    assert comfy.prompts[-1]["prompt"]["4"]["inputs"]["ckpt_name"] == "sd15.safetensors"
    with pytest.raises(ProviderError, match="'missing.ckpt' is not installed.*sdxl.safetensors"):
        _run(comfy, model="missing.ckpt")
    comfy.checkpoints = []
    with pytest.raises(ProviderError, match="no checkpoint models"):
        _run(comfy)


def test_custom_workflow_placeholders_and_pbr_maps(comfy, tmp_path):
    workflow = {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "%prompt%, extra words"}},
        "2": {"class_type": "EmptyLatentImage", "inputs": {"width": "%width%", "height": "%size%", "batch_size": 1}},
        "3": {"class_type": "KSampler", "inputs": {"seed": "%seed%", "steps": "%steps%", "cfg": "%cfg%"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": "%negative%"}},
    }
    path = tmp_path / "wf.json"
    path.write_text(json.dumps(workflow))
    comfy.outputs = {
        "8": {"images": [{"filename": "material_Roughness_00001_.png", "subfolder": "pbr", "type": "output"}]},
        "9": {"images": [{"filename": "material_albedo_00001_.png", "subfolder": "pbr", "type": "output"}]},
    }
    comfy.files = {"material_Roughness_00001_.png": PNG_ROUGH, "material_albedo_00001_.png": PNG}

    out = _run(comfy, workflow_path=str(path), steps=9, cfg=3.0)
    assert out == {"basecolor": PNG, "roughness": PNG_ROUGH}
    graph = comfy.prompts[0]["prompt"]
    assert graph["1"]["inputs"]["text"] == "oak planks, extra words"
    assert graph["2"]["inputs"] == {"width": 512, "height": 512, "batch_size": 1}  # ints, not strings
    assert isinstance(graph["3"]["inputs"]["seed"], int) and graph["3"]["inputs"]["steps"] == 9
    assert graph["4"]["inputs"]["text"] == comfyui.NEGATIVE_PROMPT
    assert ("GET", "/object_info/CheckpointLoaderSimple") not in comfy.paths  # not needed for custom workflows
    assert any(p.startswith("/view?") and "subfolder=pbr" in p for _, p in comfy.paths)


def test_workflow_file_problems(comfy, tmp_path):
    ui_format = tmp_path / "ui.json"
    ui_format.write_text(json.dumps({"nodes": [], "links": [], "version": 0.4}))
    with pytest.raises(ProviderError, match="Export \\(API\\)"):
        _run(comfy, workflow_path=str(ui_format))
    no_prompt = tmp_path / "np.json"
    no_prompt.write_text(json.dumps({"1": {"class_type": "SaveImage", "inputs": {}}}))
    with pytest.raises(ProviderError, match="%prompt%"):
        _run(comfy, workflow_path=str(no_prompt))
    with pytest.raises(ProviderError, match="not found"):
        _run(comfy, workflow_path=str(tmp_path / "missing.json"))


def test_errors_are_explained(comfy):
    comfy.reject_prompt = True
    with pytest.raises(ProviderError, match="failed validation.*CheckpointLoaderSimple: ckpt_name"):
        _run(comfy)
    comfy.reject_prompt = False
    comfy.websocket = False
    comfy.fail_execution = True
    with pytest.raises(ProviderError, match="ComfyUI failed: KSampler: out of memory"):
        _run(comfy)


def test_not_running_gives_a_clear_message():
    cfg = ProviderConfig(base_url="http://127.0.0.1:1", timeout=2)
    with pytest.raises(ProviderError, match="ComfyUI is not running at http://127.0.0.1:1"):
        providers.get_provider("comfyui").generate("p", 64, cfg)


def test_cancel_interrupts_the_job(comfy):
    comfy.websocket = False
    comfy.finish_after = None  # never finishes on its own
    progress = Progress()
    threading.Timer(0.8, progress.cancel).start()
    started = time.monotonic()
    with pytest.raises(Cancelled):
        _run(comfy, progress)
    assert time.monotonic() - started < 5
    assert ("POST", "/interrupt") in comfy.paths and ("POST", "/queue") in comfy.paths


def test_map_names_from_filenames():
    assert comfyui.map_name_for("matgen_basecolor_00001_.png") == "basecolor"
    assert comfyui.map_name_for("Wood_NormalGL_0001.png") == "normal"
    assert comfyui.map_name_for("x_displacement.png") == "height"
    assert comfyui.map_name_for("ComfyUI_00001_.png") is None
