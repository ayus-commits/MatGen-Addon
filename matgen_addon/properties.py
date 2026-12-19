"""Properties shown in the MatGen panel.

  * ``scene.matgen``    - prompt, provider, resolution, status
  * ``material.matgen`` - the texture tweaks of one MatGen material (placement,
                          colour, surface). Changing one updates the nodes live.
"""

import math

import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

from .generation.providers import DEFAULT_PROVIDER_ID, list_providers
from .materials.node_builder import apply_settings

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
    seamless: BoolProperty(
        name="Make Seamless",
        description="Blend the image's edges so the texture repeats without visible seams. "
        "Turn it off to keep the image exactly as generated (e.g. one big feature, or no repeats)",
        default=True,
    )
    # Whether a generation is running, its progress and messages live in runtime.py,
    # outside Blender's data, so Ctrl+Z can't rewind them.


def _apply(settings, _context):
    apply_settings(settings.id_data, settings)


# Which settings belong to which panel section (used by Reset and by regenerate).
PLACEMENT_KEYS = ("coordinates", "scale", "stretch", "offset", "rotation", "edge_blend")
COLOR_KEYS = ("hue_shift", "saturation", "brightness", "contrast")
SURFACE_KEYS = ("roughness", "metallic", "bump_strength", "bump_depth", "invert_bump")


class MatGenMaterialSettings(PropertyGroup):
    # --- placement ----------------------------------------------------------
    coordinates: EnumProperty(
        name="Mapping",
        items=[
            ("OBJECT", "Real Size", "The pattern keeps the same real-world size on every object "
             "(1 tile = 1 Blender unit at scale 1). Best for consistent results across a scene"),
            ("GENERATED", "Fit to Object", "One tile stretches over the object's bounding box at scale 1, "
             "whatever the object's size. Handy for very large or very small objects"),
        ],
        default="OBJECT",
        update=_apply,
    )
    scale: FloatProperty(
        name="Scale",
        description="Size of the pattern. Higher makes it bigger, lower makes it smaller and repeat more",
        default=1.0, min=0.001, max=1000.0, soft_min=0.05, soft_max=10.0, step=10, precision=2,
        update=_apply,
    )
    stretch: FloatVectorProperty(
        name="Stretch",
        description="Extra size per axis, on top of Scale. Use it to stretch planks or tiles in one direction",
        size=3, default=(1.0, 1.0, 1.0), min=0.001, max=1000.0, soft_min=0.1, soft_max=10.0,
        step=10, precision=2, subtype="XYZ",
        update=_apply,
    )
    offset: FloatVectorProperty(
        name="Shift",
        description="Slide the pattern, in tiles (0.5 = half a tile). Use it to move seams or knots out of view",
        size=3, default=(0.0, 0.0, 0.0), soft_min=-1.0, soft_max=1.0, step=1, precision=3, subtype="XYZ",
        update=_apply,
    )
    rotation: FloatVectorProperty(
        name="Rotation",
        description="Turn the pattern, e.g. Z 90 degrees to run wood grain the other way",
        size=3, default=(0.0, 0.0, 0.0), subtype="EULER", unit="ROTATION",
        soft_min=-2 * math.pi, soft_max=2 * math.pi,
        update=_apply,
    )
    edge_blend: FloatProperty(
        name="Edge Blend",
        description="How softly the texture blends where the object turns a corner. "
        "Raise it to hide hard seams on rounded objects, lower it for crisp boxes",
        default=0.25, min=0.0, max=1.0, subtype="FACTOR",
        update=_apply,
    )
    # --- colour -------------------------------------------------------------
    hue_shift: FloatProperty(
        name="Hue", description="Shift the colours around the colour wheel",
        default=0.0, min=-0.5, max=0.5, subtype="FACTOR", update=_apply,
    )
    saturation: FloatProperty(
        name="Saturation", description="0 = grey, 1 = as generated, 2 = very colourful",
        default=1.0, min=0.0, max=2.0, subtype="FACTOR", update=_apply,
    )
    brightness: FloatProperty(
        name="Brightness", description="Darken (below 1) or lighten (above 1) the colours",
        default=1.0, min=0.0, max=3.0, soft_max=2.0, subtype="FACTOR", update=_apply,
    )
    contrast: FloatProperty(
        name="Contrast", description="Flatten (negative) or punch up (positive) the difference between light and dark",
        default=0.0, min=-1.0, max=1.0, subtype="FACTOR", update=_apply,
    )
    # --- surface ------------------------------------------------------------
    roughness: FloatProperty(
        name="Roughness", description="Multiplies the roughness map. Lower = shinier, higher = more matte",
        default=1.0, min=0.0, max=2.0, subtype="FACTOR", update=_apply,
    )
    metallic: FloatProperty(
        name="Metallic", description="0 = non-metal (wood, stone, fabric), 1 = bare metal",
        default=0.0, min=0.0, max=1.0, subtype="FACTOR", update=_apply,
    )
    bump_strength: FloatProperty(
        name="Bump Strength", description="How strongly the surface detail shows. 0 turns it off",
        default=1.0, min=0.0, max=1.0, subtype="FACTOR", update=_apply,
    )
    bump_depth: FloatProperty(
        name="Bump Depth", description="How deep the surface detail looks, in Blender units",
        default=0.02, min=0.0, max=1.0, soft_max=0.2, step=0.1, precision=3, subtype="DISTANCE",
        update=_apply,
    )
    invert_bump: BoolProperty(
        name="Invert Bump", description="Swap raised and sunken areas (e.g. if mortar lines stick out instead of in)",
        default=False, update=_apply,
    )


_CLASSES = (MatGenProperties, MatGenMaterialSettings)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.matgen = PointerProperty(type=MatGenProperties)
    bpy.types.Material.matgen = PointerProperty(type=MatGenMaterialSettings)


def unregister():
    del bpy.types.Material.matgen
    del bpy.types.Scene.matgen
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
