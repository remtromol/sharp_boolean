import bpy
from bpy.types import Panel, UIList

from .operators import (
    get_boolean_modifiers,
    get_selected_panel_boolean_modifier,
    is_sharp_bool_modifier,
    is_supported_boolean_modifier,
)


class SHARPBOOL_UL_active_booleans(UIList):
    bl_idname = "SHARPBOOL_UL_active_booleans"

    def filter_items(self, context, data, propname):
        modifiers = getattr(data, propname)
        bitflag = self.bitflag_filter_item
        flt_flags = [
            bitflag if is_supported_boolean_modifier(mod) else 0
            for mod in modifiers
        ]
        return flt_flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mod = item
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            is_live = is_sharp_bool_modifier(mod)
            mod_icon = "GEOMETRY_NODES" if is_live else "MOD_BOOLEAN"
            row.prop(mod, "name", text="", emboss=False, icon=mod_icon)

            sub = row.row(align=True)
            op_sel = sub.operator(
                "sharp_boolean.select_cutter",
                text="",
                icon="EYEDROPPER",
                emboss=False,
            )
            op_sel.modifier_name = mod.name

            op_conv = sub.operator(
                "sharp_boolean.convert_boolean",
                text="",
                icon="FILE_REFRESH",
                emboss=False,
            )
            op_conv.modifier_name = mod.name

            sub.prop(mod, "show_viewport", text="", emboss=False)
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text="", icon="MOD_BOOLEAN")


class VIEW3D_PT_sharp_boolean(Panel):
    bl_label = "Sharp Boolean"
    bl_idname = "VIEW3D_PT_sharp_boolean"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Edit"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.sharp_boolean
        active = context.active_object
        bool_mods = get_boolean_modifiers(active)

        # 1. Top Mode Toggle Button Bar (controls what + and Live Slice create)
        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_y = 1.15
        row.prop(settings, "mode", expand=True)

        # 2. Solver Selector (live-updates selected modifier)
        col = layout.column(align=True)
        col.label(text="Solver:")
        row = col.row(align=True)
        row.prop(settings, "solver", expand=True)

        # 3. Boolean Operation Selector (switches selected modifier + preset for +)
        col = layout.column(align=True)
        col.label(text="Boolean Operation:")
        row = col.row(align=True)
        row.scale_y = 1.15
        row.prop(settings, "operation", expand=True)

        # 4. Operand Type (Object | Collection) + Collection Picker
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(settings, "operand_type", expand=True)
        if settings.operand_type == "COLLECTION":
            col.prop(settings, "cutter_collection", text="")

        # 5. Add (+), Remove (-), and Live Slice
        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_x = 10.0
        row.scale_y = 1.15
        row.operator("sharp_boolean.add_boolean", text="", icon="ADD")
        row.operator("sharp_boolean.remove_boolean", text="", icon="REMOVE")

        row = col.row(align=True)
        row.scale_y = 1.1
        row.operator("sharp_boolean.live_slice", text="Live Slice", icon="MOD_EXPLODE")

        # 6. Scrollable "Active Boolean" List + Up/Down Stack Reorder
        box = layout.box()
        col = box.column(align=True)
        col.label(text=f"Active Boolean ({len(bool_mods)})", icon="MOD_BOOLEAN")
        if active is not None and active.type == "MESH":
            row = col.row(align=True)
            row.template_list(
                "SHARPBOOL_UL_active_booleans",
                "",
                active,
                "modifiers",
                settings,
                "active_mod_index",
                rows=3,
                maxrows=6,
            )
            side = row.column(align=True)
            op_up = side.operator("sharp_boolean.move_boolean", text="", icon="TRIA_UP")
            op_up.direction = "UP"
            op_dn = side.operator("sharp_boolean.move_boolean", text="", icon="TRIA_DOWN")
            op_dn.direction = "DOWN"
        else:
            col.label(text="Select a mesh object", icon="INFO")

        # 7. Collapsible: Edge Flags
        box = layout.box()
        row = box.row(align=True)
        icon = "TRIA_DOWN" if settings.show_edge_flags else "TRIA_RIGHT"
        row.prop(settings, "show_edge_flags", text="Edge Flags", icon=icon, emboss=False)

        if settings.show_edge_flags:
            col = box.column(align=True)
            col.prop(settings, "mark_sharp")
            col.prop(settings, "mark_seam")

            row = col.row(align=True)
            row.prop(settings, "mark_bevel", text="Bevel")
            sub = row.row(align=True)
            sub.enabled = settings.mark_bevel
            sub.prop(settings, "bevel_weight", text="", slider=True)

            row = col.row(align=True)
            row.prop(settings, "mark_crease", text="Crease")
            sub = row.row(align=True)
            sub.enabled = settings.mark_crease
            sub.prop(settings, "crease_weight", text="", slider=True)

            col.separator(factor=0.5)
            col.prop(settings, "select_meeting_edges")

        # 8. Collapsible: Cutter Options
        box = layout.box()
        row = box.row(align=True)
        icon = "TRIA_DOWN" if settings.show_cutter_options else "TRIA_RIGHT"
        row.prop(settings, "show_cutter_options", text="Cutter Options", icon=icon, emboss=False)

        if settings.show_cutter_options:
            col = box.column(align=True)
            col.prop(settings, "parent_cutter")
            col.separator(factor=0.4)

            col.label(text="Cutter Display:")
            row = col.row(align=True)
            row.prop(settings, "cutter_display", expand=True)

            col.separator(factor=0.4)
            col.prop(settings, "hide_cutter_render")

            col.separator(factor=0.4)
            col.label(text="After Apply:")
            row = col.row(align=True)
            row.prop(settings, "after_apply", expand=True)

        # 9. Collapsible: Hard-Surface Helpers
        box = layout.box()
        row = box.row(align=True)
        icon = "TRIA_DOWN" if settings.show_finishing else "TRIA_RIGHT"
        row.prop(settings, "show_finishing", text="Hard-Surface Helpers", icon=icon, emboss=False)

        if settings.show_finishing:
            row = box.row(align=True)
            row.scale_y = 1.1
            row.operator("sharp_boolean.add_bevel_helper", text="+ Bevel (Weight)", icon="MOD_BEVEL")
            row.operator("sharp_boolean.add_weighted_normal_helper", text="+ Weighted Normal", icon="MOD_NORMALEDIT")

        # 10. Commit / Apply Section (Bottom)
        selected_bool = get_selected_panel_boolean_modifier(context, active)
        box = layout.box()
        col = box.column(align=True)
        col.label(text="Commit & Mark Meeting Edges", icon="CHECKMARK")

        row = col.row(align=True)
        row.scale_y = 1.25
        row.enabled = selected_bool is not None
        op_apply = row.operator(
            "sharp_boolean.apply_boolean",
            text="Apply Boolean & Mark Sharp",
            icon="CHECKMARK",
        )
        op_apply.apply_all = False

        row = col.row(align=True)
        op_all = row.operator(
            "sharp_boolean.apply_boolean",
            text=f"Apply All Booleans ({len(bool_mods)})",
            icon="MODIFIER_ON",
        )
        op_all.apply_all = True


CLASSES = (
    SHARPBOOL_UL_active_booleans,
    VIEW3D_PT_sharp_boolean,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
