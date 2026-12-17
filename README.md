# MatGen Addon

Blender 4.0+ add-on that turns a text prompt into a Principled BSDF material on the selected mesh.

## Install

1. Zip the `addons/matgen` folder (or use `dist/matgen_v1.zip`).
2. In Blender: **Edit > Preferences > Add-ons > Install**.
3. Enable **MatGen**.
4. Open the 3D Viewport sidebar tab **MatGen**.

## Usage

1. Select a mesh.
2. Enter a material prompt and provider.
3. Click **Generate Material**.

**Mock** writes placeholder textures (no API, no GPU). **Online** and **Local** generate a real albedo, then derive aligned normal, roughness, and metallic maps.