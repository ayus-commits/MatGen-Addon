"""Build a Principled BSDF material from a set of images, and apply the panel's tweaks to it.

Node layout:

    Texture Coordinate (Object or Generated) -> Mapping -> Image Texture (box projection) x N
        basecolor  -> Hue/Saturation/Value -> Brightness/Contrast -> Base Color
        roughness  -> Math (multiply)      -> Roughness
        metallic   -> Metallic            (or a plain number when there is no image)
        height     -> Bump                -> Normal
        normal     -> Normal Map          -> Normal   (only if there is no height map)

Why Bump instead of Normal Map by default: a tangent-space normal map needs UV
coordinates to know which way is "right" on the surface. We project the
textures in 3D (box projection) so there are no UVs, and the Bump node works
from the height map without them. Once UV modes exist, ``normal_mode='NORMAL_MAP'``
wires the normal image instead.

The user's tweaks (scale, shift, rotation, colour, roughness...) live in
``material.matgen`` (see properties.py). ``apply_settings`` writes them into
the nodes; it finds nodes by name, so it also works on older MatGen materials
and simply skips nodes they don't have.
"""

from __future__ import annotations

import bpy

TAG = "matgen"  # custom property marking materials created by this add-on
METALLIC_GUESS = "matgen_metallic_guess"  # what "Reset" puts back for metallic

COORDS_NODE = "MatGen Coordinates"
MAPPING_NODE = "MatGen Mapping"
HSV_NODE = "MatGen Hue Saturation"
CONTRAST_NODE = "MatGen Brightness Contrast"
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
    mat[METALLIC_GUESS] = float(metallic_value)
    tree = mat.node_tree
    nodes, links = tree.nodes, tree.links
    nodes.clear()

    # --- shader + output ----------------------------------------------------
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (1000, 0)
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (700, 0)
    links.new(bsdf.outputs["BSDF"], output.inputs["Surface"])

    # --- shared coordinates -------------------------------------------------
    coords = nodes.new("ShaderNodeTexCoord")
    coords.name = coords.label = COORDS_NODE
    coords.location = (-900, 0)
    mapping = nodes.new("ShaderNodeMapping")
    mapping.name = mapping.label = MAPPING_NODE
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

    # --- base color, through colour adjustments ----------------------------
    base_tex = image_node("basecolor", 300)
    hsv = nodes.new("ShaderNodeHueSaturation")
    hsv.name = hsv.label = HSV_NODE
    hsv.location = (-100, 350)
    contrast = nodes.new("ShaderNodeBrightContrast")
    contrast.name = contrast.label = CONTRAST_NODE
    contrast.location = (150, 350)
    links.new(base_tex.outputs["Color"], hsv.inputs["Color"])
    links.new(hsv.outputs["Color"], contrast.inputs["Color"])
    links.new(contrast.outputs["Color"], bsdf.inputs["Base Color"])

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
        bump.location = (300, -300)
        links.new(height_tex.outputs["Color"], bump.inputs["Height"])
        links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    elif "normal" in images:
        normal_tex = image_node("normal", -600)
        normal_map = nodes.new("ShaderNodeNormalMap")
        normal_map.name = normal_map.label = NORMAL_MAP_NODE
        normal_map.space = "TANGENT"
        normal_map.location = (300, -300)
        links.new(normal_tex.outputs["Color"], normal_map.inputs["Color"])
        links.new(normal_map.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def assign_material(obj: bpy.types.Object, mat: bpy.types.Material) -> None:
    """Put ``mat`` on the object: replace the active slot, or add one if there are none."""
    if obj.material_slots:
        obj.active_material = mat
    else:
        obj.data.materials.append(mat)


# ---------------------------------------------------------------------------
# Finding nodes and applying the panel's tweaks
# ---------------------------------------------------------------------------


def is_matgen(mat: bpy.types.Material | None) -> bool:
    return mat is not None and mat.use_nodes and TAG in mat


def find_mapping(mat: bpy.types.Material | None) -> bpy.types.ShaderNode | None:
    """The Mapping node all textures share (older MatGen materials have it unnamed)."""
    if not is_matgen(mat):
        return None
    nodes = mat.node_tree.nodes
    if MAPPING_NODE in nodes:
        return nodes[MAPPING_NODE]
    return next((n for n in nodes if n.type == "MAPPING"), None)


def _bsdf(mat):
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def has_metallic_map(mat: bpy.types.Material | None) -> bool:
    bsdf = _bsdf(mat) if is_matgen(mat) else None
    return bool(bsdf and bsdf.inputs["Metallic"].links)


def has_node(mat: bpy.types.Material | None, name: str) -> bool:
    return is_matgen(mat) and name in mat.node_tree.nodes


def apply_settings(mat: bpy.types.Material, s) -> None:
    """Write the tweak values in ``s`` (a MatGenMaterialSettings) into the material's nodes."""
    if not is_matgen(mat):
        return
    nodes, links = mat.node_tree.nodes, mat.node_tree.links

    # Placement. The Mapping node multiplies coordinates, so a bigger pattern
    # needs a smaller factor. Shift is applied after scaling, so it is in tiles.
    mapping = find_mapping(mat)
    if mapping is not None:
        size = [max(s.scale * k, 1e-4) for k in s.stretch]
        mapping.inputs["Scale"].default_value = [1.0 / v for v in size]
        mapping.inputs["Location"].default_value = tuple(s.offset)
        mapping.inputs["Rotation"].default_value = tuple(s.rotation)
        vec_in = mapping.inputs["Vector"]
        coords = vec_in.links[0].from_node if vec_in.links else None
        if coords is not None and coords.type == "TEX_COORD":
            wanted = coords.outputs["Generated" if s.coordinates == "GENERATED" else "Object"]
            if vec_in.links[0].from_socket != wanted:
                links.new(wanted, vec_in)
    for node in nodes:
        if node.type == "TEX_IMAGE":
            node.projection_blend = s.edge_blend

    # Colour.
    if HSV_NODE in nodes:
        hsv = nodes[HSV_NODE]
        hsv.inputs["Hue"].default_value = 0.5 + s.hue_shift
        hsv.inputs["Saturation"].default_value = s.saturation
        hsv.inputs["Value"].default_value = s.brightness
    if CONTRAST_NODE in nodes:
        nodes[CONTRAST_NODE].inputs["Contrast"].default_value = s.contrast

    # Surface.
    if ROUGHNESS_NODE in nodes:
        nodes[ROUGHNESS_NODE].inputs[1].default_value = s.roughness
    if BUMP_NODE in nodes:
        bump = nodes[BUMP_NODE]
        bump.inputs["Strength"].default_value = s.bump_strength
        bump.inputs["Distance"].default_value = s.bump_depth
        bump.invert = s.invert_bump
    if NORMAL_MAP_NODE in nodes:
        nodes[NORMAL_MAP_NODE].inputs["Strength"].default_value = s.bump_strength * 2.0
    bsdf = _bsdf(mat)
    if bsdf is not None and not bsdf.inputs["Metallic"].links:
        bsdf.inputs["Metallic"].default_value = s.metallic
