"""The MatGen side panel (3D Viewport > N-panel > MatGen tab)."""

import bpy
from bpy.types import Panel

from .generation.providers import get_provider
from .materials.node_builder import find_controls
from .preferences import get_prefs


def _missing_key_warning(context, provider_id):
    provider = get_provider(provider_id)
    if not provider.requires_key:
        return None
    prefs = get_prefs(context)
    key = prefs.hf_token if provider_id == "huggingface" else prefs.openai_api_key
    return None if key.strip() else f"Add your {provider.label} key in the add-on preferences."


class MATGEN_PT_main(Panel):
    bl_label = "MatGen"
    bl_idname = "MATGEN_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MatGen"

    def draw(self, context):
        layout = self.layout
        props = context.scene.matgen
        obj = context.active_object

        col = layout.column(align=True)
        col.prop(props, "prompt", text="", icon="MATERIAL")
        col.prop(props, "provider", text="")
        col.prop(props, "resolution", text="")

        warning = _missing_key_warning(context, props.provider)
        if warning:
            layout.label(text=warning, icon="ERROR")

        if obj is not None and hasattr(obj.data, "materials"):
            layout.label(text=f"Target: {obj.name}", icon="OBJECT_DATA")
        else:
            layout.label(text="Select a mesh, curve or text object.", icon="INFO")

        row = layout.row()
        row.scale_y = 1.5
        row.operator("matgen.generate", icon="SHADERFX")

        if props.status:
            icon = "ERROR" if props.status.startswith("Error") else "INFO"
            layout.label(text=props.status, icon=icon)


class MATGEN_PT_tweaks(Panel):
    bl_label = "Material Tweaks"
    bl_idname = "MATGEN_PT_tweaks"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MatGen"
    bl_parent_id = "MATGEN_PT_main"

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and bool(find_controls(obj.active_material))

    def draw(self, context):
        layout = self.layout
        for label, socket in find_controls(context.active_object.active_material):
            layout.prop(socket, "default_value", text=label, slider=True)


_CLASSES = (MATGEN_PT_main, MATGEN_PT_tweaks)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
