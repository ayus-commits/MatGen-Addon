"""The provider interface.

A provider turns a prompt into encoded image bytes. It returns a dict mapping
map names to bytes, for example ``{"basecolor": b"...png..."}``. Image-only
providers return just ``basecolor``; PBR-native providers (ComfyUI, later) can
also return ``roughness``, ``height``, ``normal`` and ``metallic``. Whatever is
missing gets derived afterwards (see ``derive.py``).

Providers run on a worker thread, so they must not import or use ``bpy``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from ..progress import Progress

MAP_NAMES = ("basecolor", "roughness", "metallic", "height", "normal")


@dataclass(frozen=True)
class ProviderConfig:
    api_key: str = ""
    model: str = ""
    base_url: str = ""
    timeout: float = 120.0
    # Hugging Face only: which inference provider serves the model
    # ("auto", "hf-inference", "fal-ai", ...). Ignored by other providers.
    inference_provider: str = ""
    # Cloudflare only.
    account_id: str = ""
    steps: int = 0  # 0 = the provider's default
    # ComfyUI only.
    workflow_path: str = ""  # an API-format workflow JSON; empty = MatGen's built-in workflow
    cfg: float = 0.0  # 0 = the provider's default


class Provider(ABC):
    id: str = ""
    label: str = ""
    description: str = ""
    requires_key: bool = True
    # True if the images already repeat without seams, so the seamless pass is skipped.
    tileable: bool = False

    @abstractmethod
    def generate(
        self, prompt: str, size: int, config: ProviderConfig, progress: Progress | None = None
    ) -> dict[str, bytes]:
        """Return encoded images keyed by map name. Raise ProviderError on failure.

        ``progress`` (may be None) is for reporting what is happening and for
        noticing when the user cancels; see progress.py.
        """
