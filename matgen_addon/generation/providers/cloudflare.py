"""Cloudflare Workers AI (text-to-image).

    POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}
    Authorization: Bearer {api_token}

Every Cloudflare account gets a free daily allowance (10,000 "Neurons",
reset at 00:00 UTC). On the free Workers plan requests simply fail once it is
used up, so nothing is billed. The token needs the "Workers AI" Read and Edit
permissions.

FLUX.1 [schnell] only accepts ``prompt`` (max 2048 characters) and ``steps``
(max 8). It has no size option, so the resolution setting does not apply and
the image comes back at the model's own size. The REST answer is
``{"result": {"image": "<base64 JPEG>"}, "success": true, ...}``.
"""

from __future__ import annotations

import base64
import binascii
import json

from .. import net
from ..errors import ProviderError
from ..imaging import detect_format
from ..progress import Progress, report
from .base import Provider, ProviderConfig

DEFAULT_MODEL = "@cf/black-forest-labs/flux-1-schnell"
DEFAULT_BASE_URL = "https://api.cloudflare.com/client/v4"
DEFAULT_STEPS = 4
MAX_STEPS = 8
MAX_PROMPT_CHARS = 2048


def _image_from_response(body: bytes) -> bytes:
    if detect_format(body):  # some Workers AI image models answer with raw PNG bytes
        return body
    try:
        obj = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ProviderError("Cloudflare returned something that is not an image.") from None
    result = obj.get("result") if isinstance(obj, dict) else None
    encoded = result.get("image") if isinstance(result, dict) else None
    if not isinstance(encoded, str) or not encoded:
        raise ProviderError("Cloudflare's response did not contain an image.")
    try:
        image = base64.b64decode(encoded)
    except (ValueError, binascii.Error):
        raise ProviderError("Cloudflare returned invalid image data.") from None
    if not detect_format(image):
        raise ProviderError("Cloudflare returned data that is not a known image format.")
    return image


class CloudflareProvider(Provider):
    id = "cloudflare"
    label = "Cloudflare Workers AI"
    description = "FLUX.1 schnell on Cloudflare. Free daily allowance. Needs an account ID and API token."
    requires_key = True

    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        if not config.account_id:
            raise ProviderError("Add your Cloudflare account ID in the add-on preferences.")
        if not config.api_key:
            raise ProviderError("Add your Cloudflare API token in the add-on preferences.")
        model = config.model or DEFAULT_MODEL
        base = (config.base_url or DEFAULT_BASE_URL).rstrip("/")

        payload: dict = {"prompt": prompt[:MAX_PROMPT_CHARS]}
        if "flux-1-schnell" in model:  # its schema rejects unknown keys, so send steps only to it
            payload["steps"] = max(1, min(MAX_STEPS, config.steps or DEFAULT_STEPS))

        report(progress, "Waiting for Cloudflare")
        body, _ = net.request(
            f"{base}/accounts/{config.account_id}/ai/run/{model}",
            payload=payload,
            headers={"Authorization": f"Bearer {config.api_key}"},
            timeout=config.timeout,
        )
        return {"basecolor": _image_from_response(body)}
