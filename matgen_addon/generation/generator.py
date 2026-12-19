"""Glue between the UI and the providers. Pure Python, no Blender.

Two steps, split by thread:
  * ``generate_raw``    - slow, runs on a worker thread (network)
  * ``complete_maps``   - fast, runs on the main thread after Blender has
                          decoded the images into arrays (see derive.py)
"""

from __future__ import annotations

from .derive import Completion, complete_maps  # re-exported for the operator
from .errors import ProviderError
from .progress import Progress
from .prompt import build_prompt
from .providers import ProviderConfig, get_provider


def generate_raw(
    provider_id: str,
    user_prompt: str,
    size: int,
    config: ProviderConfig,
    progress: Progress | None = None,
) -> dict[str, bytes]:
    """Build the full prompt, call the provider, return encoded images by map name."""
    provider = get_provider(provider_id)
    images = provider.generate(build_prompt(user_prompt), size, config, progress)
    if progress is not None:
        progress.raise_if_cancelled()
    if "basecolor" not in images:
        raise ProviderError(f"{provider.label} did not return a base color image.")
    return images


__all__ = ["generate_raw", "complete_maps", "Completion"]
