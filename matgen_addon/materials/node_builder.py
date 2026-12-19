"""Build a Principled BSDF material from a set of images.

Node layout:

    Texture Coordinate (Object) -> Mapping -> Image Texture (box projection) x N
        basecolor  -> Base Color
        roughness  -> Math (multiply) -> Roughness
        metallic   -> Metallic            (or a plain number when there is no image)
        height     -> Bump                -> Normal
        normal     -> Normal Map          -> Normal   (only if there is no height map)

Why Bump instead of Normal Map by default: a tangent-space normal map needs UV
coordinates to know which way is "right" on the surface. We project the
textures in 3D (box projection) so there are no UVs, and the Bump node works
from the height map without them. Once UV modes exist, ``normal_mode='NORMAL_MAP'``
wires the normal image instead.
"""

from __future__ import annotations

import bpy

TAG = "matgen"  # custom property marking materials created by this add-on

ROUGHNESS_NODE = "MatGen Roughness Multiplier"
BUMP_NODE = "MatGen Bump"
NORMAL_MAP_NODE = "MatGen Normal Map"

_SRGB_MAPS = {"basecolor"}


def build_material(
    name: str,
    images: dict[str, bpy.types.Image],
    *,
    metallic_value: float = 0.0,
    normal_mode: str = "BUMP",
    prompt: str = "",
) -> bpy.types.Material:
    """Create and return a new material. ``images`` maps map names to loaded images."""
    if "basecolor" not in images:
        raise ValueError("A basecolor image is required.")

    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    mat[TAG] = True
    mat["matgen_prompt"] = prompt
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()

    # --- shader + output ----------------------------------------------------
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (800, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (500, 0)
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

    # --- shared coordinates -------------------------------------------------
    coords = nodes.new("ShaderNodeTexCoord")
    coords.location = (-900, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.location = (-700, 0)
    links.new(coords.outputs["Object"], mapping.inputs["Vector"])

    def image_node(key: str, y: float):
        image = images[key]
        image.colorspace_settings.name = "sRGB" if key in _SRGB_MAPS else "Non-Color"
        node = nodes.new("ShaderNodeTexImage")
        node.label = f"MatGen {key}"
        node.image = image
        node.projection = "BOX"
        node.projection_blend = 0.25
        node.interpolation = "Linear"
        node.extension = "REPEAT"
        node.location = (-450, y)
        links.new(mapping.outputs["Vector"], node.inputs["Vector"])
        return node

    # --- base color ---------------------------------------------------------
    base_tex = image_node("basecolor", 300)
    links.new(base_tex.outputs["Color"], bsdf.inputs["Base Color"])

    # --- roughness (with a multiplier you can tweak in the panel) -----------
    if "roughness" in images:
        rough_tex = image_node("roughness", 0)
        mult = nodes.new("ShaderNodeMath")
        mult.name = mult.label = ROUGHNESS_NODE
        mult.operation = "MULTIPLY"
        mult.use_clamp = True
        mult.inputs[1].default_value = 1.0
        mult.location = (-100, 0)
        links.new(rough_tex.outputs["Color"], mult.inputs[0])
        links.new(mult.outputs["Value"], bsdf.inputs["Roughness"])

    # --- metallic -----------------------------------------------------------
    if "metallic" in images:
        metal_tex = image_node("metallic", -300)
        links.new(metal_tex.outputs["Color"], bsdf.inputs["Metallic"])
    else:
        bsdf.inputs["Metallic"].default_value = float(metallic_value)

    # --- surface detail -----------------------------------------------------
    use_bump = "height" in images and (normal_mode == "BUMP" or "normal" not in images)
    if use_bump:
        height_tex = image_node("height", -600)
        bump = nodes.new("ShaderNodeBump")
        bump.name = bump.label = BUMP_NODE
        bump.inputs["Strength"].default_value = 1.0
        bump.inputs["Distance"].default_value = 0.02
        bump.location = (100, -300)
        links.new(height_tex.outputs["Color"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    elif "normal" in images:
        normal_tex = image_node("normal", -600)
        normal_map = nodes.new("ShaderNodeNormalMap")
        normal_map.name = normal_map.label = NORMAL_MAP_NODE
        normal_map.space = "TANGENT"
        normal_map.location = (100, -300)
        links.new(normal_tex.outputs["Color"], normal_map.inputs["Color"])
        links.new(normal_map.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def assign_material(obj: bpy.types.Object, mat: bpy.types.Material) -> None:
    """Put ``mat`` on the object: replace the active slot, or add one if there are none."""
    if obj.material_slots:
        obj.active_material = mat
    else:
        obj.data.materials.append(mat)


def find_controls(mat: bpy.types.Material | None) -> list[tuple[str, bpy.types.NodeSocket]]:
    """Sockets the panel can expose as sliders: (label, socket) pairs."""
    if mat is None or not mat.use_nodes or TAG not in mat:
        return []
    nodes = mat.node_tree.nodes
    controls = []
    if ROUGHNESS_NODE in nodes:
        controls.append(("Roughness", nodes[ROUGHNESS_NODE].inputs[1]))
    if BUMP_NODE in nodes:
        controls.append(("Bump Strength", nodes[BUMP_NODE].inputs["Strength"]))
    if NORMAL_MAP_NODE in nodes:
        controls.append(("Normal Strength", nodes[NORMAL_MAP_NODE].inputs["Strength"]))
    return controls
