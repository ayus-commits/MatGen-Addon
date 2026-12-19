"""Package the add-on as an installable zip: dist/matgen-<version>.zip

Install in Blender 4.2+: Edit > Preferences > Get Extensions > (v) > Install from Disk.
The manifest sits at the root of the zip, as Blender's extension format requires.
"""

import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = ROOT / "matgen_addon"
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def main() -> Path:
    manifest = tomllib.loads((ADDON_DIR / "blender_manifest.toml").read_text(encoding="utf-8"))
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / f"{manifest['id']}-{manifest['version']}.zip"

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ADDON_DIR.rglob("*")):
            if path.is_dir() or SKIP_DIRS & set(path.relative_to(ADDON_DIR).parts):
                continue
            if path.suffix in SKIP_SUFFIXES:
                continue
            zf.write(path, path.relative_to(ADDON_DIR).as_posix())
    print(f"Wrote {target}")
    return target


if __name__ == "__main__":
    main()
