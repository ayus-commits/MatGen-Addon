"""Link the add-on folder into Blender so edits show up without re-zipping.

    python scripts/dev_install.py 4.2           # link for Blender 4.2
    python scripts/dev_install.py 4.5 --remove  # remove the link again

It creates a symlink  <Blender config>/<version>/extensions/user_default/matgen
pointing at ./matgen_addon. Then, in Blender, enable "MatGen" under
Edit > Preferences > Add-ons. After changing code, restart Blender or use
F3 > "Reload Scripts".

On Windows, creating symlinks needs Developer Mode or an admin shell.
Use --config-dir if your Blender config lives somewhere unusual.
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON_DIR = ROOT / "matgen_addon"
LINK_NAME = "matgen"  # must match the id in blender_manifest.toml


def default_config_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ["APPDATA"]) / "Blender Foundation" / "Blender"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Blender"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "blender"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("version", help="Blender version, e.g. 4.2")
    parser.add_argument("--config-dir", type=Path, default=None, help="Blender config folder")
    parser.add_argument("--remove", action="store_true", help="remove the link instead of creating it")
    args = parser.parse_args()

    config = args.config_dir or default_config_dir()
    repo = config / args.version / "extensions" / "user_default"
    link = repo / LINK_NAME

    if args.remove:
        if link.is_symlink():
            link.unlink()
            print(f"Removed {link}")
        else:
            print(f"Nothing to remove at {link}")
        return 0

    if link.exists() or link.is_symlink():
        print(f"{link} already exists. Use --remove first if you want to recreate it.")
        return 1
    repo.mkdir(parents=True, exist_ok=True)
    link.symlink_to(ADDON_DIR, target_is_directory=True)
    print(f"Linked {link} -> {ADDON_DIR}")
    print('Now enable "MatGen" in Blender: Edit > Preferences > Add-ons.')
    return 0


if __name__ == "__main__":
    sys.exit(main())
