import sys
from pathlib import Path

# Make `matgen_addon` importable. Its __init__ is bpy-free, so no Blender is needed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
