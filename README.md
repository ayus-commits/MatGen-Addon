# MatGen

A Blender add-on that generates a PBR material from a text prompt and applies it to the active object.

Status: phases 1 to 6 of [docs/roadmap.md](docs/roadmap.md) are done, plus the progress indicator and undo checks from phase 7. Prompt in, base color image from a provider, roughness / height / normal derived from it, all wired into a Principled BSDF with box (triplanar) projection, so no UVs are needed.

Needs Blender 4.2 or newer. Tested headless with Blender 5.0.

## Install

```
python scripts/build_zip.py
```

Then in Blender: **Edit > Preferences > Get Extensions > (v menu) > Install from Disk**, and pick `dist/matgen-0.1.0.zip`.

For development, link the folder instead of zipping:

```
python scripts/dev_install.py 4.2      # your Blender version
```

Enable **MatGen** in Edit > Preferences > Add-ons. After code changes, restart Blender or run F3 > Reload Scripts.

## Use

1. Open the 3D Viewport sidebar (N) and pick the **MatGen** tab.
2. Select a mesh, curve or text object.
3. Type a prompt, choose a provider and press **Generate Material**. **Make Seamless** (on by default) blends the image's edges so it repeats without visible seams. The image as generated is kept next to it as `..._original`. Turn it off for images with one big feature, or when the texture isn't repeated. It is greyed out for the offline pattern, which already tiles.

   While it runs, the button turns into **Cancel** (Esc works too), with a progress bar showing the stage and time. ComfyUI also shows its real step percentage. Ctrl+Z undoes a generation in one step, and every tweak below can be undone too.
4. Adjust the result in the three sections under the main panel. Every change shows up live, is saved with that material, and each section has a reset arrow in its header.
   - **Placement**
     - **Real Size / Fit to Object**: keep the same real-world pattern size on every object, or stretch one tile over this object's bounds.
     - **Scale**: bigger or smaller pattern.
     - **Stretch X/Y/Z**: lengthen it along one axis, e.g. long planks.
     - **Shift**: slide it, in tiles, to move a seam or knot out of view.
     - **Rotation**: e.g. Z 90° to turn wood grain.
     - **Edge Blend**: soften or sharpen where the texture meets at corners.
   - **Color**: Hue, Saturation, Brightness, Contrast.
   - **Surface**: Roughness, Metallic (starts at the prompt's guess), Bump Strength, Bump Depth, Invert Bump.

   Regenerating on the same object keeps your Placement settings. Color and Surface start fresh for the new texture.

Providers:

| Provider | Needs | Notes |
|---|---|---|
| Offline test pattern | nothing | Procedural pattern. Use it to check that everything works. |
| Hugging Face | access token | Free accounts get very small monthly credits. Model and inference provider are configurable in preferences. |
| Cloudflare Workers AI | account ID + API token | **Free daily allowance** (10,000 Neurons, resets 00:00 UTC; roughly a couple of hundred FLUX.1 schnell images). On the free plan it just stops when used up, nothing is billed. Image size is fixed by the model. |
| ComfyUI (local) | ComfyUI running on your computer | **Free and unlimited**, uses your GPU. Built-in text-to-image workflow, or your own. |
| OpenAI | API key | Paid per image. Always returns 1024 px for the newer image models. |

For Hugging Face, **Inference Provider** picks which service runs the model, through Hugging Face's router: `auto` (default), `hf-inference`, `fal-ai`, `replicate` or `wavespeed`. `auto` uses the first of these that serves the model, in the order set at huggingface.co/settings/inference-providers. MatGen asks the Hub which providers serve the model, so you get a clear error if the one you typed doesn't.

For Cloudflare: sign up free at dash.cloudflare.com, copy your **Account ID** (Workers AI page, or the id in the dashboard URL), then create an **API token** under My Profile > API Tokens using the "Workers AI" template (Read and Edit). **Steps** (1 to 8, default 4) trades quality for allowance.

For ComfyUI:
1. Install ComfyUI (the desktop app or from GitHub) and put at least one checkpoint, e.g. an SDXL `.safetensors`, in `ComfyUI/models/checkpoints`.
2. Start it. MatGen talks to `http://127.0.0.1:8188` by default (change **Server URL** if yours differs, e.g. the desktop app often uses port 8000).
3. In the preferences, **Checkpoint** empty means the first one installed; **Steps** and **CFG** tune the built-in workflow.

To use your own workflow, for example one that outputs a full PBR set:
- In ComfyUI choose **Workflow > Export (API)** and set that file as **Custom Workflow**.
- Use `%prompt%`, `%negative%`, `%size%` (or `%width%` / `%height%`), `%seed%`, `%steps%` and `%cfg%` as input values; MatGen fills them in.
- Name each Save Image node's file prefix after its map (`basecolor`, `roughness`, `metallic`, `height`, `normal`). An unnamed image becomes the base color.
- If your workflow already tiles, untick **Make Seamless**.

Put keys in **Preferences > Add-ons > MatGen**. They are stored in plain text in Blender's user preferences.

Textures are saved in a `matgen_textures` folder next to your .blend file (or the folder set in preferences). In an unsaved file they go to a temp folder and are packed into the file.

## How it works

```
prompt -> provider (worker thread) -> basecolor image
       -> main thread: decode, derive height / roughness / normal (numpy)
       -> Principled BSDF node tree -> applied to the object
```

- `matgen_addon/generation/` never imports `bpy`: providers, prompt building, map derivation, background jobs.
- `matgen_addon/materials/` is the Blender side: images and the node tree.
- Normal detail uses a **Bump node driven by the height map**, because a tangent-space normal map needs UVs and box projection has none. The derived normal map is still generated and saved for later UV modes.

## Tests

```
python -m pytest                      # pure-Python tests, no Blender needed
python tests/smoke_blender.py         # headless Blender test, needs `pip install bpy` (Python 3.11 for bpy 5.0)
                                      #   or: Blender --background --factory-startup --python tests/smoke_blender.py
Blender --factory-startup --python tests/undo_check_blender.py   # opens a window: Ctrl+Z, progress, Cancel
```

## Adding a provider

Write a class in `matgen_addon/generation/providers/` that implements `generate(prompt, size, config) -> {"basecolor": png_bytes, ...}`, then add it to `_PROVIDERS` in `providers/__init__.py`. If it needs settings, add fields in `preferences.py`.
