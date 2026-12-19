# MatGen

A Blender add-on that generates a PBR material from a text prompt and applies it to the active object.

Status: phases 1 to 4 of [docs/roadmap.md](docs/roadmap.md) are done. Prompt in, base color image from a provider, roughness / height / normal derived from it, all wired into a Principled BSDF with box (triplanar) projection, so no UVs are needed.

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
3. Type a prompt, choose a provider and press **Generate Material**.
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
| OpenAI | API key | Paid per image. Always returns 1024 px for the newer image models. |

For Hugging Face, **Inference Provider** picks which service runs the model, through Hugging Face's router: `auto` (default), `hf-inference`, `fal-ai`, `replicate` or `wavespeed`. `auto` uses the first of these that serves the model, in the order set at huggingface.co/settings/inference-providers. MatGen asks the Hub which providers serve the model, so you get a clear error if the one you typed doesn't.

For Cloudflare: sign up free at dash.cloudflare.com, copy your **Account ID** (Workers AI page, or the id in the dashboard URL), then create an **API token** under My Profile > API Tokens using the "Workers AI" template (Read and Edit). **Steps** (1 to 8, default 4) trades quality for allowance.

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
```

## Adding a provider

Write a class in `matgen_addon/generation/providers/` that implements `generate(prompt, size, config) -> {"basecolor": png_bytes, ...}`, then add it to `_PROVIDERS` in `providers/__init__.py`. If it needs settings, add fields in `preferences.py`.
