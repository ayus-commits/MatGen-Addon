"""Headless Blender smoke test. Not collected by pytest (no test_ prefix).

Run with a Python that has the `bpy` module installed:

    python tests/smoke_blender.py

It registers the add-on, runs the synchronous operator path with the offline
provider, and checks the resulting node tree. It also does a tiny render to
confirm the material actually shows up on screen.
"""

import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import matgen_addon  # noqa: E402

failures = []


def check(condition, message):
    print(("PASS  " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


def run_generate():
    """Call the operator. Blender raises RuntimeError to Python callers when an operator reports an ERROR."""
    try:
        return bpy.ops.matgen.generate(), ""
    except RuntimeError as exc:
        return {"CANCELLED"}, str(exc)


def link_from(node, input_name):
    sock = node.inputs[input_name]
    return sock.links[0].from_node if sock.links else None


def fresh_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    matgen_addon.register()
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0)
    return bpy.context.active_object


# ---------------------------------------------------------------------------
obj = fresh_scene()
props = bpy.context.scene.matgen
check(hasattr(bpy.context.scene, "matgen"), "scene.matgen property group registered")
check(bpy.ops.matgen.generate.poll(), "operator poll passes with a mesh active")

# Empty prompt must fail cleanly.
props.provider = "offline"
result, error = run_generate()
check(result == {"CANCELLED"} and "prompt" in error.lower(), f"empty prompt is rejected ({error!r})")

# Provider that needs a key, with none set.
props.prompt = "oak planks"
props.provider = "huggingface"
result, error = run_generate()
check(result == {"CANCELLED"} and props.status.startswith("Error"), "missing key gives an error status")
check("token" in props.status.lower(), f"error mentions the token ({props.status!r})")

# Happy path with the offline provider.
props.provider = "offline"
props.resolution = "512"
props.prompt = "weathered oak planks"
result, error = run_generate()
check(result == {"FINISHED"}, f"offline generation finished ({props.status or error})")

mat = obj.active_material
check(mat is not None and mat.get("matgen"), "material created, tagged and assigned")
check(len(obj.material_slots) == 1, "exactly one material slot")

tree = mat.node_tree
bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
tex_nodes = [n for n in tree.nodes if n.type == "TEX_IMAGE"]
names = {n.label for n in tex_nodes}
check(names == {"MatGen basecolor", "MatGen roughness", "MatGen height"}, f"texture nodes: {sorted(names)}")
check(all(n.projection == "BOX" for n in tex_nodes), "all textures use box projection")

base_node = link_from(bsdf, "Base Color")
check(base_node is not None and base_node.type == "TEX_IMAGE", "base color is wired to an image texture")
check(base_node.image.colorspace_settings.name == "sRGB", "base color image is sRGB")

rough_math = link_from(bsdf, "Roughness")
check(rough_math is not None and rough_math.type == "MATH", "roughness goes through the multiplier node")
rough_tex = rough_math.inputs[0].links[0].from_node
check(rough_tex.image.colorspace_settings.name == "Non-Color", "roughness image is Non-Color")

bump = link_from(bsdf, "Normal")
check(bump is not None and bump.type == "BUMP", "normal input is driven by a Bump node")
height_tex = bump.inputs["Height"].links[0].from_node
check(height_tex.image.colorspace_settings.name == "Non-Color", "height image is Non-Color")
check(bsdf.inputs["Metallic"].default_value == 0.0, "wood prompt -> metallic 0")

coords_ok = all(
    n.inputs["Vector"].links and n.inputs["Vector"].links[0].from_node.type == "MAPPING" for n in tex_nodes
)
check(coords_ok, "every texture is fed by the shared Mapping node")

from matgen_addon.materials import node_builder  # noqa: E402

controls = [label for label, _ in node_builder.find_controls(mat)]
check(controls == ["Roughness", "Bump Strength"], f"panel controls found: {controls}")

# Files on disk (unsaved .blend -> temp folder, images packed).
img_paths = sorted(Path(bpy.path.abspath(n.image.filepath)).name for n in tex_nodes)
check(all(n.image.packed_file is not None for n in tex_nodes), "images are packed in the unsaved .blend")
check(any("basecolor" in p for p in img_paths), f"files written: {img_paths}")

# Image sanity: the derived normal map should be ~unit length.
normal_files = list((Path(tempfile.gettempdir()) / "matgen_textures").glob("weathered_oak_planks_*_normal.png"))
check(len(normal_files) >= 1, "derived normal map was saved too")

# Metal prompt -> metallic 1.
props.prompt = "brushed steel plate"
check(bpy.ops.matgen.generate() == {"FINISHED"}, "second generation works")
mat2 = obj.active_material
check(mat2 is not mat and len(obj.material_slots) == 1, "second run replaces the material in the same slot")
bsdf2 = next(n for n in mat2.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
check(bsdf2.inputs["Metallic"].default_value == 1.0, "steel prompt -> metallic 1")

# Object without slots (new empty mesh) gets a slot appended.
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.active_object
check(len(cube.material_slots) == 0, "fresh cube has no slots")
props.prompt = "mossy stone"
bpy.ops.matgen.generate()
check(len(cube.material_slots) == 1 and cube.active_material is not None, "slot appended for slotless object")

# Text objects (letters) work too.
bpy.ops.object.text_add()
text_obj = bpy.context.active_object
check(bpy.ops.matgen.generate.poll(), "operator is available on a text object")
check(bpy.ops.matgen.generate() == {"FINISHED"} and text_obj.active_material is not None, "material applied to text object")

# Normal-map wiring (used once UV modes exist).
bpy.context.view_layer.objects.active = obj
from matgen_addon.materials import images as mat_images  # noqa: E402
from matgen_addon.generation import derive  # noqa: E402

loaded = {k: n.image for k, n in zip(("basecolor", "roughness", "height"), tex_nodes)}
arr = mat_images.image_to_array(loaded["basecolor"])
check(arr.shape == (512, 512, 3) and 0.0 <= arr.min() and arr.max() <= 1.0, f"image_to_array shape/range {arr.shape}")
normal_path = mat_images.save_array(derive.derive_normal(derive.derive_height(arr)), Path(tempfile.mkdtemp()), "n")
loaded["normal"] = mat_images.load_image(normal_path)
nm_mat = node_builder.build_material("NM", loaded, normal_mode="NORMAL_MAP")
nm_bsdf = next(n for n in nm_mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
check(link_from(nm_bsdf, "Normal").type == "NORMAL_MAP", "normal_mode=NORMAL_MAP wires a Normal Map node")
check(loaded["normal"].colorspace_settings.name == "Non-Color", "normal image is Non-Color")

# Render check: sphere should show the generated colour, not default grey or pink.
props.prompt = "weathered oak planks"
bpy.context.view_layer.objects.active = obj
bpy.ops.matgen.generate()
scene = bpy.context.scene
cube.hide_render = text_obj.hide_render = True  # they sit at the origin and would hide the sphere
world = bpy.data.worlds.new("TestWorld")  # factory-empty scenes have no world light
world.use_nodes = True
background = world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
background.inputs["Strength"].default_value = 1.0
scene.world = world
bpy.ops.object.camera_add(location=(0, -4, 0), rotation=(1.5708, 0, 0))
scene.camera = bpy.context.active_object
for n in obj.active_material.node_tree.nodes:
    if n.type == "MAPPING":
        n.inputs["Scale"].default_value = (4.0, 4.0, 4.0)  # repeat the tile so the sphere shows detail
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 8
scene.render.resolution_x = scene.render.resolution_y = 128
scene.render.resolution_percentage = 100
out = Path(tempfile.mkdtemp()) / "render.png"
scene.render.filepath = str(out)
bpy.ops.render.render(write_still=True)
rendered = bpy.data.images.load(str(out))
px = np.empty(128 * 128 * 4, dtype=np.float32)
rendered.pixels.foreach_get(px)
px = px.reshape(128, 128, 4)[:, :, :3]
centre = px[48:80, 48:80]
check(centre.std() > 0.01, f"render shows texture variation (std={centre.std():.3f})")
check(not (centre[..., 0].mean() > 0.9 and centre[..., 1].mean() < 0.1 and centre[..., 2].mean() > 0.9), "render is not the magenta missing-texture colour")
print("render saved to", out)

matgen_addon.unregister()
check(not hasattr(bpy.types.Scene, "matgen"), "unregister removes scene.matgen")

print()
print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
