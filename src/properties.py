from contextlib import contextmanager
import bpy
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
)
from bpy.types import PropertyGroup


_SYNCING_UI = False


@contextmanager
def suppress_ui_sync():
    global _SYNCING_UI
    prev = _SYNCING_UI
    _SYNCING_UI = True
    try:
        yield
    finally:
        _SYNCING_UI = prev


def _on_solver_update(self, context):
    if _SYNCING_UI:
        return
    from .operators import sync_active_modifier_solver
    sync_active_modifier_solver(context, self.solver)


def _on_operation_update(self, context):
    if _SYNCING_UI:
        return
    from .operators import sync_active_modifier_operation
    sync_active_modifier_operation(context, self.operation)


def _on_edge_flags_update(self, context):
    if _SYNCING_UI:
        return
    from .operators import sync_active_modifier_edge_flags
    sync_active_modifier_edge_flags(context, self)


def _on_cutter_display_update(self, context):
    if _SYNCING_UI:
        return
    from .operators import sync_active_modifier_cutters
    sync_active_modifier_cutters(context, self)


def _on_parent_cutter_update(self, context):
    if _SYNCING_UI:
        return
    from .operators import sync_active_modifier_parenting
    sync_active_modifier_parenting(context, self.parent_cutter)


def _on_operand_type_update(self, context):
    if _SYNCING_UI:
        return
    if self.operand_type == "COLLECTION":
        with suppress_ui_sync():
            self.active_mod_index = -1


def _on_cutter_collection_update(self, context):
    if _SYNCING_UI:
        return
    if self.cutter_collection is not None:
        with suppress_ui_sync():
            self.active_mod_index = -1


def _on_active_mod_index_update(self, context):
    if _SYNCING_UI or context is None:
        return
    from .operators import is_supported_boolean_modifier, sync_panel_from_modifier

    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH":
        return
    idx = self.active_mod_index
    if 0 <= idx < len(obj.modifiers):
        mod = obj.modifiers[idx]
        if is_supported_boolean_modifier(mod):
            obj.modifiers.active = mod
            sync_panel_from_modifier(self, mod)


class SharpBooleanSettings(PropertyGroup):
    mode: EnumProperty(
        name="Mode",
        description="Choose the Boolean type created when clicking + or Live Slice",
        items=[
            ("LIVE", "Live Sharp", "Create a live Geometry Nodes modifier that marks meeting edges in real time"),
            ("STANDARD", "Standard", "Create a native Blender Boolean modifier (mark meeting edges on Apply)"),
        ],
        default="LIVE",
    )

    solver: EnumProperty(
        name="Solver",
        description="Boolean solver algorithm (also updates the selected Boolean modifier)",
        items=[
            ("EXACT", "Exact", "Best for overlapping or coplanar geometry; uses native Intersecting Edges"),
            ("FLOAT", "Float", "Fast float-based solver (formerly Fast in Blender 4.x)"),
            ("MANIFOLD", "Manifold", "Fastest and robust solver for closed manifold meshes"),
        ],
        default="EXACT",
        update=_on_solver_update,
    )

    operation: EnumProperty(
        name="Operation",
        description="Boolean operation (switches the selected Boolean modifier and sets the preset for +)",
        items=[
            ("UNION", "Union", "Combine meshes", "SELECT_EXTEND", 0),
            ("DIFFERENCE", "Diff", "Subtract cutter from active mesh", "SELECT_SUBTRACT", 1),
            ("INTERSECT", "Intersect", "Keep overlapping volume", "SELECT_INTERSECT", 2),
        ],
        default="DIFFERENCE",
        update=_on_operation_update,
    )

    operand_type: EnumProperty(
        name="Operand",
        description="Use selected cutter object(s) or a cutter Collection when clicking + or Live Slice",
        items=[
            ("OBJECT", "Object", "Use selected cutter object(s) with active mesh as target"),
            ("COLLECTION", "Collection", "Use all mesh objects inside the chosen Collection"),
        ],
        default="OBJECT",
        update=_on_operand_type_update,
    )

    cutter_collection: PointerProperty(
        name="Collection",
        description="Collection of cutter meshes to use for Collection Booleans",
        type=bpy.types.Collection,
        update=_on_cutter_collection_update,
    )

    active_mod_index: IntProperty(
        name="Active Boolean Index",
        description="Selected Boolean modifier in the Active Boolean list (-1 when deselected)",
        default=-1,
        min=-1,
        update=_on_active_mod_index_update,
    )

    # Edge flags (live-synced to selected Live Sharp modifier)
    mark_sharp: BoolProperty(
        name="Mark Sharp",
        description="Mark newly created meeting edges as sharp",
        default=True,
        update=_on_edge_flags_update,
    )
    mark_seam: BoolProperty(
        name="UV Seam",
        description="Mark newly created meeting edges as UV seams",
        default=False,
        update=_on_edge_flags_update,
    )
    mark_bevel: BoolProperty(
        name="Bevel Weight",
        description="Assign bevel weight to newly created meeting edges",
        default=False,
        update=_on_edge_flags_update,
    )
    bevel_weight: FloatProperty(
        name="Bevel Weight Value",
        description="Bevel weight applied to meeting edges",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_on_edge_flags_update,
    )
    mark_crease: BoolProperty(
        name="Edge Crease",
        description="Assign subdivision crease to newly created meeting edges",
        default=False,
        update=_on_edge_flags_update,
    )
    crease_weight: FloatProperty(
        name="Edge Crease Value",
        description="Crease weight applied to meeting edges",
        default=1.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
        update=_on_edge_flags_update,
    )
    select_meeting_edges: BoolProperty(
        name="Select Meeting Edges (Apply)",
        description="Leave newly created meeting edges selected after applying a Boolean modifier",
        default=False,
    )

    # Cutter options (live-synced to selected modifier's cutter)
    parent_cutter: BoolProperty(
        name="Parent Cutter",
        description=(
            "Parent single-object cutters to the target (Keep Transform) so they move with it; "
            "skipped for Collection Booleans and auto-unparented on Remove or Apply = Keep"
        ),
        default=True,
        update=_on_parent_cutter_update,
    )
    cutter_display: EnumProperty(
        name="Cutter Display",
        description="Viewport display mode assigned to cutter objects",
        items=[
            ("WIRE", "Wire", "Display cutter as wireframe"),
            ("BOUNDS", "Bounds", "Display cutter as bounding box"),
            ("KEEP", "Keep", "Keep cutter as textured/solid display"),
        ],
        default="WIRE",
        update=_on_cutter_display_update,
    )
    hide_cutter_render: BoolProperty(
        name="Hide Cutter in Render",
        description="Disable cutter visibility in renders",
        default=True,
        update=_on_cutter_display_update,
    )
    after_apply: EnumProperty(
        name="After Apply",
        description="What to do with cutter object(s) after applying a Boolean modifier (Delete is skipped for Collection Booleans)",
        items=[
            ("KEEP", "Keep", "Leave cutter object(s) untouched and unparent single-object cutters"),
            ("HIDE", "Hide", "Hide cutter object(s) or collection in viewport and render"),
            ("DELETE", "Delete", "Remove single-object cutter(s) if unused elsewhere (skipped for Collection Booleans)"),
        ],
        default="HIDE",
    )

    # UI collapsible sections
    show_edge_flags: BoolProperty(
        name="Edge Flags",
        default=True,
    )
    show_cutter_options: BoolProperty(
        name="Cutter Options",
        default=True,
    )
    show_finishing: BoolProperty(
        name="Hard-Surface Helpers",
        default=True,
    )


def register():
    bpy.utils.register_class(SharpBooleanSettings)
    bpy.types.Scene.sharp_boolean = PointerProperty(type=SharpBooleanSettings)


def unregister():
    if hasattr(bpy.types.Scene, "sharp_boolean"):
        del bpy.types.Scene.sharp_boolean
    bpy.utils.unregister_class(SharpBooleanSettings)
