"""Hugging Face Inference Providers (text-to-image).

Uses the HF Inference route of the router:
    POST {base_url}/{model}   body: {"inputs": prompt, "parameters": {...}}

Heads-up: Hugging Face routes each model to different backend providers, and
the exact HTTP shape can vary between them. Free accounts only get a very small
monthly credit allowance, so this suits light testing. If a model is not served
on this route you will see a 404; change the model in the add-on preferences.
"""

from __future__ import annotations

from .. import net
from ..errors import ProviderError
from .base import Provider, ProviderConfig

DEFAULT_MODEL = "black-forest-labs/FLUX.1-schnell"
DEFAULT_BASE_URL = "https://router.huggingface.co/hf-inference/models"


class HuggingFaceProvider(Provider):
    id = "huggingface"
    label = "Hugging Face"
    description = "Hosted text-to-image via Hugging Face. Needs an access token."
    requires_key = True

    def generate(self, prompt: str, size: int, config: ProviderConfig) -> dict[str, bytes]:
        if not config.api_key:
            raise ProviderError("Add your Hugging Face token in the add-on preferences.")
        model = config.model or DEFAULT_MODEL
        base = (config.base_url or DEFAULT_BASE_URL).rstrip("/")
        body, _ = net.request(
            f"{base}/{model}",
            payload={"inputs": prompt, "parameters": {"width": size, "height": size}},
            headers={"Authorization": f"Bearer {config.api_key}", "Accept": "image/png"},
            timeout=config.timeout,
        )
        return {"basecolor": net.image_bytes_from_response(body, config.timeout)}
