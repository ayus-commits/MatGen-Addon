"""OpenAI image generation.

    POST {base_url}/images/generations

Image sizes are limited by the API (the newer image models return 1024x1024),
so the "resolution" setting is only a request; the real size is whatever comes
back. Costs money per image.
"""

from __future__ import annotations

from .. import net
from ..errors import ProviderError
from ..progress import Progress, report
from .base import Provider, ProviderConfig

DEFAULT_MODEL = "gpt-image-1"
DEFAULT_BASE_URL = "https://api.openai.com/v1"


def _pick_size(model: str, requested: int) -> str:
    if model == "dall-e-2":
        nearest = min((256, 512, 1024), key=lambda s: abs(s - requested))
        return f"{nearest}x{nearest}"
    return "1024x1024"


class OpenAIProvider(Provider):
    id = "openai"
    label = "OpenAI"
    description = "OpenAI image generation. Needs an API key and bills per image."
    requires_key = True

    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        if not config.api_key:
            raise ProviderError("Add your OpenAI API key in the add-on preferences.")
        model = config.model or DEFAULT_MODEL
        base = (config.base_url or DEFAULT_BASE_URL).rstrip("/")
        payload = {"model": model, "prompt": prompt, "n": 1, "size": _pick_size(model, size)}
        if model.startswith("dall-e"):
            payload["response_format"] = "b64_json"  # gpt-image models always return base64
        report(progress, "Waiting for OpenAI")
        body, _ = net.request(
            f"{base}/images/generations",
            payload=payload,
            headers={"Authorization": f"Bearer {config.api_key}"},
            timeout=config.timeout,
        )
        return {"basecolor": net.image_bytes_from_response(body, config.timeout)}
