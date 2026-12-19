"""Provider registry. To add a provider: write a class, add it to _PROVIDERS."""

from __future__ import annotations

from .base import MAP_NAMES, Provider, ProviderConfig
from .cloudflare import CloudflareProvider
from .comfyui import ComfyUIProvider
from .huggingface import HuggingFaceProvider
from .offline import OfflineTestProvider
from .openai import OpenAIProvider

_PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        HuggingFaceProvider(),
        CloudflareProvider(),
        ComfyUIProvider(),
        OpenAIProvider(),
        OfflineTestProvider(),
    )
}

DEFAULT_PROVIDER_ID = HuggingFaceProvider.id


def get_provider(provider_id: str) -> Provider:
    try:
        return _PROVIDERS[provider_id]
    except KeyError:
        raise KeyError(f"Unknown provider '{provider_id}'.") from None


def list_providers() -> list[Provider]:
    return list(_PROVIDERS.values())


__all__ = [
    "MAP_NAMES",
    "Provider",
    "ProviderConfig",
    "DEFAULT_PROVIDER_ID",
    "get_provider",
    "list_providers",
]
