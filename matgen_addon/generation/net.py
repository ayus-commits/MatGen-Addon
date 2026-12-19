"""Minimal HTTP helpers built on the standard library (no `requests`)."""

from __future__ import annotations

import base64
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request

from .errors import ProviderError
from .imaging import detect_format

USER_AGENT = "MatGen-Blender/0.1"

_HTTP_HINTS = {
    401: "The API key was rejected (401). Check it in the add-on preferences.",
    402: "Out of credits (402). Add credits or switch provider.",
    403: "Access denied (403). The key may lack permission for this model.",
    404: "Model or endpoint not found (404). Check the model name in the add-on preferences.",
    429: "Rate limit or quota reached (429). Wait a bit or switch provider.",
    503: "The model is loading or busy (503). Try again in a moment.",
}


def _ssl_context() -> ssl.SSLContext:
    try:  # Blender bundles certifi; use it when present.
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _server_message(body: bytes) -> str:
    text = body.decode("utf-8", errors="replace").strip()
    try:
        obj = json.loads(text)
    except ValueError:
        return text[:200]
    if isinstance(obj, dict):
        errors = obj.get("errors")  # Cloudflare: {"success": false, "errors": [{"code", "message"}]}
        if isinstance(errors, list) and errors and isinstance(errors[0], dict) and errors[0].get("message"):
            return str(errors[0]["message"])[:300]
        err = obj.get("error", obj.get("message"))
        if isinstance(err, dict):
            err = err.get("message")
        if isinstance(err, str):
            return (err + _first_node_error(obj.get("node_errors")))[:400]
    return text[:200]


def _first_node_error(node_errors) -> str:
    """ComfyUI explains a rejected workflow per node: return the first reason, if any."""
    if not isinstance(node_errors, dict):
        return ""
    for node in node_errors.values():
        for err in (node.get("errors") or []) if isinstance(node, dict) else []:
            if isinstance(err, dict):
                detail = err.get("details") or err.get("message") or ""
                cls = node.get("class_type", "")
                return f" ({cls}: {detail})" if cls else f" ({detail})"
    return ""


def describe_http_error(code: int, body: bytes) -> str:
    base = _HTTP_HINTS.get(code, f"Request failed (HTTP {code}).")
    detail = _server_message(body)
    return f"{base} Server said: {detail}" if detail else base


def request(
    url: str,
    *,
    payload: dict | None = None,
    headers: dict | None = None,
    timeout: float = 120.0,
) -> tuple[bytes, str]:
    """POST ``payload`` as JSON (or GET when it is None). Returns (body, content_type)."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    all_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    if data is not None:
        all_headers.setdefault("Content-Type", "application/json")

    req = urllib.request.Request(url, data=data, headers=all_headers)
    context = _ssl_context() if url.lower().startswith("https") else None
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
            return resp.read(), resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raise ProviderError(describe_http_error(exc.code, exc.read()[:2000])) from None
    except (socket.timeout, TimeoutError):
        raise ProviderError("The request timed out. Try again or pick a smaller size.") from None
    except urllib.error.URLError as exc:
        host = urllib.parse.urlparse(url).netloc
        raise ProviderError(f"Could not reach {host}: {exc.reason}") from None


def image_bytes_from_response(body: bytes, timeout: float = 120.0) -> bytes:
    """Turn a provider response into encoded image bytes.

    Handles raw image bodies and JSON bodies carrying base64 data or a URL
    (``{"data": [{"b64_json": ...}]}``, ``{"images": [...]}`` and similar).
    """
    if detect_format(body):
        return body
    try:
        obj = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ProviderError("The provider returned something that is not an image.") from None

    candidate = _find_image_field(obj)
    if candidate is None:
        raise ProviderError("The provider's response did not contain an image.")
    if candidate.startswith(("http://", "https://")):
        fetched, _ = request(candidate, timeout=timeout)
        if detect_format(fetched):
            return fetched
        raise ProviderError("The image URL returned something that is not an image.")
    if "," in candidate[:100] and candidate.startswith("data:"):
        candidate = candidate.split(",", 1)[1]
    try:
        decoded = base64.b64decode(candidate)
    except ValueError:
        raise ProviderError("The provider returned invalid image data.") from None
    if not detect_format(decoded):
        raise ProviderError("The provider returned data that is not a known image format.")
    return decoded


def _find_image_field(obj) -> str | None:
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        for item in obj:
            found = _find_image_field(item)
            if found:
                return found
        return None
    if isinstance(obj, dict):
        for key in ("b64_json", "b64", "image", "url", "images", "data", "output"):
            if key in obj:
                found = _find_image_field(obj[key])
                if found:
                    return found
    return None
