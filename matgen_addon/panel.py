"""The MatGen side panel (3D Viewport > N-panel > MatGen tab)."""

import bpy
from bpy.types import Panel

from .materials.node_builder import (
    BUMP_NODE,
    HSV_NODE,
    NORMAL_MAP_NODE,
    ROUGHNESS_NODE,
    find_mapping,
    has_metallic_map,
    has_node,
    is_matgen,
)
from .preferences import get_prefs, missing_settings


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

        warning = missing_settings(get_prefs(context), props.provider)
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


def _active_matgen_material(context):
    obj = context.active_object
    mat = obj.active_material if obj is not None else None
    return mat if is_matgen(mat) else None


class _TweakPanel(Panel):
    """Shared setup for the three tweak sections under the main panel."""

    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MatGen"
    bl_parent_id = "MATGEN_PT_main"
    section = ""

    @classmethod
    def poll(cls, context):
        return _active_matgen_material(context) is not None

    def draw_header_preset(self, context):
        op = self.layout.operator("matgen.reset_tweaks", text="", icon="LOOP_BACK", emboss=False)
        op.section = self.section

    def draw(self, context):
        mat = _active_matgen_material(context)
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        self.draw_settings(layout, mat, mat.matgen)


class MATGEN_PT_placement(_TweakPanel):
    bl_label = "Placement"
    bl_idname = "MATGEN_PT_placement"
    section = "PLACEMENT"

    def draw_settings(self, layout, mat, s):
        if find_mapping(mat) is None:
            layout.label(text="This material has no Mapping node.", icon="INFO")
            return
        row = layout.row()
        row.use_property_split = False
        row.prop(s, "coordinates", expand=True)
        layout.prop(s, "scale")
        layout.column(align=True).prop(s, "stretch")
        layout.column(align=True).prop(s, "offset")
        layout.column(align=True).prop(s, "rotation")
        layout.prop(s, "edge_blend", slider=True)


class MATGEN_PT_color(_TweakPanel):
    bl_label = "Color"
    bl_idname = "MATGEN_PT_color"
    section = "COLOR"

    def draw_settings(self, layout, mat, s):
        if not has_node(mat, HSV_NODE):
            layout.label(text="Regenerate to get colour controls.", icon="INFO")
            return
        for name in ("hue_shift", "saturation", "brightness", "contrast"):
            layout.prop(s, name, slider=True)


class MATGEN_PT_surface(_TweakPanel):
    bl_label = "Surface"
    bl_idname = "MATGEN_PT_surface"
    section = "SURFACE"

    def draw_settings(self, layout, mat, s):
        if has_node(mat, ROUGHNESS_NODE):
            layout.prop(s, "roughness", slider=True)
        row = layout.row()
        row.enabled = not has_metallic_map(mat)  # a metallic image overrides the number
        row.prop(s, "metallic", slider=True)
        if has_node(mat, BUMP_NODE):
            layout.prop(s, "bump_strength", slider=True)
            layout.prop(s, "bump_depth")
            layout.prop(s, "invert_bump")
        elif has_node(mat, NORMAL_MAP_NODE):
            layout.prop(s, "bump_strength", text="Normal Strength", slider=True)


_CLASSES = (MATGEN_PT_main, MATGEN_PT_placement, MATGEN_PT_color, MATGEN_PT_surface)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
