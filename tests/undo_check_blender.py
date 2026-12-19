"""Ctrl+Z and progress check in a real Blender window (undo is not available headless).

    /Applications/Blender.app/Contents/MacOS/Blender --factory-startup --python tests/undo_check_blender.py

A Blender window opens, runs the checks on the default cube using the offline
provider, prints PASS/FAIL lines, writes them to $MATGEN_UNDO_RESULTS (if set)
and closes itself. Undo steps are pushed the way the UI pushes them: once per
operator with the UNDO flag, and once after each property edit.
"""

import json
import os
import sys
import time
import traceback
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import matgen_addon  # noqa: E402
from matgen_addon import runtime  # noqa: E402
from matgen_addon.generation.progress import report  # noqa: E402
from matgen_addon.generation.providers import offline  # noqa: E402
from matgen_addon.materials import node_builder  # noqa: E402

results = []


def check(condition, message):
    results.append(("PASS" if condition else "FAIL", message))
    print(("PASS  " if condition else "FAIL  ") + message, flush=True)


def override():
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    return {"window": win, "screen": win.screen, "area": area, "region": region}


def run(op, *args, **kwargs):
    with bpy.context.temp_override(**override()):
        return op(*args, **kwargs)


def push(message):
    run(bpy.ops.ed.undo_push, message=message)


def undo():
    run(bpy.ops.ed.undo)


def redo():
    run(bpy.ops.ed.redo)


def cube():
    return bpy.data.objects["Cube"]


def props():
    """Look the settings up every time: Ctrl+Z reloads the data, so old Python references go stale."""
    return bpy.context.scene.matgen


def matgen_materials():
    return sorted(m.name for m in bpy.data.materials if node_builder.is_matgen(m))


def wait_until_done(timeout=20.0):
    """Generator helper: yield until the modal generation has finished."""
    deadline = time.monotonic() + timeout
    while runtime.state.running and time.monotonic() < deadline:
        yield 0.1


_real_generate = offline.OfflineTestProvider.generate


def slow_generate(self, prompt, size, config, progress=None):
    """The offline provider, but taking ~2 s and reporting a percentage, like a real job."""
    for i in range(1, 9):
        report(progress, "Generating", i / 8)
        time.sleep(0.25)
        if progress is not None and progress.cancelled:
            break
    return _real_generate(self, prompt, size, config, progress)


def steps():
    matgen_addon.register()
    bpy.context.view_layer.objects.active = cube()
    cube().select_set(True)
    original = cube().active_material.name  # the default cube's "Material"
    props().provider = "offline"
    props().prompt = "oak planks"
    props().resolution = "512"
    push("set up")
    yield 0.2

    # 1. Generate, then Ctrl+Z / Ctrl+Shift+Z.
    check(run(bpy.ops.matgen.generate, "EXEC_DEFAULT", True) == {"FINISHED"}, "generate (one undo step)")
    generated = cube().active_material.name
    check(node_builder.is_matgen(cube().active_material), f"MatGen material applied ({generated})")
    yield 0.2
    undo()
    yield 0.2
    check(cube().active_material.name == original, "Ctrl+Z puts the previous material back on the cube")
    check(matgen_materials() == [], f"Ctrl+Z removes the generated material ({matgen_materials()})")
    check(not any(i.name.startswith("oak_planks") for i in bpy.data.images), "Ctrl+Z removes its images")
    redo()
    yield 0.2
    check(cube().active_material.name == generated, "Ctrl+Shift+Z brings the generated material back")

    # 2. Panel tweaks are undoable.
    mat = cube().active_material
    mat.matgen.scale = 3.0
    push("scale")
    mat.matgen.rotation = (0.0, 0.0, 1.0)
    push("rotation")
    undo()
    yield 0.2
    mat = cube().active_material
    mapping = node_builder.find_mapping(mat)
    check(mat.matgen.rotation[2] == 0.0 and mapping.inputs["Rotation"].default_value[2] == 0.0,
          "Ctrl+Z undoes a rotation tweak (setting and node together)")
    check(mat.matgen.scale == 3.0 and abs(mapping.inputs["Scale"].default_value[0] - 1 / 3) < 1e-6,
          "...and only that one step (scale tweak kept)")
    undo()
    yield 0.2
    mat = cube().active_material
    check(mat.matgen.scale == 1.0 and node_builder.find_mapping(mat).inputs["Scale"].default_value[0] == 1.0,
          "a second Ctrl+Z undoes the scale tweak")

    # 3. The Reset button is undoable.
    mat.matgen.saturation = 0.2
    push("saturation")
    check(run(bpy.ops.matgen.reset_tweaks, "EXEC_DEFAULT", True, section="COLOR") == {"FINISHED"}, "reset colour")
    check(cube().active_material.matgen.saturation == 1.0, "reset sets saturation back to 1")
    undo()
    yield 0.2
    mat = cube().active_material
    hsv = mat.node_tree.nodes[node_builder.HSV_NODE]
    check(abs(mat.matgen.saturation - 0.2) < 1e-6 and abs(hsv.inputs["Saturation"].default_value - 0.2) < 1e-6,
          "Ctrl+Z undoes Reset")

    # 4. The real button path (modal, background thread) with progress, then Ctrl+Z.
    offline.OfflineTestProvider.generate = slow_generate
    before = cube().active_material.name
    props().prompt = "granite tiles"
    push("prompt")
    check(run(bpy.ops.matgen.generate, "INVOKE_DEFAULT", True) == {"RUNNING_MODAL"}, "button starts a background job")
    seen_fractions, seen_status = set(), set()
    deadline = time.monotonic() + 20
    while runtime.state.running and time.monotonic() < deadline:
        if runtime.state.progress >= 0:
            seen_fractions.add(round(runtime.state.progress, 3))
        seen_status.add(runtime.state.status.split(" ·")[0])
        yield 0.05
    check(len([f for f in seen_fractions if 0 < f < 1]) >= 3, f"progress bar moved: {sorted(seen_fractions)}")
    check("Building material" in seen_status, f"stages shown: {sorted(seen_status)}")
    check(not runtime.state.running and "Applied" in runtime.state.status, f"finished: {runtime.state.status!r}")
    after = cube().active_material.name
    check(after != before and node_builder.is_matgen(cube().active_material), "button run applied a new material")
    yield 0.2
    undo()
    yield 0.2
    check(cube().active_material.name == before, "Ctrl+Z after the button run restores the previous material")
    check(after not in bpy.data.materials, "...and removes the new one")

    # 5. Cancel button.
    before = cube().active_material.name
    run(bpy.ops.matgen.generate, "INVOKE_DEFAULT", True)
    yield 0.6
    check(runtime.state.running, "second run is going")
    run(bpy.ops.matgen.cancel)
    yield 0.5
    check(not runtime.state.running and runtime.state.status == "Cancelled.", f"Cancel stops it ({runtime.state.status!r})")
    yield 2.5  # let the worker thread finish; its result must be dropped
    check(cube().active_material.name == before, "a cancelled run changes nothing")
    check(run(bpy.ops.matgen.generate.poll), "Generate is available again after cancelling")

    # 6. Ctrl+Z pressed while a generation is running.
    run(bpy.ops.matgen.generate, "INVOKE_DEFAULT", True)
    yield 0.6
    undo()
    yield 0.1
    check(runtime.state.running, "Ctrl+Z during a run keeps it marked as running (progress bar stays)")
    check(not run(bpy.ops.matgen.generate.poll), "...so a second run can't start meanwhile")
    yield from wait_until_done()
    yield 0.3
    check(not runtime.state.running and "Applied" in runtime.state.status,
          f"...and it still finishes and applies its material ({runtime.state.status!r})")
    check(cube().active_material.name.startswith("MatGen_granite_tiles"), "the finished material is on the cube")
    check(run(bpy.ops.matgen.generate.poll), "Generate is still usable afterwards")
    offline.OfflineTestProvider.generate = _real_generate


def driver(gen):
    def tick():
        try:
            return next(gen)
        except StopIteration:
            finish()
        except Exception:
            traceback.print_exc()
            check(False, "script crashed: " + traceback.format_exc().splitlines()[-1])
            finish()
        return None

    return tick


def finish():
    failures = sum(1 for status, _ in results if status == "FAIL")
    print(f"\n{failures} failure(s)", flush=True)
    out = os.environ.get("MATGEN_UNDO_RESULTS")
    if out:
        Path(out).write_text(json.dumps(results, indent=1))
    os._exit(1 if failures else 0)  # quit without the "save changes?" dialog


bpy.app.timers.register(driver(steps()), first_interval=1.0)
