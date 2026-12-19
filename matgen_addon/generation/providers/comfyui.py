"""ComfyUI running on your own computer (or another machine on your network).

Free and unlimited: it uses your GPU (on a Mac, Apple Silicon works, just
slower). Talks to ComfyUI's HTTP API:

    GET  /system_stats                      is it running?
    GET  /object_info/CheckpointLoaderSimple  which checkpoints are installed
    POST /prompt   {"prompt": workflow, "client_id": id}  -> {"prompt_id": ...}
    WS   /ws?clientId=id                    live step progress (optional)
    GET  /history/{prompt_id}               outputs once finished
    GET  /view?filename=..&subfolder=..&type=output   the image files
    POST /interrupt, POST /queue {"delete": [...]}    cancel

Two ways to use it:

* **Built-in workflow** (default): a plain text-to-image graph for any
  Stable Diffusion style checkpoint (SD 1.5, SDXL...). Pick the checkpoint in
  the preferences, or leave it empty to use the first one installed.
* **Your own workflow**: build it in ComfyUI, export it with
  *Workflow > Export (API)*, and point the preferences at the file. Use these
  placeholders as input values and MatGen fills them in:
  ``%prompt%``, ``%negative%``, ``%size%`` / ``%width%`` / ``%height%``,
  ``%seed%``, ``%steps%``, ``%cfg%``.
  Name each Save Image node's ``filename_prefix`` after the map it saves
  (``basecolor``, ``roughness``, ``metallic``, ``height``, ``normal``) to
  return a whole PBR set; an unnamed image becomes the base color.
"""

from __future__ import annotations

import base64
import json
import os
import random
import socket
import struct
import time
import urllib.parse
import uuid
from pathlib import Path

from .. import net
from ..errors import ProviderError
from ..imaging import detect_format
from ..progress import Progress, report
from .base import Provider, ProviderConfig

DEFAULT_URL = "http://127.0.0.1:8188"
DEFAULT_STEPS = 20
DEFAULT_CFG = 7.0
WAIT_LIMIT = 30 * 60.0  # local generation can be slow; give up after 30 minutes
NEGATIVE_PROMPT = (
    "shadows, perspective, vignette, objects, people, text, watermark, logo, frame, border, "
    "blurry, lowres, seams"
)

# filename keyword -> map name, checked in order (so "normal" never matches inside another word first)
_MAP_KEYWORDS = (
    ("basecolor", "basecolor"),
    ("base_color", "basecolor"),
    ("albedo", "basecolor"),
    ("diffuse", "basecolor"),
    ("roughness", "roughness"),
    ("metallic", "metallic"),
    ("metalness", "metallic"),
    ("displacement", "height"),
    ("height", "height"),
    ("normal", "normal"),
)


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


def builtin_workflow(prompt: str, size: int, checkpoint: str, steps: int, cfg: float, seed: int) -> dict:
    """A standard text-to-image graph, in ComfyUI's API format."""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE_PROMPT, "clip": ["4", 1]}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": size, "height": size, "batch_size": 1}},
        "3": {
            "class_type": "KSampler",
            "inputs": {
                "seed": seed,
                "steps": steps,
                "cfg": cfg,
                "sampler_name": "euler",
                "scheduler": "normal",
                "denoise": 1.0,
                "model": ["4", 0],
                "positive": ["6", 0],
                "negative": ["7", 0],
                "latent_image": ["5", 0],
            },
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "matgen_basecolor", "images": ["8", 0]}},
    }


def load_workflow(path: str) -> dict:
    """Read a workflow exported with 'Export (API)'. Raises ProviderError with a hint if it's wrong."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ProviderError(f"Workflow file not found: {path}") from None
    except (OSError, ValueError) as exc:
        raise ProviderError(f"Could not read the workflow file: {exc}") from None
    if isinstance(data, dict) and "nodes" in data and "links" in data:
        raise ProviderError(
            "That workflow was saved in ComfyUI's editor format. "
            "In ComfyUI use Workflow > Export (API) and pick that file instead."
        )
    if not isinstance(data, dict) or not all(
        isinstance(n, dict) and "class_type" in n for n in data.values()
    ):
        raise ProviderError("The workflow file is not a ComfyUI API workflow.")
    return data


def fill_placeholders(workflow: dict, values: dict) -> dict:
    """Replace %name% placeholders. A value that is exactly a placeholder takes the value's type."""
    found = set()

    def walk(obj):
        if isinstance(obj, dict):
            return {k: walk(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [walk(v) for v in obj]
        if isinstance(obj, str) and "%" in obj:
            for name, value in values.items():
                token = f"%{name}%"
                if obj == token:
                    found.add(name)
                    return value
                if token in obj:
                    found.add(name)
                    obj = obj.replace(token, str(value))
        return obj

    filled = walk(workflow)
    if "prompt" not in found:
        raise ProviderError("Your workflow has no %prompt% placeholder, so MatGen can't pass your prompt to it.")
    return filled


def map_name_for(filename: str) -> str | None:
    lower = filename.lower()
    for keyword, name in _MAP_KEYWORDS:
        if keyword in lower:
            return name
    return None


# ---------------------------------------------------------------------------
# A tiny WebSocket reader, only for ComfyUI's progress messages.
# The standard library has no WebSocket client; if anything goes wrong here
# we simply fall back to polling, which gives the same result without a %.
# ---------------------------------------------------------------------------


class _ProgressSocket:
    def __init__(self, sock: socket.socket, leftover: bytes) -> None:
        self._sock = sock
        self._buf = leftover

    @classmethod
    def open(cls, base_url: str, client_id: str, timeout: float = 5.0) -> "_ProgressSocket | None":
        parts = urllib.parse.urlparse(base_url)
        if parts.scheme != "http" or not parts.hostname:
            return None  # https would need TLS; polling works fine there
        port = parts.port or 80
        try:
            sock = socket.create_connection((parts.hostname, port), timeout=timeout)
            key = base64.b64encode(os.urandom(16)).decode()
            path = f"{parts.path.rstrip('/')}/ws?clientId={client_id}"
            sock.sendall(
                (
                    f"GET {path} HTTP/1.1\r\nHost: {parts.hostname}:{port}\r\n"
                    "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
                ).encode()
            )
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = sock.recv(4096)
                if not chunk:
                    raise OSError("closed during handshake")
                data += chunk
            head, leftover = data.split(b"\r\n\r\n", 1)
            if b" 101 " not in head.split(b"\r\n", 1)[0]:
                sock.close()
                return None
            return cls(sock, leftover)
        except OSError:
            return None

    def messages(self, timeout: float) -> list[dict]:
        """Wait up to ``timeout`` for data; return the JSON text messages received. Raises OSError when closed."""
        self._sock.settimeout(timeout)
        try:
            chunk = self._sock.recv(65536)
        except socket.timeout:
            chunk = None
        if chunk == b"":
            raise OSError("progress socket closed")
        if chunk:
            self._buf += chunk
        out = []
        while True:
            frame = self._next_frame()
            if frame is None:
                return out
            opcode, payload = frame
            if opcode == 1:
                try:
                    msg = json.loads(payload.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(msg, dict):
                    out.append(msg)
            elif opcode == 8:
                raise OSError("progress socket closed")
            elif opcode == 9:
                self._send(0xA, payload)  # pong
            # 2 = binary preview images, 0xA = pong: ignored

    def _next_frame(self):
        buf = self._buf
        if len(buf) < 2:
            return None
        opcode, length, idx = buf[0] & 0x0F, buf[1] & 0x7F, 2
        if length == 126:
            if len(buf) < 4:
                return None
            (length,), idx = struct.unpack(">H", buf[2:4]), 4
        elif length == 127:
            if len(buf) < 10:
                return None
            (length,), idx = struct.unpack(">Q", buf[2:10]), 10
        mask = b""
        if buf[1] & 0x80:
            mask, idx = buf[idx : idx + 4], idx + 4
        if len(buf) < idx + length:
            return None
        payload = buf[idx : idx + length]
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._buf = buf[idx + length :]
        return opcode, payload

    def _send(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)  # clients must mask what they send
        header = bytes([0x80 | opcode, 0x80 | len(payload)])  # control frames are < 126 bytes
        self._sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# The provider
# ---------------------------------------------------------------------------


class ComfyUIProvider(Provider):
    id = "comfyui"
    label = "ComfyUI (local)"
    description = "Your own ComfyUI server. Free and unlimited, uses your GPU. Built-in or custom workflow."
    requires_key = False
    tileable = False  # most checkpoints don't tile; untick Make Seamless if your workflow does

    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        base = (config.base_url or DEFAULT_URL).rstrip("/")
        timeout = min(config.timeout, 60.0)

        report(progress, "Connecting to ComfyUI")
        try:
            net.request(f"{base}/system_stats", timeout=min(timeout, 10.0))
        except ProviderError:
            raise ProviderError(
                f"ComfyUI is not running at {base}. Start it, or fix the server URL in the add-on preferences."
            ) from None

        steps = config.steps or DEFAULT_STEPS
        cfg = config.cfg or DEFAULT_CFG
        seed = random.randrange(2**32)
        if config.workflow_path:
            workflow = fill_placeholders(
                load_workflow(config.workflow_path),
                {
                    "prompt": prompt,
                    "negative": NEGATIVE_PROMPT,
                    "size": size,
                    "width": size,
                    "height": size,
                    "seed": seed,
                    "steps": steps,
                    "cfg": cfg,
                },
            )
        else:
            checkpoint = self._pick_checkpoint(base, config.model, timeout)
            workflow = builtin_workflow(prompt, size, checkpoint, steps, cfg, seed)

        client_id = uuid.uuid4().hex
        ws = _ProgressSocket.open(base, client_id)
        try:
            report(progress, "Sending workflow to ComfyUI")
            body, _ = net.request(
                f"{base}/prompt", payload={"prompt": workflow, "client_id": client_id}, timeout=timeout
            )
            prompt_id = _json(body).get("prompt_id")
            if not prompt_id:
                raise ProviderError("ComfyUI did not accept the workflow.")
            outputs = self._wait(base, prompt_id, ws, progress, timeout)
        finally:
            if ws is not None:
                ws.close()

        report(progress, "Downloading images from ComfyUI")
        return self._download(base, outputs, timeout)

    # ---- steps --------------------------------------------------------------

    def _pick_checkpoint(self, base: str, wanted: str, timeout: float) -> str:
        body, _ = net.request(f"{base}/object_info/CheckpointLoaderSimple", timeout=timeout)
        try:
            spec = _json(body)["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"]
            options = spec[0] if isinstance(spec[0], list) else spec[1]["options"]  # old / new formats
        except (KeyError, IndexError, TypeError):
            raise ProviderError("Could not read the list of checkpoints from ComfyUI.") from None
        if not options:
            raise ProviderError(
                "ComfyUI has no checkpoint models. Put one (e.g. an SDXL .safetensors) in "
                "ComfyUI/models/checkpoints and restart ComfyUI."
            )
        if not wanted:
            return options[0]
        if wanted in options:
            return wanted
        shown = ", ".join(options[:5]) + (" ..." if len(options) > 5 else "")
        raise ProviderError(f"Checkpoint '{wanted}' is not installed in ComfyUI. Installed: {shown}")

    def _wait(self, base, prompt_id, ws, progress, timeout) -> dict:
        deadline = time.monotonic() + WAIT_LIMIT
        last_poll = 0.0
        report(progress, "Waiting in ComfyUI queue")
        while time.monotonic() < deadline:
            if progress is not None and progress.cancelled:
                self._interrupt(base, prompt_id)
                progress.raise_if_cancelled()

            check_now = False
            if ws is not None:
                try:
                    for msg in ws.messages(timeout=0.5):
                        check_now |= self._on_message(msg, prompt_id, progress)
                except OSError:
                    ws = None  # fall back to polling
            else:
                time.sleep(0.5)

            now = time.monotonic()
            if check_now or now - last_poll >= 1.5:
                last_poll = now
                outputs = self._check_history(base, prompt_id, timeout)
                if outputs is not None:
                    return outputs
                if ws is None:
                    self._report_queue(base, prompt_id, progress, timeout)
        self._interrupt(base, prompt_id)
        raise ProviderError("ComfyUI took longer than 30 minutes. Try a smaller size or fewer steps.")

    @staticmethod
    def _on_message(msg: dict, prompt_id: str, progress) -> bool:
        """Handle one progress message. Returns True when the job looks finished."""
        kind, data = msg.get("type"), msg.get("data") or {}
        if data.get("prompt_id") not in (None, prompt_id):
            return False  # another job in the queue
        if kind == "progress" and data.get("max"):
            report(progress, "Generating", data.get("value", 0) / data["max"])
        elif kind == "execution_start":
            report(progress, "Generating")
        elif kind == "executing" and data.get("node") is None and data.get("prompt_id") == prompt_id:
            return True
        elif kind in ("execution_error", "execution_success", "execution_interrupted"):
            return True
        return False

    def _check_history(self, base, prompt_id, timeout) -> dict | None:
        body, _ = net.request(f"{base}/history/{prompt_id}", timeout=timeout)
        entry = _json(body).get(prompt_id)
        if not entry:
            return None  # not finished yet
        status = entry.get("status") or {}
        if status.get("status_str") == "error":
            raise ProviderError(f"ComfyUI failed: {_error_message(status)}")
        if not status.get("completed", True):
            return None
        return entry.get("outputs") or {}

    def _report_queue(self, base, prompt_id, progress, timeout) -> None:
        if progress is None:
            return
        try:
            body, _ = net.request(f"{base}/queue", timeout=timeout)
            queue = _json(body)
        except ProviderError:
            return
        if any(len(item) > 1 and item[1] == prompt_id for item in queue.get("queue_running", [])):
            report(progress, "Generating")
            return
        pending = [item for item in queue.get("queue_pending", []) if len(item) > 1]
        ahead = sum(1 for item in pending if item[1] != prompt_id and item[0] < _number_of(pending, prompt_id))
        report(progress, f"Waiting in ComfyUI queue ({ahead} ahead)" if ahead else "Waiting in ComfyUI queue")

    def _interrupt(self, base, prompt_id) -> None:
        for path, payload in (("/queue", {"delete": [prompt_id]}), ("/interrupt", {"prompt_id": prompt_id})):
            try:
                net.request(base + path, payload=payload, timeout=5.0)
            except ProviderError:
                pass

    def _download(self, base, outputs: dict, timeout) -> dict[str, bytes]:
        files = []
        for node_output in outputs.values():
            for img in (node_output or {}).get("images", []) if isinstance(node_output, dict) else []:
                if isinstance(img, dict) and img.get("filename"):
                    files.append(img)
        if not files:
            raise ProviderError("The ComfyUI workflow finished without saving an image. Add a Save Image node.")
        files.sort(key=lambda f: f.get("type") != "output")  # real outputs before previews

        result: dict[str, bytes] = {}
        unnamed = []
        for f in files:
            name = map_name_for(f["filename"])
            if name is None:
                unnamed.append(f)
            elif name not in result:
                result[name] = self._fetch(base, f, timeout)
        if "basecolor" not in result:
            if not unnamed:
                raise ProviderError("The ComfyUI workflow saved maps but no base color image.")
            result["basecolor"] = self._fetch(base, unnamed[0], timeout)
        return result

    def _fetch(self, base, f: dict, timeout) -> bytes:
        query = urllib.parse.urlencode(
            {"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")}
        )
        body, _ = net.request(f"{base}/view?{query}", timeout=timeout)
        if not detect_format(body):
            raise ProviderError(f"ComfyUI returned '{f['filename']}', which is not a PNG, JPEG or WebP image.")
        return body


def _json(body: bytes):
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ProviderError("ComfyUI returned something that is not JSON.") from None
    return data if isinstance(data, dict) else {}


def _number_of(pending: list, prompt_id: str) -> float:
    for item in pending:
        if item[1] == prompt_id:
            return item[0]
    return float("inf")


def _error_message(status: dict) -> str:
    for message in status.get("messages") or []:
        if isinstance(message, list) and len(message) == 2 and message[0] == "execution_error":
            data = message[1] or {}
            node = data.get("node_type", "")
            text = data.get("exception_message", "").strip() or "unknown error"
            return f"{node}: {text}" if node else text
    return "unknown error (see the ComfyUI console)"
