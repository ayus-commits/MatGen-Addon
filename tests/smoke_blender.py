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
from matgen_addon import runtime  # noqa: E402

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
check(result == {"CANCELLED"} and runtime.state.status.startswith("Error"), "missing key gives an error status")
check("token" in runtime.state.status.lower(), f"error mentions the token ({runtime.state.status!r})")

# Happy path with the offline provider.
props.provider = "offline"
props.resolution = "512"
props.prompt = "weathered oak planks"
result, error = run_generate()
check(result == {"FINISHED"}, f"offline generation finished ({runtime.state.status or error})")

mat = obj.active_material
check(mat is not None and mat.get("matgen"), "material created, tagged and assigned")
check(len(obj.material_slots) == 1, "exactly one material slot")

tree = mat.node_tree
bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
tex_nodes = [n for n in tree.nodes if n.type == "TEX_IMAGE"]
names = {n.label for n in tex_nodes}
check(names == {"MatGen basecolor", "MatGen roughness", "MatGen height"}, f"texture nodes: {sorted(names)}")
check(all(n.projection == "BOX" for n in tex_nodes), "all textures use box projection")

contrast_node = link_from(bsdf, "Base Color")
check(contrast_node is not None and contrast_node.type == "BRIGHTCONTRAST", "base color goes through Brightness/Contrast")
hsv_node = link_from(contrast_node, "Color")
check(hsv_node is not None and hsv_node.type == "HUE_SAT", "...after Hue/Saturation")
base_node = link_from(hsv_node, "Color")
check(base_node is not None and base_node.type == "TEX_IMAGE", "...fed by the base color image texture")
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

s = mat.matgen
mapping = node_builder.find_mapping(mat)
check(mapping is not None and mapping.name == node_builder.MAPPING_NODE, "shared Mapping node is named")
check(tuple(mapping.inputs["Scale"].default_value) == (1.0, 1.0, 1.0), "default scale is 1")

# Placement: scale 2 with stretch X 2 -> pattern 4x bigger along X -> Mapping scale 0.25 there.
s.scale = 2.0
s.stretch = (2.0, 1.0, 1.0)
check(all(abs(a - b) < 1e-6 for a, b in zip(mapping.inputs["Scale"].default_value, (0.25, 0.5, 0.5))),
      f"scale + stretch reach the Mapping node {tuple(mapping.inputs['Scale'].default_value)}")
s.offset = (0.5, 0.25, 0.0)
check(tuple(mapping.inputs["Location"].default_value) == (0.5, 0.25, 0.0), "shift sets Mapping location")
s.rotation = (0.0, 0.0, 1.5708)
check(abs(mapping.inputs["Rotation"].default_value[2] - 1.5708) < 1e-5, "rotation sets Mapping rotation")
s.coordinates = "GENERATED"
check(mapping.inputs["Vector"].links[0].from_socket.name == "Generated", "Fit to Object uses Generated coordinates")
s.coordinates = "OBJECT"
check(mapping.inputs["Vector"].links[0].from_socket.name == "Object", "Real Size uses Object coordinates")
s.edge_blend = 0.6
check(all(abs(n.projection_blend - 0.6) < 1e-6 for n in tex_nodes), "edge blend reaches every image node")
s.scale = 0.0
check(s.scale > 0, "scale stays above zero")

# Colour and surface.
s.hue_shift, s.saturation, s.brightness, s.contrast = 0.2, 1.5, 0.8, 0.3
check(abs(hsv_node.inputs["Hue"].default_value - 0.7) < 1e-6 and abs(hsv_node.inputs["Value"].default_value - 0.8) < 1e-6
      and abs(contrast_node.inputs["Contrast"].default_value - 0.3) < 1e-6, "colour settings reach the nodes")
s.roughness, s.metallic, s.bump_strength, s.bump_depth, s.invert_bump = 0.5, 0.7, 0.4, 0.05, True
check(abs(rough_math.inputs[1].default_value - 0.5) < 1e-6, "roughness multiplier set")
check(abs(bsdf.inputs["Metallic"].default_value - 0.7) < 1e-6, "metallic set")
check(abs(bump.inputs["Strength"].default_value - 0.4) < 1e-6 and abs(bump.inputs["Distance"].default_value - 0.05) < 1e-6
      and bump.invert, "bump strength, depth and invert set")

# Reset puts each section back (metallic back to the prompt's guess, 0 for wood).
for section in ("COLOR", "SURFACE"):
    check(bpy.ops.matgen.reset_tweaks(section=section) == {"FINISHED"}, f"reset {section}")
check(s.hue_shift == 0.0 and s.saturation == 1.0 and abs(hsv_node.inputs["Hue"].default_value - 0.5) < 1e-6, "colour reset")
check(s.metallic == 0.0 and not bump.invert and s.roughness == 1.0, "surface reset")
s.scale, s.stretch, s.offset, s.rotation = 2.0, (1.0, 1.0, 1.0), (0.5, 0.0, 0.0), (0.0, 0.0, 0.0)
s.hue_shift = 0.3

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
map2 = node_builder.find_mapping(mat2)
check(mat2.matgen.scale == 2.0 and tuple(mat2.matgen.offset) == (0.5, 0.0, 0.0)
      and abs(map2.inputs["Scale"].default_value[0] - 0.5) < 1e-6, "regenerating keeps placement")
check(mat2.matgen.hue_shift == 0.0, "regenerating does not carry colour tweaks over")
check(mat2.matgen.metallic == 1.0, "metallic slider starts at the prompt's guess")
check(bpy.ops.matgen.reset_tweaks(section="PLACEMENT") == {"FINISHED"} and mat2.matgen.scale == 1.0
      and tuple(map2.inputs["Location"].default_value) == (0.0, 0.0, 0.0), "placement reset")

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
obj.active_material.matgen.scale = 0.25  # repeat the tile so the sphere shows detail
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


def render_centre(path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(str(path))
    buf = np.empty(128 * 128 * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape(128, 128, 4)[48:80, 48:80, :3]


tweaked = obj.active_material.matgen
tweaked.offset = (0.37, 0.21, 0.0)
shifted = render_centre(out.with_name("shifted.png"))
check(np.abs(shifted - centre).mean() > 0.005, "shifting the texture changes the render")
tweaked.brightness = 0.3
darker = render_centre(out.with_name("darker.png"))
check(darker.mean() < shifted.mean() * 0.8, f"brightness 0.3 darkens the render ({shifted.mean():.3f} -> {darker.mean():.3f})")

# Seamless pass. The offline pattern already tiles, so it is skipped for it;
# pretend it doesn't to exercise the pass.
check(props.seamless, "Make Seamless is on by default")
props.prompt = "seam test"
bpy.context.view_layer.objects.active = obj  # the render step left the camera active
bpy.ops.matgen.generate()
check("seamless" not in runtime.state.status, "tileable provider skips the seamless pass")
from matgen_addon.generation.providers.offline import OfflineTestProvider  # noqa: E402

OfflineTestProvider.tileable = False
try:
    textures = Path(tempfile.gettempdir()) / "matgen_textures"
    before = set(textures.glob("seam_test_*_basecolor_original.png"))
    check(bpy.ops.matgen.generate() == {"FINISHED"} and "made seamless" in runtime.state.status, f"seamless pass ran ({runtime.state.status})")
    check(len(set(textures.glob("seam_test_*_basecolor_original.png")) - before) == 1, "original image kept next to the seamless one")
    check(not any("_original" in i.name for i in bpy.data.images), "the original is not left inside the .blend")
    props.seamless = False
    before = set(textures.glob("seam_test_*_original.png"))
    bpy.ops.matgen.generate()
    check(set(textures.glob("seam_test_*_original.png")) == before and "seamless" not in runtime.state.status,
          "Make Seamless off keeps the image as generated")
finally:
    OfflineTestProvider.tileable = True

matgen_addon.unregister()
check(not hasattr(bpy.types.Scene, "matgen"), "unregister removes scene.matgen")

print()
print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
