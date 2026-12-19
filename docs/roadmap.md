# MatGen Roadmap

**Status:** Phases 1 to 6 are implemented, plus the progress indicator and undo checks from Phase 7.

MatGen is a Blender addon. The user selects an object, types a prompt (for example "weathered oak wood"), and MatGen generates a PBR material and applies it to the object automatically.

This roadmap lists the steps in the order we build them. Each step says what we build, what it produces, and how it works.

---

## Core idea

```
Prompt + selected object
        |
        v
  Provider (generates images)
        |
        v
  Map set: basecolor, roughness, metallic, normal, (height)
        |
        v
  Node builder (bpy) -> Principled BSDF material
        |
        v
  Applied to the object
```

Three design rules hold for the whole project:

1. **The addon never runs AI models itself.** It calls a provider (hosted API or local server). This keeps the addon light and avoids installing torch inside Blender's Python.
2. **Every provider returns the same thing:** a dictionary of maps, for example `{"basecolor": img, "roughness": img}`. Missing maps are filled in by a fallback step. The rest of the addon never needs to know which provider ran.
3. **Blender code and generation code stay separate.** Anything that needs `bpy` lives in `materials/` or the addon's top level. Everything in `generation/` (prompts, providers, map derivation, jobs) never imports `bpy`, so it can be tested with plain pytest without opening Blender.

---

## Phase 1: Skeleton addon

**Goal:** an addon that installs, appears in Blender, and does nothing harmful.

**Build**
- `__init__.py` with `bl_info` (or `blender_manifest.toml`) and `register()` / `unregister()`. It only registers classes, with no logic.
- `panel.py`: a side panel (N-panel) with a prompt box and a "Generate Material" button
- `properties.py`: scene properties for the prompt, resolution and chosen provider
- `operators.py`: the "Generate Material" operator
- `scripts/dev_install.py` to link the addon folder into Blender for fast reloads

**Result:** the panel shows up, the button runs an operator, and the operator prints the prompt and selected object name to the console.

**How it works:** Blender loads the addon's classes (panel, operator, property group) at `register()`. The operator reads the active object and the prompt from scene properties.

---

## Phase 2: Node builder with a fixed test image

**Goal:** prove the Blender side works before touching any AI.

**Build**
- `materials/node_builder.py` creates a new material and builds this node tree through `bpy`:
  `Texture Coordinate -> Mapping -> Image Texture -> Principled BSDF -> Material Output`
- Roughness, metallic and normal images use the **Non-Color** colorspace. Normal images go through a **Normal Map** node first.
- The Image Texture nodes use **Box projection** (triplanar), so no UV map is needed. Projection logic stays inside `node_builder.py` for now and is split into its own file only when UV modes arrive.
- Material is assigned to the selected object, replacing or adding to its material slot.
- `materials/images.py` loads images into Blender, sets colorspaces, converts between Blender pixels and numpy arrays, and packs images into the .blend file so they survive a reload.

**Result:** pressing the button applies a material using a local test image (and test maps) to any object. The offline test provider (`generation/providers/offline.py`) supplies that image, so the whole pipeline can be tried without a network or a key.

**Implementation note:** surface detail uses a **Bump node driven by the height map**, not a Normal Map node. A tangent-space normal map needs UVs, and box projection has none. The normal map is still derived and saved, and `node_builder.build_material(..., normal_mode='NORMAL_MAP')` wires it for the UV modes in Phase 9.

**How it works:** Box projection projects the texture along the X, Y and Z axes and blends the seams, so the object looks textured even without UVs.

---

## Phase 3: Provider interface and the first provider (albedo only)

**Goal:** go from prompt to image to material, end to end.

**Build**
- `generation/providers/base.py`: the provider interface, `generate(prompt, size) -> dict of images`
- `generation/providers/huggingface.py` (or `openai.py`): the first provider, a hosted text-to-image API using a token the user stores in addon preferences. Use the standard library (`urllib`) for HTTP so no extra packages are needed.
- `generation/providers/__init__.py`: a small registry that maps provider names to classes, used by the dropdown.
- `generation/generator.py`: picks the chosen provider, calls it, and returns the map dictionary.
- `generation/jobs.py`: runs the request in a background thread and hands the result back, so Blender's UI doesn't freeze. The operator polls with a modal operator or timer.
- `generation/prompt.py`: wraps the user's text with texture-friendly wording ("seamless, flat lighting, top-down, no shadows, texture").
- `preferences.py`: API key, server URL and output folder fields.

**Result:** typing a prompt generates a basecolor image and applies it to the object.

**How it works:** the operator starts a worker thread that calls the provider. When the image comes back, the main thread loads it into Blender and rebuilds the material.

**Limit at this stage:** the result is albedo only, and the image may not tile perfectly.

---

## Phase 4: Derived PBR maps (fallback step)

**Goal:** get a full PBR material from a single albedo image, for free.

**Build**
- `generation/derive.py` with numpy functions that work on arrays only (no `bpy`). `materials/images.py` converts Blender pixels to arrays and back. The functions derive maps from the basecolor image:
  - **Roughness:** from grayscale, adjusted with contrast and inversion
  - **Height:** from grayscale with blur to remove noise
  - **Normal:** computed from the height map using gradients (Sobel-style)
  - **Metallic:** a constant value, or a mask chosen from the prompt (for example metals vs. non-metals)
- `generator.py` runs this fallback whenever a provider returns fewer maps than needed.
- The node builder now wires all maps, with sliders for strength (roughness multiplier, normal strength).

**Result:** one prompt produces a full material with basecolor, roughness, metallic and normal. Metallic is a plain number (1 if the prompt names a metal, else 0) unless the provider returns a metallic image.

**How it works:** these maps are estimates based on image brightness, so they are not physically accurate. They look decent for many surfaces, and later phases replace them with better maps.

---

## Phase 5: Tileability and quality

**Goal:** make textures look good when repeated over large surfaces.

**Build**
- Prompt tuning for flat, evenly lit results
- A seamless pass for image-only providers: offset the image by half its size, blend the seam, or inpaint it
- Resolution options (for example 512, 1024, 2048)
- Texture scale control on the Mapping node, exposed in the panel
- Rotation control on the Mapping node, so users can turn wood grain by 90 degrees

**Result:** textures repeat without visible seams, and users can adjust scale and direction without opening any other Blender editor.

**Implemented as:**
- `generation/seamless.py`: half-offset and blend, one axis at a time. It touches only a band along the edges and leaves the middle as generated. It is a **Make Seamless** checkbox, on by default and skipped for providers marked `tileable` (the offline pattern, and later PBR-native providers). The image as generated is kept as `..._original`.
- Per-material tweaks in `material.matgen`, shown as three panel sections, each with a reset:
  - **Placement**: Real Size / Fit to Object, Scale, Stretch XYZ, Shift, Rotation, Edge Blend. Carried over when you regenerate.
  - **Color**: Hue, Saturation, Brightness, Contrast.
  - **Surface**: Roughness, Metallic, Bump Strength / Depth / Invert.
- Extra providers added along the way:
  - **Cloudflare Workers AI**, with a free daily allowance.
  - A Hugging Face **Inference Provider** setting: auto, hf-inference, fal-ai, replicate, wavespeed.

---

## Phase 6: PBR-native providers (ComfyUI first)

**Goal:** better quality and consistent maps by using models trained for materials.

**Build**
- `generation/providers/comfyui.py`: the addon sends a workflow to ComfyUI's HTTP API on `localhost`, waits for the job, and downloads the output maps. Adding it is one new file plus one line in the provider registry.
- Use ComfyUI's material workflows (text-to-material, or image-to-material with a tiling-aware model). Check which nodes and models are available and whether any need paid credits.
- Other candidates to test: StableMaterials and MatForger (Hugging Face), run through a local diffusers setup. Check licenses first.
- Provider dropdown in the panel: Hugging Face, OpenAI, ComfyUI (local).
- Status messages and error handling (server not running, bad token, timeout).

**Result:** users with a GPU get a matched set of seamless maps, free to run.

**How it works:** the provider returns the same map dictionary as before, so the node builder and projection code don't change at all. Only the provider list grows.

**Implemented as:** `generation/providers/comfyui.py`.
- **Built-in workflow:** plain text-to-image for any SD-style checkpoint. The checkpoint is picked in preferences, or the first installed one is used.
- **Custom workflow:** API-format JSON with `%prompt%` / `%size%` / `%seed%` / `%steps%` / `%cfg%` / `%negative%` placeholders. Maps are recognised from Save Image file prefixes, so a PBR workflow can return a full set.
- **Progress:** live step progress over ComfyUI's WebSocket, using a minimal stdlib client. It falls back to polling `/history` and `/queue` if the socket fails.
- **Cancel:** removes the job from the queue and interrupts it.
- **Errors:** clear messages for "not running", a missing checkpoint, a workflow saved in editor format, node validation errors, and execution errors.
- **Testing so far:** against a fake ComfyUI server only. Neither local install had a checkpoint yet.

---

## Phase 7: Polish and release

**Goal:** something other people can install and use.

**Build**
- `build_zip.py` to package the addon
- README with install steps, how to get a token, and how to set up ComfyUI
- Clear error messages and a progress indicator
- Undo support (create the material in a way that Ctrl+Z can revert)
- Save generated images next to the user's `.blend` file in a `matgen_textures/` folder (falling back to a temp folder if the file is unsaved). The location is a setting in `preferences.py`, and packing into the file is optional. Generated files are never stored inside the addon folder, because updates would wipe them.
- Basic tests: node builder under `blender --background`, `generation/` code (derivation, prompts, providers) with plain pytest

**Result:** a zip that anyone can install from Blender's preferences.

**Done so far:**
- **Progress indicator.** The Generate button becomes Cancel. A bar shows the stage, the percentage when the provider knows it, and elapsed time. Run state lives in `runtime.py`, outside Blender's data, so Ctrl+Z during a run can't rewind it.
- **Undo checked in a real Blender window** (`tests/undo_check_blender.py`):
  - A generation is one undo step that removes the material and its images, and redo brings them back.
  - Each panel tweak and Reset undoes on its own.
  - Cancel changes nothing.
  - Ctrl+Z pressed mid-run leaves the run going and it still applies its material.

---

## Phase 8: Object awareness (later)

**Goal:** the material depends on what the object actually is.

**Ideas, in order of difficulty**
1. **Object context in the prompt:** send the object's name, dimensions and a viewport screenshot to a vision-language model, which returns a short description ("wooden chair with metal legs").
2. **Multiple materials per object:** split the mesh by material slot, vertex group or face group, and generate a separate material for each part.
3. **Procedural alternative:** have an LLM output parameters for a procedural shader (JSON), and build the node graph from them. This needs no UVs and has no resolution limit.

**Result:** objects with several parts get several fitting materials from one prompt.

---

## Phase 9: UV handling (later, deliberately postponed)

Box/triplanar projection covers the early phases, so UV work is postponed. When we return to it:

- Add a **Projection** dropdown: Box (triplanar), Front planar (for flat extruded shapes like letters), Smart UV Project
- Pack islands with `rotate=False` so texture direction stays consistent
- Detect the object's longest axis and align directional materials (wood grain, brushed metal) along it
- Manual refinement stays in Blender's UV editor: MatGen aims for a good starting point, not a perfect unwrap

---

## Possible future work

- Multi-view projection painting for non-tileable, object-specific textures
- Material library: save generated materials and reuse them
- Prompt history and variations ("more worn", "darker")
- Batch generation for multiple selected objects

---

## Suggested folder structure

```
matgen/
├── README.md
├── .gitignore               # ignores generated/
├── docs/roadmap.md
├── generated/               # dev-only test outputs, NOT committed
├── tests/
├── scripts/
│   ├── build_zip.py
│   └── dev_install.py
│
└── matgen_addon/
    ├── __init__.py          # only register()/unregister()
    ├── preferences.py       # API keys, server URL, output folder
    ├── properties.py        # prompt, resolution, provider dropdown
    ├── operators.py         # "Generate Material" operator
    ├── panel.py             # UI layout
    │
    ├── materials/           # uses bpy
    │   ├── __init__.py
    │   ├── node_builder.py  # Principled BSDF tree + box projection
    │   └── images.py        # bytes/pixels <-> Blender images, colorspaces, packing
    │
    └── generation/          # no bpy
        ├── __init__.py
        ├── prompt.py        # wraps the user's text for texture generation
        ├── generator.py     # picks provider, calls it, fills in missing maps
        ├── derive.py        # numpy: roughness, height, normal from basecolor
        ├── jobs.py          # background thread + result handoff
        └── providers/
            ├── __init__.py  # provider registry
            ├── base.py      # the interface: generate(prompt, size) -> maps
            ├── huggingface.py
            ├── openai.py
            └── comfyui.py
```

**Where a file goes:** if it needs `bpy`, it goes in `materials/` or the addon's top level. If it doesn't, it goes in `generation/`.

**Adding a provider** means adding one file in `providers/` and one line in the registry. Nothing else changes.

A separate `backend/` folder is only created if we later need our own server code. For now, providers are either hosted APIs or a local ComfyUI instance.
