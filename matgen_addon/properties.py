"""Scene properties shown in the MatGen panel (stored as ``scene.matgen``)."""

import bpy
from bpy.props import BoolProperty, EnumProperty, PointerProperty, StringProperty
from bpy.types import PropertyGroup

from .generation.providers import DEFAULT_PROVIDER_ID, list_providers

_PROVIDER_ITEMS = [(p.id, p.label, p.description) for p in list_providers()]

_RESOLUTION_ITEMS = [
    ("512", "512 px", "Fast, lower detail"),
    ("1024", "1024 px", "Good default"),
    ("2048", "2048 px", "Slower, more detail (provider permitting)"),
]


class MatGenProperties(PropertyGroup):
    prompt: StringProperty(
        name="Prompt",
        description="Describe the material, e.g. 'weathered oak planks'",
        default="",
    )
    provider: EnumProperty(
        name="Provider",
        description="Which service generates the image",
        items=_PROVIDER_ITEMS,
        default=DEFAULT_PROVIDER_ID,
    )
    resolution: EnumProperty(
        name="Resolution",
        description="Requested texture size",
        items=_RESOLUTION_ITEMS,
        default="1024",
    )
    # Runtime state. SKIP_SAVE keeps a stale "running" flag out of saved files.
    is_running: BoolProperty(default=False, options={"SKIP_SAVE"})
    status: StringProperty(default="", options={"SKIP_SAVE"})


def register():
    bpy.utils.register_class(MatGenProperties)
    bpy.types.Scene.matgen = PointerProperty(type=MatGenProperties)


def unregister():
    del bpy.types.Scene.matgen
    bpy.utils.unregister_class(MatGenProperties)
