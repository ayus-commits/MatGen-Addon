"""Hugging Face Inference Providers (text-to-image).

All requests go through the Hugging Face router, billed to your HF account:

    {router}/{inference_provider}/...

Each inference provider expects its own request shape, and most know the model
under their own id. So for anything other than ``hf-inference`` we first ask
the Hub which providers serve the model, and under which id:

    GET https://huggingface.co/api/models/{model}?expand[]=inferenceProviderMapping

``auto`` takes the first provider in that list that we support. The Hub orders
the list by your preferences at huggingface.co/settings/inference-providers.

The request shapes follow the official ``huggingface_hub`` client.
Free accounts only get a very small monthly credit allowance.
"""

from __future__ import annotations

import json
import time
import urllib.parse

from .. import net
from ..errors import ProviderError
from ..progress import Progress, report
from .base import Provider, ProviderConfig

DEFAULT_MODEL = "black-forest-labs/FLUX.1-schnell"
DEFAULT_PROVIDER = "auto"
DEFAULT_ROUTER_URL = "https://router.huggingface.co"
HUB_MODELS_URL = "https://huggingface.co/api/models"  # module-level so tests can point it elsewhere

# Providers with a text-to-image route that we know how to call.
KNOWN_PROVIDERS = ("hf-inference", "fal-ai", "replicate", "wavespeed")
SUPPORTED_PROVIDERS = ("auto",) + KNOWN_PROVIDERS

_TASK = "text-to-image"
_WAVESPEED_API = "https://api.wavespeed.ai"


# ---------------------------------------------------------------------------
# Which provider, and which model id
# ---------------------------------------------------------------------------


def fetch_provider_mapping(model: str, config: ProviderConfig) -> list[dict]:
    """Return the Hub's provider mapping for ``model`` as a list of dicts with a 'provider' key."""
    url = f"{HUB_MODELS_URL}/{model}?{urllib.parse.urlencode({'expand[]': 'inferenceProviderMapping'})}"
    body, _ = net.request(
        url, headers={"Authorization": f"Bearer {config.api_key}"}, timeout=config.timeout
    )
    try:
        mapping = json.loads(body.decode("utf-8")).get("inferenceProviderMapping")
    except (ValueError, UnicodeDecodeError, AttributeError):
        raise ProviderError("Hugging Face returned an unexpected answer about the model.") from None
    # The Hub has used both a dict keyed by provider and a list of entries.
    if isinstance(mapping, dict):
        return [{**value, "provider": name} for name, value in mapping.items() if isinstance(value, dict)]
    if isinstance(mapping, list):
        return [entry for entry in mapping if isinstance(entry, dict) and "provider" in entry]
    return []


def resolve_provider(model: str, wanted: str, config: ProviderConfig) -> tuple[str, str]:
    """Return (inference provider, provider's own model id) for ``model``."""
    wanted = (wanted or DEFAULT_PROVIDER).strip().lower()
    if wanted not in SUPPORTED_PROVIDERS:
        raise ProviderError(
            f"Unknown inference provider '{wanted}'. Use one of: {', '.join(SUPPORTED_PROVIDERS)}."
        )
    if wanted == "hf-inference":
        return wanted, model  # HF's own service uses the Hub model id directly

    entries = [e for e in fetch_provider_mapping(model, config) if e.get("task") == _TASK]
    if wanted == "auto":
        entries = [e for e in entries if e["provider"] in KNOWN_PROVIDERS]
        if not entries:
            raise ProviderError(
                f"No supported inference provider serves '{model}' for text-to-image. "
                "Pick another model in the add-on preferences."
            )
        entry = entries[0]
    else:
        entry = next((e for e in entries if e["provider"] == wanted), None)
        if entry is None:
            available = ", ".join(e["provider"] for e in entries) or "none"
            raise ProviderError(
                f"'{model}' is not available on {wanted} for text-to-image "
                f"(available: {available}). Change the inference provider or the model."
            )
    provider_model = entry.get("providerId") or entry.get("provider_id")
    if not provider_model:
        raise ProviderError(f"Hugging Face did not say which model id {entry['provider']} uses.")
    return entry["provider"], provider_model


# ---------------------------------------------------------------------------
# One function per inference provider. Each returns encoded image bytes.
# ---------------------------------------------------------------------------


def _hf_inference(router, model, prompt, size, headers, config):
    body, _ = net.request(
        f"{router}/hf-inference/models/{model}",
        payload={"inputs": prompt, "parameters": {"width": size, "height": size}},
        headers={**headers, "Accept": "image/png"},
        timeout=config.timeout,
    )
    return net.image_bytes_from_response(body, config.timeout)


def _fal_ai(router, model, prompt, size, headers, config):
    body, _ = net.request(
        f"{router}/fal-ai/{model}",
        payload={"prompt": prompt, "image_size": {"width": size, "height": size}},
        headers=headers,
        timeout=config.timeout,
    )
    return net.image_bytes_from_response(body, config.timeout)  # {"images": [{"url": ...}]}


def _replicate(router, model, prompt, size, headers, config):
    payload = {"input": {"prompt": prompt, "width": size, "height": size}}
    if ":" in model:  # "owner/name:version" pins a version
        url = f"{router}/replicate/v1/predictions"
        payload["version"] = model.split(":", 1)[1]
    else:
        url = f"{router}/replicate/v1/models/{model}/predictions"
    body, _ = net.request(url, payload=payload, headers={**headers, "Prefer": "wait"}, timeout=config.timeout)
    try:
        output = json.loads(body.decode("utf-8")).get("output")
    except (ValueError, UnicodeDecodeError, AttributeError):
        raise ProviderError("Replicate returned something that is not JSON.") from None
    if isinstance(output, list):
        output = output[0] if output else None
    if not isinstance(output, str):
        raise ProviderError("Replicate did not finish the image in time. Try again.")
    return net.image_bytes_from_response(json.dumps({"url": output}).encode(), config.timeout)


def _wavespeed(router, model, prompt, size, headers, config):
    body, _ = net.request(
        f"{router}/wavespeed/api/v3/{model}",
        payload={"prompt": prompt, "width": size, "height": size},
        headers=headers,
        timeout=config.timeout,
    )
    try:
        poll_url = json.loads(body.decode("utf-8"))["data"]["urls"]["get"]
    except (ValueError, UnicodeDecodeError, KeyError, TypeError):
        raise ProviderError("WaveSpeed did not return a job to wait for.") from None
    if poll_url.startswith(_WAVESPEED_API):  # keep going through the router with the HF token
        poll_url = f"{router}/wavespeed" + poll_url[len(_WAVESPEED_API):]

    deadline = time.monotonic() + config.timeout
    while time.monotonic() < deadline:
        body, _ = net.request(poll_url, headers=headers, timeout=config.timeout)
        try:
            data = json.loads(body.decode("utf-8"))["data"]
        except (ValueError, UnicodeDecodeError, KeyError, TypeError):
            raise ProviderError("WaveSpeed returned an unexpected status answer.") from None
        status = data.get("status")
        if status == "completed":
            outputs = data.get("outputs") or []
            if not outputs:
                raise ProviderError("WaveSpeed finished without an image.")
            return net.image_bytes_from_response(json.dumps({"url": outputs[0]}).encode(), config.timeout)
        if status == "failed":
            raise ProviderError(f"WaveSpeed failed: {data.get('error') or 'no reason given'}")
        time.sleep(0.5)
    raise ProviderError("WaveSpeed took too long. Try again.")


_CALLERS = {
    "hf-inference": _hf_inference,
    "fal-ai": _fal_ai,
    "replicate": _replicate,
    "wavespeed": _wavespeed,
}


class HuggingFaceProvider(Provider):
    id = "huggingface"
    label = "Hugging Face"
    description = "Hosted text-to-image via Hugging Face. Needs an access token."
    requires_key = True

    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        if not config.api_key:
            raise ProviderError("Add your Hugging Face token in the add-on preferences.")
        model = config.model or DEFAULT_MODEL
        router = (config.base_url or DEFAULT_ROUTER_URL).rstrip("/")
        report(progress, "Looking up the model on Hugging Face")
        inference_provider, provider_model = resolve_provider(model, config.inference_provider, config)
        headers = {"Authorization": f"Bearer {config.api_key}"}
        report(progress, f"Waiting for Hugging Face ({inference_provider})")
        image = _CALLERS[inference_provider](router, provider_model, prompt, size, headers, config)
        return {"basecolor": image}
