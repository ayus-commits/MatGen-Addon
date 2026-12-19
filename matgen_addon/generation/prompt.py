"""Prompt helpers. Pure Python, no Blender."""

from __future__ import annotations

import re

_SUFFIX = (
    "seamless tileable PBR material texture, top-down flat orthographic view, "
    "even diffuse lighting, no shadows, no highlights, no reflections, "
    "high detail, uniform surface"
)


def clean_prompt(text: str) -> str:
    return " ".join(text.split())


def build_prompt(user_text: str) -> str:
    """Wrap the user's description with wording that suits a tileable albedo texture."""
    text = clean_prompt(user_text)
    if not text:
        raise ValueError("The prompt is empty.")
    return f"{text}, {_SUFFIX}"


def slugify(text: str, max_len: int = 32) -> str:
    """Make a safe file/material name fragment from the user's prompt."""
    slug = re.sub(r"[^A-Za-z0-9]+", "_", clean_prompt(text)).strip("_")
    return (slug[:max_len].strip("_") or "material")
