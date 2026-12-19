"""The "Generate Material" operator.

Two entry points share the same steps:
  * ``invoke``  - used by the UI button. Starts the provider call on a worker
                  thread and polls it with a timer, so Blender stays responsive.
  * ``execute`` - used by scripts (``bpy.ops.matgen.generate()``) and tests.
                  Runs everything synchronously and blocks until done.
"""

import time
import traceback

import bpy
from bpy.types import Operator

from . import runtime
from .generation import generator
from .generation.errors import ProviderError
from .generation.jobs import Job
from .generation.progress import Cancelled, Progress
from .generation.prompt import clean_prompt, slugify
from .generation.providers import get_provider
from .generation.seamless import make_seamless
from .materials import images, node_builder
from .preferences import get_prefs, get_provider_config
from .properties import COLOR_KEYS, PLACEMENT_KEYS, SURFACE_KEYS

_POLL_SECONDS = 0.2


def _copy(value):
    """Plain copy of a property value (vectors come back as bpy arrays tied to the old material)."""
    return tuple(value) if hasattr(value, "__len__") and not isinstance(value, str) else value


def _tag_redraw(context):
    wm = context.window_manager
    for window in wm.windows:
        for area in window.screen.areas:
            area.tag_redraw()


class MATGEN_OT_generate(Operator):
    bl_idname = "matgen.generate"
    bl_label = "Generate Material"
    bl_description = "Generate a PBR material from the prompt and apply it to the active object"
    bl_options = {"REGISTER", "UNDO"}

    _timer = None
    _job = None
    _params = None
    _progress = None
    _building = False

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        props = getattr(context.scene, "matgen", None)
        return (
            obj is not None
            and hasattr(obj.data, "materials")
            and props is not None
            and not runtime.state.running
        )

    # ---- shared steps ------------------------------------------------------

    def _collect_params(self, context):
        """Read everything we need from Blender (main thread). Returns None after reporting an error."""
        props = context.scene.matgen
        prompt = clean_prompt(props.prompt)
        if not prompt:
            self.report({"ERROR"}, "Type a prompt first.")
            return None

        provider_id = props.provider
        prefs = get_prefs(context)
        return {
            "seamless": props.seamless and not get_provider(provider_id).tileable,
            "object_name": context.active_object.name,
            "prompt": prompt,
            "provider_id": provider_id,
            "size": int(props.resolution),
            "config": get_provider_config(prefs, provider_id),
            "output_dir": prefs.output_dir,
        }

    def _finish(self, context, params, raw_images):
        """Turn the provider's images into a material on the object (main thread)."""
        obj = bpy.data.objects.get(params["object_name"])
        if obj is None or not hasattr(obj.data, "materials"):
            raise ProviderError("The target object no longer exists.")

        # Regenerating keeps how the user placed the texture (not colour or surface tweaks).
        previous = obj.active_material
        placement = (
            {key: _copy(getattr(previous.matgen, key)) for key in PLACEMENT_KEYS}
            if node_builder.is_matgen(previous)
            else {}
        )

        out_dir = images.resolve_output_dir(params["output_dir"])
        stem = f"{slugify(params['prompt'])}_{time.strftime('%H%M%S')}"
        pack = not bpy.data.filepath  # unsaved file: temp textures could vanish, so embed them

        loaded = {}
        arrays = {}
        for name, data in raw_images.items():
            if params["seamless"]:
                # Keep the image as generated, and use a blended, tileable copy in the material.
                original = images.save_bytes(data, out_dir, f"{stem}_{name}_original")
                path = images.save_array(make_seamless(images.read_array(original)), out_dir, f"{stem}_{name}")
            else:
                path = images.save_bytes(data, out_dir, f"{stem}_{name}")
            loaded[name] = images.load_image(path, pack=pack)
            if name in ("basecolor", "height"):
                arrays[name] = images.image_to_array(loaded[name])

        completion = generator.complete_maps(arrays, params["prompt"])
        for name, array in completion.derived.items():
            path = images.save_array(array, out_dir, f"{stem}_{name}")
            loaded[name] = images.load_image(path, pack=pack)

        mat = node_builder.build_material(
            f"MatGen_{slugify(params['prompt'])}",
            loaded,
            metallic_value=completion.metallic_value,
            prompt=params["prompt"],
        )
        settings = mat.matgen
        settings.metallic = completion.metallic_value
        for key, value in placement.items():
            setattr(settings, key, value)
        node_builder.apply_settings(mat, settings)
        node_builder.assign_material(obj, mat)

        derived = ", ".join(sorted(completion.derived)) or "none"
        seamless = ", made seamless" if params["seamless"] else ""
        return mat, f"Applied '{mat.name}' to {obj.name} (derived maps: {derived}{seamless})"

    def _fail(self, context, exc):
        if isinstance(exc, Cancelled):
            runtime.state.status = "Cancelled."
            return
        if not isinstance(exc, (ProviderError, ValueError)):
            traceback.print_exception(type(exc), exc, exc.__traceback__)
        message = str(exc) or exc.__class__.__name__
        runtime.state.status = f"Error: {message}"
        self.report({"ERROR"}, message)

    def _cleanup(self, context):
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        self._job = None
        runtime.state.stop()
        _tag_redraw(context)

    # ---- synchronous path (scripts, tests) ---------------------------------

    def execute(self, context):
        params = self._collect_params(context)
        if params is None:
            return {"CANCELLED"}
        try:
            raw = generator.generate_raw(
                params["provider_id"], params["prompt"], params["size"], params["config"]
            )
            _, message = self._finish(context, params, raw)
        except Exception as exc:
            self._fail(context, exc)
            return {"CANCELLED"}
        runtime.state.status = message
        self.report({"INFO"}, message)
        return {"FINISHED"}

    # ---- asynchronous path (UI button) -------------------------------------

    def invoke(self, context, event):
        params = self._collect_params(context)
        if params is None:
            return {"CANCELLED"}

        self._params = params
        self._progress = Progress()
        self._building = False
        self._job = Job(
            generator.generate_raw,
            params["provider_id"],
            params["prompt"],
            params["size"],
            params["config"],
            self._progress,
        ).start()

        runtime.state.start(self._progress.describe())
        self._timer = context.window_manager.event_timer_add(_POLL_SECONDS, window=context.window)
        context.window_manager.modal_handler_add(self)
        _tag_redraw(context)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        run = runtime.state
        if (event.type == "ESC" and event.value == "PRESS") or run.cancel_requested:
            # Tell the worker; providers that can stop early (ComfyUI) do, others just
            # finish in the background and their result is dropped.
            self._progress.cancel()
            run.status = "Cancelled."
            self._cleanup(context)
            return {"CANCELLED"}

        if event.type != "TIMER" or self._job is None:
            return {"PASS_THROUGH"}

        if not self._job.done:
            self._show_progress(context)
            return {"PASS_THROUGH"}

        if not self._building:
            # Show "Building material" for one tick before the (blocking) main-thread work.
            self._building = True
            self._progress.set("Building material")
            self._show_progress(context)
            return {"PASS_THROUGH"}

        try:
            raw = self._job.result()
            _, message = self._finish(context, self._params, raw)
        except Exception as exc:
            self._fail(context, exc)
            self._cleanup(context)
            return {"CANCELLED"}

        runtime.state.status = message
        self.report({"INFO"}, message)
        self._cleanup(context)
        return {"FINISHED"}

    def _show_progress(self, context):
        run = runtime.state
        text = self._progress.describe()
        fraction = -1.0 if self._progress.fraction is None else self._progress.fraction
        if text != run.status or abs(fraction - run.progress) > 1e-4:
            run.status = text
            run.progress = fraction
            _tag_redraw(context)

    def cancel(self, context):
        # Blender calls this if it shuts the modal operator down (e.g. closing the file).
        if self._timer is not None:
            context.window_manager.event_timer_remove(self._timer)
            self._timer = None
        if self._progress is not None:
            self._progress.cancel()
        runtime.state.stop()


class MATGEN_OT_cancel(Operator):
    bl_idname = "matgen.cancel"
    bl_label = "Cancel"
    bl_description = "Stop the running generation (Esc does the same)"
    bl_options = {"INTERNAL"}

    @classmethod
    def poll(cls, context):
        return runtime.state.running

    def execute(self, context):
        runtime.state.cancel_requested = True  # picked up by the running operator's next tick
        return {"FINISHED"}


class MATGEN_OT_reset_tweaks(Operator):
    bl_idname = "matgen.reset_tweaks"
    bl_label = "Reset"
    bl_description = "Put this section's settings back to their defaults"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    section: bpy.props.EnumProperty(
        items=[("PLACEMENT", "Placement", ""), ("COLOR", "Color", ""), ("SURFACE", "Surface", "")]
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and node_builder.is_matgen(obj.active_material)

    def execute(self, context):
        mat = context.active_object.active_material
        settings = mat.matgen
        keys = {"PLACEMENT": PLACEMENT_KEYS, "COLOR": COLOR_KEYS, "SURFACE": SURFACE_KEYS}[self.section]
        for key in keys:
            prop = settings.bl_rna.properties[key]
            if key == "metallic":
                value = float(mat.get(node_builder.METALLIC_GUESS, prop.default))
            elif getattr(prop, "is_array", False):
                value = tuple(prop.default_array)
            else:
                value = prop.default
            setattr(settings, key, value)
        node_builder.apply_settings(mat, settings)
        return {"FINISHED"}


_CLASSES = (MATGEN_OT_generate, MATGEN_OT_cancel, MATGEN_OT_reset_tweaks)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
