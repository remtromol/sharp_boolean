import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator

from .node_group import (
    MEETING_EDGE_ATTR,
    NODE_GROUP_VERSION,
    TEMP_EDGE_ATTR,
    get_nodes_mod_input,
    get_or_create_sharp_bool_node_group,
    get_socket_identifier,
    normalize_solver_to_ui,
    parse_node_group_name,
    resolve_solver_for_blender,
    set_nodes_mod_input,
)
from .properties import suppress_ui_sync


def is_sharp_bool_modifier(mod) -> bool:
    if mod is None or mod.type != "NODES" or mod.node_group is None:
        return False
    op, _, _ = parse_node_group_name(mod.node_group.name)
    return op is not None


def is_supported_boolean_modifier(mod) -> bool:
    if mod is None:
        return False
    return mod.type == "BOOLEAN" or is_sharp_bool_modifier(mod)


def get_boolean_modifiers(obj):
    if obj is None or obj.type != "MESH":
        return []
    return [m for m in obj.modifiers if is_supported_boolean_modifier(m)]


_LAST_SELECTION_SIG = None


def reset_selection_tracking():
    global _LAST_SELECTION_SIG
    _LAST_SELECTION_SIG = None


def _capture_selection_signature(context):
    if context is None:
        return None
    active = getattr(context, "active_object", None)
    active_ptr = active.as_pointer() if active is not None else 0
    selected = getattr(context, "selected_objects", None) or []
    mesh_ptrs = tuple(sorted(o.as_pointer() for o in selected if o is not None and o.type == "MESH"))
    return (active_ptr, mesh_ptrs)


def mark_selection_synced(context):
    global _LAST_SELECTION_SIG
    _LAST_SELECTION_SIG = _capture_selection_signature(context)


def sync_selection_state(context, force: bool = False):
    """Auto-deselect when 2+ meshes are selected (new cut prep); re-select active Boolean on single mesh."""
    global _LAST_SELECTION_SIG
    if context is None or context.scene is None or not hasattr(context.scene, "sharp_boolean"):
        return
    sig = _capture_selection_signature(context)
    if not force and sig == _LAST_SELECTION_SIG:
        return
    _LAST_SELECTION_SIG = sig

    settings = context.scene.sharp_boolean
    obj = getattr(context, "active_object", None)
    if obj is None or obj.type != "MESH":
        with suppress_ui_sync():
            settings.active_mod_index = -1
        return

    selected_meshes = [o for o in (getattr(context, "selected_objects", None) or []) if o is not None and o.type == "MESH"]
    if len(selected_meshes) >= 2:
        with suppress_ui_sync():
            settings.active_mod_index = -1
        return

    mod = get_target_boolean_modifier(obj)
    if mod is not None:
        obj.modifiers.active = mod
        with suppress_ui_sync():
            settings.active_mod_index = get_modifier_index(obj, mod)
        sync_panel_from_modifier(settings, mod)
    else:
        with suppress_ui_sync():
            settings.active_mod_index = -1


def get_active_boolean_modifier(obj):
    """Return active modifier only if it is a supported Boolean, otherwise None."""
    if obj is None or obj.type != "MESH":
        return None
    active = obj.modifiers.active
    return active if is_supported_boolean_modifier(active) else None


def get_selected_panel_boolean_modifier(context, obj=None):
    """Return the Boolean modifier currently selected in Active Boolean UIList, or None if deselected."""
    if context is None or context.scene is None or not hasattr(context.scene, "sharp_boolean"):
        return None
    target = obj if obj is not None else getattr(context, "active_object", None)
    if target is None or target.type != "MESH":
        return None
    idx = context.scene.sharp_boolean.active_mod_index
    if idx < 0 or idx >= len(target.modifiers):
        return None
    mod = target.modifiers[idx]
    if not is_supported_boolean_modifier(mod):
        return None
    if target.modifiers.active is not None and target.modifiers.active != mod:
        return None
    return mod


def get_target_boolean_modifier(obj):
    """Return active modifier if it is a supported Boolean, otherwise the last (newest) one."""
    if obj is None or obj.type != "MESH":
        return None
    active = obj.modifiers.active
    if is_supported_boolean_modifier(active):
        return active
    mods = get_boolean_modifiers(obj)
    return mods[-1] if mods else None


def get_modifier_index(obj, mod) -> int:
    if obj is None or mod is None:
        return -1
    for i, m in enumerate(obj.modifiers):
        if m == mod:
            return i
    return -1


def _collect_collection_meshes(col, exclude=None):
    """Safely collect all unique MESH objects in a collection and its children as a plain list."""
    if col is None:
        return []
    result = []
    seen = set()

    def _walk(c):
        if c is None:
            return
        for obj in list(c.objects):
            if obj is None or obj == exclude or obj.type != "MESH":
                continue
            key = obj.as_pointer()
            if key not in seen:
                seen.add(key)
                result.append(obj)
        for child in list(c.children):
            _walk(child)

    _walk(col)
    return result


def _is_mesh_non_manifold(context, obj) -> bool:
    """Return True if obj's mesh has 0 faces or any non-manifold/boundary edge."""
    if obj is None or obj.type != "MESH" or obj.data is None:
        return True

    eval_obj = None
    mesh = obj.data
    use_eval = context is not None and any(m.show_viewport for m in obj.modifiers)
    if use_eval:
        try:
            depsgraph = context.evaluated_depsgraph_get()
            eval_obj = obj.evaluated_get(depsgraph)
            mesh = eval_obj.to_mesh()
        except RuntimeError:
            eval_obj = None
            mesh = obj.data

    if mesh is None or len(mesh.polygons) == 0:
        if eval_obj is not None:
            eval_obj.to_mesh_clear()
        return True

    bm = bmesh.new()
    try:
        bm.from_mesh(mesh)
        if len(bm.faces) == 0:
            return True
        for edge in bm.edges:
            if not edge.is_manifold:
                return True
        return False
    finally:
        bm.free()
        if eval_obj is not None:
            eval_obj.to_mesh_clear()


def _find_non_manifold_objects(context, objects):
    """Return list of object names from objects that are non-manifold."""
    bad = []
    seen = set()
    for obj in objects:
        if obj is None or obj.as_pointer() in seen:
            continue
        seen.add(obj.as_pointer())
        if _is_mesh_non_manifold(context, obj):
            bad.append(obj.name)
    return bad


def _move_modifier_above_finishing(context, target, mod):
    """Ensure a Boolean modifier sits above Bevel / Weighted Normal finishing helpers."""
    if target is None or mod is None:
        return
    mod_idx = get_modifier_index(target, mod)
    if mod_idx < 0:
        return
    first_finishing = None
    for i, m in enumerate(target.modifiers):
        if m.type in {"BEVEL", "WEIGHTED_NORMAL"}:
            first_finishing = i
            break
    if first_finishing is not None and mod_idx > first_finishing:
        try:
            with context.temp_override(object=target, active_object=target):
                bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=first_finishing)
        except RuntimeError:
            pass


def _tag_view3d_redraw(context):
    if context is None or context.screen is None:
        return
    for area in context.screen.areas:
        if area.type == "VIEW_3D":
            area.tag_redraw()


def _is_ancestor(potential_ancestor, obj) -> bool:
    cur = obj.parent if obj is not None else None
    visited = set()
    while cur is not None:
        ptr = cur.as_pointer()
        if ptr in visited:
            break
        visited.add(ptr)
        if cur == potential_ancestor:
            return True
        cur = cur.parent
    return False


def _parent_cutter_keep_transform(cutter_obj, target_obj):
    """Parent cutter_obj to target_obj while preserving world transform (cycle-safe)."""
    if cutter_obj is None or target_obj is None or cutter_obj == target_obj:
        return
    if cutter_obj.parent == target_obj:
        return
    if _is_ancestor(cutter_obj, target_obj):
        return
    world_mat = cutter_obj.matrix_world.copy()
    cutter_obj.parent = target_obj
    try:
        cutter_obj.matrix_parent_inverse = target_obj.matrix_world.inverted()
    except ValueError:
        cutter_obj.matrix_parent_inverse.identity()
    cutter_obj.matrix_world = world_mat
    cutter_obj.update_tag()


def _unparent_cutter_keep_transform(cutter_obj, expected_parent=None):
    """Unparent cutter_obj while preserving world transform if unused elsewhere."""
    if cutter_obj is None or cutter_obj.name not in bpy.data.objects:
        return
    if cutter_obj.parent is None:
        return
    if expected_parent is not None and cutter_obj.parent != expected_parent:
        return
    if _is_cutter_still_referenced(cutter_obj):
        return
    world_mat = cutter_obj.matrix_world.copy()
    cutter_obj.parent = None
    cutter_obj.matrix_world = world_mat
    cutter_obj.update_tag()


def _get_modifier_operand_and_targets(mod):
    """Return (operand_type, cutter_obj, cutter_col, mesh_objects_list)."""
    if mod.type == "BOOLEAN":
        if mod.operand_type == "COLLECTION":
            col = mod.collection
            objs = _collect_collection_meshes(col)
            return "COLLECTION", None, col, objs
        obj = mod.object if (mod.object is not None and mod.object.type == "MESH") else None
        return "OBJECT", obj, None, ([obj] if obj is not None else [])

    if is_sharp_bool_modifier(mod):
        _, _, operand = parse_node_group_name(mod.node_group.name)
        if operand == "COLLECTION":
            sid = get_socket_identifier(mod.node_group, "Cutter Collection")
            col = get_nodes_mod_input(mod, sid)
            col = col if isinstance(col, bpy.types.Collection) else None
            objs = _collect_collection_meshes(col)
            return "COLLECTION", None, col, objs
        sid = get_socket_identifier(mod.node_group, "Cutter")
        obj = get_nodes_mod_input(mod, sid)
        obj = obj if (isinstance(obj, bpy.types.Object) and obj.type == "MESH") else None
        return "OBJECT", obj, None, ([obj] if obj is not None else [])

    return "OBJECT", None, None, []


def _get_modifier_cutters(mod):
    _, _, _, objs = _get_modifier_operand_and_targets(mod)
    return objs


def _is_cutter_still_referenced(cutter_obj) -> bool:
    for obj in bpy.data.objects:
        if obj is None or obj.type != "MESH":
            continue
        for mod in obj.modifiers:
            if not is_supported_boolean_modifier(mod):
                continue
            _, c_obj, c_col, _ = _get_modifier_operand_and_targets(mod)
            if c_obj == cutter_obj:
                return True
            if c_col is not None and any(o == cutter_obj for o in _collect_collection_meshes(c_col)):
                return True
    return False


def _is_collection_still_referenced(cutter_col) -> bool:
    if cutter_col is None:
        return False
    for obj in bpy.data.objects:
        if obj is None or obj.type != "MESH":
            continue
        for mod in obj.modifiers:
            if not is_supported_boolean_modifier(mod):
                continue
            _, _, c_col, _ = _get_modifier_operand_and_targets(mod)
            if c_col == cutter_col:
                return True
    return False


def _configure_cutter_display(cutter_obj, settings):
    if cutter_obj is None:
        return
    if settings.cutter_display == "WIRE":
        cutter_obj.display_type = "WIRE"
    elif settings.cutter_display == "BOUNDS":
        cutter_obj.display_type = "BOUNDS"
    elif settings.cutter_display == "KEEP":
        cutter_obj.display_type = "TEXTURED"
    cutter_obj.hide_render = settings.hide_cutter_render
    cutter_obj.update_tag()


def _restore_cutter_display(cutter_obj):
    if cutter_obj is None or cutter_obj.name not in bpy.data.objects:
        return
    if not _is_cutter_still_referenced(cutter_obj):
        cutter_obj.display_type = "TEXTURED"
        cutter_obj.hide_render = False
        cutter_obj.update_tag()


def _handle_cutters_after_apply(operand_type, cutters, cutter_col, action: str, target_obj=None):
    if operand_type == "COLLECTION":
        # Never delete Collection cutters on Apply; only Hide is allowed if unused elsewhere
        if action == "HIDE":
            if cutter_col is not None and not _is_collection_still_referenced(cutter_col):
                cutter_col.hide_viewport = True
                cutter_col.hide_render = True
            for cutter in cutters:
                if cutter is not None and cutter.name in bpy.data.objects:
                    if not _is_cutter_still_referenced(cutter):
                        cutter.hide_viewport = True
                        cutter.hide_render = True
        return

    for cutter in cutters:
        if cutter is None or cutter.name not in bpy.data.objects:
            continue
        if action == "KEEP":
            _unparent_cutter_keep_transform(cutter, expected_parent=target_obj)
        elif action == "HIDE":
            if not _is_cutter_still_referenced(cutter):
                cutter.hide_viewport = True
                cutter.hide_render = True
        elif action == "DELETE":
            if not _is_cutter_still_referenced(cutter):
                bpy.data.objects.remove(cutter, do_unlink=True)


def _get_or_create_edge_attr(mesh, name: str, data_type: str):
    attr = mesh.attributes.get(name)
    if attr is None:
        attr = mesh.attributes.new(name=name, type=data_type, domain="EDGE")
    return attr


def _stamp_pre_bool_edges(mesh):
    if mesh is None or len(mesh.edges) == 0:
        return
    attr = mesh.attributes.get(TEMP_EDGE_ATTR)
    if attr is not None:
        mesh.attributes.remove(attr)
    attr = mesh.attributes.new(name=TEMP_EDGE_ATTR, type="BOOLEAN", domain="EDGE")
    attr.data.foreach_set("value", [True] * len(mesh.edges))


def _remove_edge_attr(mesh, attr_name: str):
    if mesh is None:
        return
    attr = mesh.attributes.get(attr_name)
    if attr is not None:
        mesh.attributes.remove(attr)


def _remove_pre_bool_edges(mesh):
    _remove_edge_attr(mesh, TEMP_EDGE_ATTR)


def _select_edges_by_indices(mesh, edge_indices):
    edge_count = len(mesh.edges)
    if edge_count == 0 or not edge_indices:
        return
    mesh.polygons.foreach_set("select", [False] * len(mesh.polygons))
    mesh.vertices.foreach_set("select", [False] * len(mesh.vertices))
    sel = [False] * edge_count
    for idx in edge_indices:
        if 0 <= idx < edge_count:
            sel[idx] = True
    mesh.edges.foreach_set("select", sel)
    mesh.update()


def _apply_edge_flags_to_mask(mesh, new_edge_indices, settings):
    edge_count = len(mesh.edges)
    if edge_count == 0 or not new_edge_indices:
        return 0

    if settings.mark_sharp:
        attr = _get_or_create_edge_attr(mesh, "sharp_edge", "BOOLEAN")
        vals = [False] * edge_count
        attr.data.foreach_get("value", vals)
        for idx in new_edge_indices:
            vals[idx] = True
        attr.data.foreach_set("value", vals)

    if settings.mark_seam:
        if ".uv_seam" in mesh.attributes or hasattr(mesh.attributes, "new"):
            attr = _get_or_create_edge_attr(mesh, ".uv_seam", "BOOLEAN")
            vals = [False] * edge_count
            attr.data.foreach_get("value", vals)
            for idx in new_edge_indices:
                vals[idx] = True
            attr.data.foreach_set("value", vals)
        else:
            for idx in new_edge_indices:
                mesh.edges[idx].use_seam = True

    if settings.mark_bevel:
        attr = _get_or_create_edge_attr(mesh, "bevel_weight_edge", "FLOAT")
        vals = [0.0] * edge_count
        attr.data.foreach_get("value", vals)
        w = float(settings.bevel_weight)
        for idx in new_edge_indices:
            vals[idx] = w
        attr.data.foreach_set("value", vals)

    if settings.mark_crease:
        attr = _get_or_create_edge_attr(mesh, "crease_edge", "FLOAT")
        vals = [0.0] * edge_count
        attr.data.foreach_get("value", vals)
        w = float(settings.crease_weight)
        for idx in new_edge_indices:
            vals[idx] = w
        attr.data.foreach_set("value", vals)

    if settings.select_meeting_edges:
        _select_edges_by_indices(mesh, new_edge_indices)

    mesh.update()
    return len(new_edge_indices)


def _set_live_mod_inputs(mod, operand_type, cutter_obj, cutter_col, settings):
    ng = mod.node_group
    mapping = {
        "Mark Sharp": settings.mark_sharp,
        "UV Seam": settings.mark_seam,
        "Bevel Weight": settings.mark_bevel,
        "Bevel Value": float(settings.bevel_weight),
        "Edge Crease": settings.mark_crease,
        "Crease Value": float(settings.crease_weight),
        "Capture Meeting Edges": False,
    }
    if operand_type == "COLLECTION":
        mapping["Cutter Collection"] = cutter_col
    else:
        mapping["Cutter"] = cutter_obj

    for name, val in mapping.items():
        sock_id = get_socket_identifier(ng, name)
        if sock_id is not None:
            set_nodes_mod_input(mod, sock_id, val)


def _swap_live_node_group(mod, new_op: str, new_solver: str, new_operand: str):
    """Swap a Live Sharp modifier's node group while preserving all socket values."""
    old_ng = mod.node_group
    saved = {}
    sentinel = object()
    keys = (
        "Cutter",
        "Cutter Collection",
        "Mark Sharp",
        "UV Seam",
        "Bevel Weight",
        "Bevel Value",
        "Edge Crease",
        "Crease Value",
        "Capture Meeting Edges",
    )
    for sock_name in keys:
        sid = get_socket_identifier(old_ng, sock_name)
        if sid is not None:
            val = get_nodes_mod_input(mod, sid, sentinel)
            if val is not sentinel:
                saved[sock_name] = val

    new_ng = get_or_create_sharp_bool_node_group(new_op, new_solver, new_operand)
    mod.node_group = new_ng
    for sock_name, val in saved.items():
        sid = get_socket_identifier(new_ng, sock_name)
        if sid is not None:
            set_nodes_mod_input(mod, sid, val)


def _create_boolean_modifier(target, mode, op, solver, operand_type, cutter_obj, cutter_col, settings):
    if mode == "LIVE":
        ng = get_or_create_sharp_bool_node_group(op, solver, operand_type)
        mod = target.modifiers.new(name=f"SharpBool_{op.title()}", type="NODES")
        mod.node_group = ng
        _set_live_mod_inputs(mod, operand_type, cutter_obj, cutter_col, settings)
        return mod

    mod = target.modifiers.new(name=f"Boolean_{op.title()}", type="BOOLEAN")
    mod.operation = op
    mod.solver = resolve_solver_for_blender(mod, solver)
    if operand_type == "COLLECTION":
        mod.operand_type = "COLLECTION"
        mod.collection = cutter_col
    else:
        mod.operand_type = "OBJECT"
        mod.object = cutter_obj
    return mod


def sync_panel_from_modifier(settings, mod):
    """Sync N-panel controls to reflect the selected modifier's actual state."""
    if settings is None or mod is None or not is_supported_boolean_modifier(mod):
        return

    with suppress_ui_sync():
        if mod.type == "BOOLEAN":
            if mod.operation in {"UNION", "DIFFERENCE", "INTERSECT"}:
                settings.operation = mod.operation
            settings.solver = normalize_solver_to_ui(mod.solver)
        elif is_sharp_bool_modifier(mod):
            op, solver, _ = parse_node_group_name(mod.node_group.name)
            if op is not None:
                settings.operation = op
            if solver is not None:
                settings.solver = solver

            ng = mod.node_group
            flag_map = (
                ("Mark Sharp", "mark_sharp"),
                ("UV Seam", "mark_seam"),
                ("Bevel Weight", "mark_bevel"),
                ("Bevel Value", "bevel_weight"),
                ("Edge Crease", "mark_crease"),
                ("Crease Value", "crease_weight"),
            )
            sentinel = object()
            for sock_name, prop_name in flag_map:
                sid = get_socket_identifier(ng, sock_name)
                if sid is not None:
                    val = get_nodes_mod_input(mod, sid, sentinel)
                    if val is not sentinel:
                        setattr(settings, prop_name, val)

        # Sync cutter display / render visibility / parenting from modifier's cutter(s)
        operand_type, cutter_obj, _, cutters = _get_modifier_operand_and_targets(mod)
        sample_cutter = cutter_obj if cutter_obj is not None else (cutters[0] if cutters else None)
        if sample_cutter is not None:
            if sample_cutter.display_type == "WIRE":
                settings.cutter_display = "WIRE"
            elif sample_cutter.display_type == "BOUNDS":
                settings.cutter_display = "BOUNDS"
            else:
                settings.cutter_display = "KEEP"
            settings.hide_cutter_render = bool(sample_cutter.hide_render)

        if operand_type == "OBJECT" and cutter_obj is not None:
            owner_obj = getattr(mod, "id_data", None)
            if owner_obj is not None:
                settings.parent_cutter = (cutter_obj.parent == owner_obj)


def sync_active_modifier_solver(context, solver: str):
    if context is None:
        return
    target = getattr(context, "active_object", None)
    mod = get_selected_panel_boolean_modifier(context, target)
    if mod is None:
        return

    if mod.type == "BOOLEAN":
        mod.solver = resolve_solver_for_blender(mod, solver)
    elif is_sharp_bool_modifier(mod):
        op, cur_solver, operand = parse_node_group_name(mod.node_group.name)
        if op is not None and cur_solver != solver:
            _swap_live_node_group(mod, op, solver, operand)

    target.data.update()


def sync_active_modifier_operation(context, operation: str):
    if context is None:
        return
    target = getattr(context, "active_object", None)
    mod = get_selected_panel_boolean_modifier(context, target)
    if mod is None:
        return

    if mod.type == "BOOLEAN":
        mod.operation = operation
    elif is_sharp_bool_modifier(mod):
        cur_op, solver, operand = parse_node_group_name(mod.node_group.name)
        if cur_op is not None and cur_op != operation:
            _swap_live_node_group(mod, operation, solver, operand)

    target.data.update()


def sync_active_modifier_edge_flags(context, settings):
    if context is None:
        return
    target = getattr(context, "active_object", None)
    mod = get_selected_panel_boolean_modifier(context, target)
    if mod is None or not is_sharp_bool_modifier(mod):
        return

    ng = mod.node_group
    mapping = {
        "Mark Sharp": settings.mark_sharp,
        "UV Seam": settings.mark_seam,
        "Bevel Weight": settings.mark_bevel,
        "Bevel Value": float(settings.bevel_weight),
        "Edge Crease": settings.mark_crease,
        "Crease Value": float(settings.crease_weight),
    }
    for name, val in mapping.items():
        sock_id = get_socket_identifier(ng, name)
        if sock_id is not None:
            set_nodes_mod_input(mod, sock_id, val)

    target.data.update()


def sync_active_modifier_cutters(context, settings):
    if context is None:
        return
    target = getattr(context, "active_object", None)
    mod = get_selected_panel_boolean_modifier(context, target)
    if mod is None:
        return

    for cutter in _get_modifier_cutters(mod):
        if settings.cutter_display == "WIRE":
            cutter.display_type = "WIRE"
        elif settings.cutter_display == "BOUNDS":
            cutter.display_type = "BOUNDS"
        elif settings.cutter_display == "KEEP":
            cutter.display_type = "TEXTURED"
        cutter.hide_render = settings.hide_cutter_render
        cutter.update_tag()
    _tag_view3d_redraw(context)


def sync_active_modifier_parenting(context, should_parent: bool):
    if context is None:
        return
    target = getattr(context, "active_object", None)
    mod = get_selected_panel_boolean_modifier(context, target)
    if mod is None:
        return

    operand_type, cutter_obj, _, _ = _get_modifier_operand_and_targets(mod)
    # Single-object cutters only; skip Collection Booleans
    if operand_type != "OBJECT" or cutter_obj is None:
        return

    if should_parent:
        _parent_cutter_keep_transform(cutter_obj, target)
    else:
        if cutter_obj.parent == target:
            world_mat = cutter_obj.matrix_world.copy()
            cutter_obj.parent = None
            cutter_obj.matrix_world = world_mat
            cutter_obj.update_tag()
    _tag_view3d_redraw(context)


def _apply_single_boolean_modifier(context, target_obj, mod, settings):
    """Apply one Boolean modifier. Returns (marked_count_or_None, error_msg, warning_msg)."""
    mod_name = mod.name
    was_live_sharp = is_sharp_bool_modifier(mod)
    operand_type, cutter_obj, cutter_col, cutters = _get_modifier_operand_and_targets(mod)

    if operand_type == "OBJECT" and cutter_obj is None:
        return None, f"Skipped '{mod_name}': no cutter object assigned.", None
    if operand_type == "COLLECTION" and cutter_col is None:
        return None, f"Skipped '{mod_name}': no cutter collection assigned.", None

    meshes_to_clean = []
    fallback_note = None
    marked_count = 0

    try:
        if was_live_sharp:
            op, cur_solver, operand = parse_node_group_name(mod.node_group.name)
            if op is not None and mod.node_group.get("sharp_bool_version") != NODE_GROUP_VERSION:
                get_or_create_sharp_bool_node_group(op, cur_solver, operand)

            cap_sid = get_socket_identifier(mod.node_group, "Capture Meeting Edges")
            if cap_sid is not None:
                set_nodes_mod_input(mod, cap_sid, True)

            try:
                with context.temp_override(object=target_obj, active_object=target_obj):
                    bpy.ops.object.modifier_apply(modifier=mod_name)
            except RuntimeError as exc:
                err_str = str(exc)
                if cur_solver == "MANIFOLD" and "does not contain a mesh" in err_str.lower():
                    _swap_live_node_group(mod, op, "EXACT", operand)
                    cap_sid = get_socket_identifier(mod.node_group, "Capture Meeting Edges")
                    if cap_sid is not None:
                        set_nodes_mod_input(mod, cap_sid, True)
                    with context.temp_override(object=target_obj, active_object=target_obj):
                        bpy.ops.object.modifier_apply(modifier=mod_name)
                    fallback_note = f"'{mod_name}' fell back from Manifold to Exact (non-manifold geometry)."
                else:
                    raise

            mesh = target_obj.data
            meet_attr = mesh.attributes.get(MEETING_EDGE_ATTR)
            if meet_attr is not None and len(mesh.edges) > 0:
                vals = [False] * len(mesh.edges)
                meet_attr.data.foreach_get("value", vals)
                meeting_indices = [i for i, is_meet in enumerate(vals) if is_meet]
                marked_count = len(meeting_indices)
                if settings.select_meeting_edges and meeting_indices:
                    _select_edges_by_indices(mesh, meeting_indices)
        else:
            if normalize_solver_to_ui(mod.solver) == "MANIFOLD":
                bad = _find_non_manifold_objects(context, [target_obj] + cutters)
                if bad:
                    mod.solver = resolve_solver_for_blender(mod, "EXACT")
                    fallback_note = (
                        f"'{mod_name}' fell back from Manifold to Exact "
                        f"(non-manifold: {', '.join(bad[:3])})."
                    )

            _stamp_pre_bool_edges(target_obj.data)
            meshes_to_clean.append(target_obj.data)
            for c_obj in cutters:
                if c_obj is not None and c_obj.type == "MESH" and c_obj.data is not None and c_obj.data not in meshes_to_clean:
                    _stamp_pre_bool_edges(c_obj.data)
                    meshes_to_clean.append(c_obj.data)

            with context.temp_override(object=target_obj, active_object=target_obj):
                bpy.ops.object.modifier_apply(modifier=mod_name)

            mesh = target_obj.data
            pre_attr = mesh.attributes.get(TEMP_EDGE_ATTR)
            if pre_attr is not None and len(mesh.edges) > 0:
                vals = [False] * len(mesh.edges)
                pre_attr.data.foreach_get("value", vals)
                new_indices = [i for i, existed in enumerate(vals) if not existed]
                marked_count = _apply_edge_flags_to_mask(mesh, new_indices, settings)
    except RuntimeError as exc:
        return None, f"Could not apply '{mod_name}': {exc}", None
    finally:
        for mesh in meshes_to_clean:
            _remove_pre_bool_edges(mesh)
        _remove_pre_bool_edges(target_obj.data)
        _remove_edge_attr(target_obj.data, MEETING_EDGE_ATTR)

    _handle_cutters_after_apply(operand_type, cutters, cutter_col, settings.after_apply, target_obj=target_obj)
    return marked_count, None, fallback_note


class SHARPBOOL_OT_add_boolean(Operator):
    bl_idname = "sharp_boolean.add_boolean"
    bl_label = "Add Boolean"
    bl_description = (
        "Add a new Boolean modifier using the selected Mode, Solver, Operation, and Operand. "
        "Object mode requires cutter(s) + active target; Collection mode requires a chosen Collection"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        if active is None or active.type != "MESH" or context.mode != "OBJECT":
            return False
        settings = context.scene.sharp_boolean
        if settings.operand_type == "COLLECTION":
            return settings.cutter_collection is not None
        cutters = [o for o in context.selected_objects if o is not None and o != active and o.type == "MESH"]
        return len(cutters) > 0

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object
        op = settings.operation
        solver = settings.solver
        added_mod = None
        fallback_bad = []

        if settings.operand_type == "COLLECTION":
            col = settings.cutter_collection
            if col is None:
                self.report({"WARNING"}, "Choose a cutter Collection first.")
                return {"CANCELLED"}
            all_in_col = _collect_collection_meshes(col)
            if any(o == target for o in all_in_col):
                self.report(
                    {"WARNING"},
                    f"Target '{target.name}' is inside collection '{col.name}'. Move it out to avoid a circular Boolean.",
                )
                return {"CANCELLED"}
            if not all_in_col:
                self.report({"WARNING"}, f"Collection '{col.name}' has no mesh objects.")
                return {"CANCELLED"}

            if solver == "MANIFOLD":
                fallback_bad = _find_non_manifold_objects(context, [target] + all_in_col)
                if fallback_bad:
                    solver = "EXACT"

            for obj in all_in_col:
                _configure_cutter_display(obj, settings)

            added_mod = _create_boolean_modifier(
                target, settings.mode, op, solver, "COLLECTION", None, col, settings
            )
            _move_modifier_above_finishing(context, target, added_mod)
            count = 1
        else:
            cutters = [o for o in context.selected_objects if o is not None and o != target and o.type == "MESH"]
            if not cutters:
                self.report({"WARNING"}, "Select at least one cutter mesh and an active target mesh.")
                return {"CANCELLED"}

            if solver == "MANIFOLD":
                fallback_bad = _find_non_manifold_objects(context, [target] + cutters)
                if fallback_bad:
                    solver = "EXACT"

            for cutter in cutters:
                _configure_cutter_display(cutter, settings)
                if settings.parent_cutter:
                    _parent_cutter_keep_transform(cutter, target)
                added_mod = _create_boolean_modifier(
                    target, settings.mode, op, solver, "OBJECT", cutter, None, settings
                )
                _move_modifier_above_finishing(context, target, added_mod)
            count = len(cutters)

        if added_mod is not None:
            target.modifiers.active = added_mod
            with suppress_ui_sync():
                settings.active_mod_index = get_modifier_index(target, added_mod)
                settings.solver = solver
            mark_selection_synced(context)

        target.data.update()
        _tag_view3d_redraw(context)
        mode_label = "Live Sharp" if settings.mode == "LIVE" else "Standard"
        if fallback_bad:
            names = ", ".join(fallback_bad[:3])
            self.report(
                {"WARNING"},
                f"Non-manifold mesh ({names}); fell back from Manifold to Exact for {count} {mode_label} {op.title()} modifier(s).",
            )
        else:
            self.report(
                {"INFO"},
                f"Added {count} {mode_label} {op.title()} ({solver.title()}) modifier(s).",
            )
        return {"FINISHED"}


class SHARPBOOL_OT_live_slice(Operator):
    bl_idname = "sharp_boolean.live_slice"
    bl_label = "Live Slice"
    bl_description = (
        "Non-destructive Slice: keeps Difference on the active target and creates a duplicate "
        "with Intersect sharing the same cutter(s)"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        if active is None or active.type != "MESH" or context.mode != "OBJECT":
            return False
        settings = context.scene.sharp_boolean
        if settings.operand_type == "COLLECTION":
            return settings.cutter_collection is not None
        cutters = [o for o in context.selected_objects if o is not None and o != active and o.type == "MESH"]
        return len(cutters) > 0

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object
        solver = settings.solver
        fallback_bad = []

        if settings.operand_type == "COLLECTION":
            col = settings.cutter_collection
            if col is None:
                self.report({"WARNING"}, "Choose a cutter Collection first.")
                return {"CANCELLED"}
            all_in_col = _collect_collection_meshes(col)
            if any(o == target for o in all_in_col):
                self.report(
                    {"WARNING"},
                    f"Target '{target.name}' is inside collection '{col.name}'. Move it out first.",
                )
                return {"CANCELLED"}
            if not all_in_col:
                self.report({"WARNING"}, f"Collection '{col.name}' has no mesh objects.")
                return {"CANCELLED"}

            if solver == "MANIFOLD":
                fallback_bad = _find_non_manifold_objects(context, [target] + all_in_col)
                if fallback_bad:
                    solver = "EXACT"

            for obj in all_in_col:
                _configure_cutter_display(obj, settings)
            cutters = []
        else:
            col = None
            cutters = [o for o in context.selected_objects if o is not None and o != target and o.type == "MESH"]
            if not cutters:
                self.report({"WARNING"}, "Select at least one cutter mesh and an active target mesh.")
                return {"CANCELLED"}

            if solver == "MANIFOLD":
                fallback_bad = _find_non_manifold_objects(context, [target] + cutters)
                if fallback_bad:
                    solver = "EXACT"

            for cutter in cutters:
                _configure_cutter_display(cutter, settings)
                if settings.parent_cutter:
                    _parent_cutter_keep_transform(cutter, target)

        # Duplicate target object with independent mesh data
        slice_obj = target.copy()
        slice_obj.data = target.data.copy()
        slice_obj.name = f"{target.name}_Slice"
        for user_col in list(target.users_collection):
            user_col.objects.link(slice_obj)
        if not slice_obj.users_collection:
            context.scene.collection.objects.link(slice_obj)

        diff_mod = None
        if settings.operand_type == "COLLECTION":
            diff_mod = _create_boolean_modifier(
                target, settings.mode, "DIFFERENCE", solver, "COLLECTION", None, col, settings
            )
            _move_modifier_above_finishing(context, target, diff_mod)
            int_mod = _create_boolean_modifier(
                slice_obj, settings.mode, "INTERSECT", solver, "COLLECTION", None, col, settings
            )
            _move_modifier_above_finishing(context, slice_obj, int_mod)
        else:
            for cutter in cutters:
                diff_mod = _create_boolean_modifier(
                    target, settings.mode, "DIFFERENCE", solver, "OBJECT", cutter, None, settings
                )
                _move_modifier_above_finishing(context, target, diff_mod)
                int_mod = _create_boolean_modifier(
                    slice_obj, settings.mode, "INTERSECT", solver, "OBJECT", cutter, None, settings
                )
                _move_modifier_above_finishing(context, slice_obj, int_mod)

        if diff_mod is not None:
            target.modifiers.active = diff_mod
            with suppress_ui_sync():
                settings.active_mod_index = get_modifier_index(target, diff_mod)
                settings.operation = "DIFFERENCE"
                settings.solver = solver
            mark_selection_synced(context)

        target.data.update()
        slice_obj.data.update()
        _tag_view3d_redraw(context)
        if fallback_bad:
            names = ", ".join(fallback_bad[:3])
            self.report(
                {"WARNING"},
                f"Non-manifold mesh ({names}); fell back from Manifold to Exact for Live Slice '{slice_obj.name}'.",
            )
        else:
            self.report({"INFO"}, f"Created Live Slice '{slice_obj.name}' ({solver.title()}).")
        return {"FINISHED"}


class SHARPBOOL_OT_remove_boolean(Operator):
    bl_idname = "sharp_boolean.remove_boolean"
    bl_label = "Remove Boolean"
    bl_description = "Delete the selected Boolean modifier, unparent single-object cutter, and restore its display if unused"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        if active is None or active.type != "MESH" or context.mode != "OBJECT":
            return False
        return get_selected_panel_boolean_modifier(context, active) is not None

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object
        mod = get_selected_panel_boolean_modifier(context, target)
        if mod is None:
            return {"CANCELLED"}

        mod_name = mod.name
        operand_type, cutter_obj, _, cutters = _get_modifier_operand_and_targets(mod)
        target.modifiers.remove(mod)

        if operand_type == "OBJECT" and cutter_obj is not None:
            _unparent_cutter_keep_transform(cutter_obj, expected_parent=target)
            _restore_cutter_display(cutter_obj)
        elif operand_type == "COLLECTION":
            for c_obj in cutters:
                _restore_cutter_display(c_obj)

        next_mod = get_target_boolean_modifier(target)
        if next_mod is not None:
            target.modifiers.active = next_mod
            with suppress_ui_sync():
                settings.active_mod_index = get_modifier_index(target, next_mod)
            sync_panel_from_modifier(settings, next_mod)
        else:
            with suppress_ui_sync():
                settings.active_mod_index = -1

        target.data.update()
        _tag_view3d_redraw(context)
        self.report({"INFO"}, f"Removed '{mod_name}' and restored unused cutter.")
        return {"FINISHED"}


class SHARPBOOL_OT_select_cutter(Operator):
    bl_idname = "sharp_boolean.select_cutter"
    bl_label = "Select Cutter"
    bl_description = "Select this Boolean modifier's cutter object(s) in the 3D Viewport"
    bl_options = {"REGISTER", "UNDO"}

    modifier_name: StringProperty(name="Modifier Name", default="")

    @classmethod
    def poll(cls, context):
        active = context.active_object
        return active is not None and active.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        target = context.active_object
        mod = target.modifiers.get(self.modifier_name) if self.modifier_name else get_target_boolean_modifier(target)
        if mod is None or not is_supported_boolean_modifier(mod):
            return {"CANCELLED"}

        _, _, cutter_col, cutters = _get_modifier_operand_and_targets(mod)
        if not cutters:
            self.report({"WARNING"}, f"No cutter object assigned to '{mod.name}'.")
            return {"CANCELLED"}

        if cutter_col is not None:
            cutter_col.hide_viewport = False

        bpy.ops.object.select_all(action="DESELECT")
        first_valid = None
        for c_obj in cutters:
            if c_obj is None or c_obj.name not in bpy.data.objects:
                continue
            c_obj.hide_viewport = False
            try:
                c_obj.select_set(True)
                if first_valid is None:
                    first_valid = c_obj
            except RuntimeError:
                pass

        if first_valid is None:
            self.report({"WARNING"}, "Cutter object is not in the current View Layer.")
            return {"CANCELLED"}

        context.view_layer.objects.active = first_valid
        _tag_view3d_redraw(context)
        self.report({"INFO"}, f"Selected cutter '{first_valid.name}'.")
        return {"FINISHED"}


class SHARPBOOL_OT_move_boolean(Operator):
    bl_idname = "sharp_boolean.move_boolean"
    bl_label = "Reorder Boolean"
    bl_description = "Move the selected Boolean modifier up or down in the modifier stack"
    bl_options = {"REGISTER", "UNDO"}

    direction: EnumProperty(
        name="Direction",
        items=[
            ("UP", "Up", "Move modifier up"),
            ("DOWN", "Down", "Move modifier down"),
        ],
        default="UP",
    )

    @classmethod
    def poll(cls, context):
        active = context.active_object
        if active is None or active.type != "MESH" or context.mode != "OBJECT":
            return False
        return get_selected_panel_boolean_modifier(context, active) is not None and len(active.modifiers) > 1

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object
        mod = get_selected_panel_boolean_modifier(context, target)
        if mod is None:
            return {"CANCELLED"}

        mod_name = mod.name
        try:
            with context.temp_override(object=target, active_object=target):
                if self.direction == "UP":
                    bpy.ops.object.modifier_move_up(modifier=mod_name)
                else:
                    bpy.ops.object.modifier_move_down(modifier=mod_name)
        except RuntimeError as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}

        moved = target.modifiers.get(mod_name)
        if moved is not None:
            target.modifiers.active = moved
            with suppress_ui_sync():
                settings.active_mod_index = get_modifier_index(target, moved)

        _tag_view3d_redraw(context)
        return {"FINISHED"}


class SHARPBOOL_OT_convert_boolean(Operator):
    bl_idname = "sharp_boolean.convert_boolean"
    bl_label = "Convert Live / Standard"
    bl_description = "Convert this modifier in-place between Live Sharp (GeoNodes) and Standard Boolean"
    bl_options = {"REGISTER", "UNDO"}

    modifier_name: StringProperty(name="Modifier Name", default="")

    @classmethod
    def poll(cls, context):
        active = context.active_object
        return active is not None and active.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object
        mod = target.modifiers.get(self.modifier_name) if self.modifier_name else get_target_boolean_modifier(target)
        if mod is None or not is_supported_boolean_modifier(mod):
            return {"CANCELLED"}

        orig_index = get_modifier_index(target, mod)
        orig_name = mod.name
        is_custom_name = not (orig_name.startswith("SharpBool_") or orig_name.startswith("Boolean_"))
        show_vp = mod.show_viewport
        show_render = mod.show_render
        show_edit = mod.show_in_editmode
        show_cage = mod.show_on_cage
        operand_type, cutter_obj, cutter_col, _ = _get_modifier_operand_and_targets(mod)

        if mod.type == "BOOLEAN":
            op = mod.operation
            solver = normalize_solver_to_ui(mod.solver)
            target.modifiers.remove(mod)
            new_mod = _create_boolean_modifier(
                target, "LIVE", op, solver, operand_type, cutter_obj, cutter_col, settings
            )
            label = "Live Sharp"
        else:
            op, solver, _ = parse_node_group_name(mod.node_group.name)
            op = op or "DIFFERENCE"
            solver = solver or "EXACT"
            target.modifiers.remove(mod)
            new_mod = _create_boolean_modifier(
                target, "STANDARD", op, solver, operand_type, cutter_obj, cutter_col, settings
            )
            label = "Standard Boolean"

        new_mod.show_viewport = show_vp
        new_mod.show_render = show_render
        new_mod.show_in_editmode = show_edit
        new_mod.show_on_cage = show_cage
        if is_custom_name:
            new_mod.name = orig_name

        if 0 <= orig_index < len(target.modifiers):
            try:
                with context.temp_override(object=target, active_object=target):
                    bpy.ops.object.modifier_move_to_index(modifier=new_mod.name, index=orig_index)
            except RuntimeError:
                pass

        target.modifiers.active = new_mod
        with suppress_ui_sync():
            settings.active_mod_index = get_modifier_index(target, new_mod)
        sync_panel_from_modifier(settings, new_mod)
        target.data.update()
        _tag_view3d_redraw(context)

        self.report({"INFO"}, f"Converted modifier to {label} ({op.title()}, {solver.title()}).")
        return {"FINISHED"}


class SHARPBOOL_OT_add_bevel_helper(Operator):
    bl_idname = "sharp_boolean.add_bevel_helper"
    bl_label = "+ Bevel (Weight)"
    bl_description = "Add a Bevel modifier driven by bevel_weight_edge and enable Bevel Weight across all Live Sharp modifiers"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        return active is not None and active.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object

        if not settings.mark_bevel:
            with suppress_ui_sync():
                settings.mark_bevel = True

        # Enable Bevel Weight across all Live Sharp modifiers on the target
        for m in target.modifiers:
            if is_sharp_bool_modifier(m):
                ng = m.node_group
                sid_flag = get_socket_identifier(ng, "Bevel Weight")
                if sid_flag is not None:
                    set_nodes_mod_input(m, sid_flag, True)
                sid_val = get_socket_identifier(ng, "Bevel Value")
                if sid_val is not None:
                    set_nodes_mod_input(m, sid_val, float(settings.bevel_weight))

        existing = next((m for m in target.modifiers if m.type == "BEVEL"), None)
        if existing is not None:
            bevel = existing
            bevel.limit_method = "WEIGHT"
            if hasattr(bevel, "edge_weight"):
                bevel.edge_weight = "bevel_weight_edge"
            msg = f"Updated existing Bevel modifier '{bevel.name}' to Weight mode (preserved width/segments)."
        else:
            bevel = target.modifiers.new(name="SharpBool_Bevel", type="BEVEL")
            bevel.limit_method = "WEIGHT"
            if hasattr(bevel, "edge_weight"):
                bevel.edge_weight = "bevel_weight_edge"
            bevel.width = 0.01
            bevel.segments = 2
            bevel.use_clamp_overlap = True
            msg = f"Added '{bevel.name}' driven by bevel_weight_edge."

        # Keep Bevel above any Weighted Normal modifier
        wn_idx = next((i for i, m in enumerate(target.modifiers) if m.type == "WEIGHTED_NORMAL"), None)
        bevel_idx = get_modifier_index(target, bevel)
        if wn_idx is not None and bevel_idx > wn_idx:
            try:
                with context.temp_override(object=target, active_object=target):
                    bpy.ops.object.modifier_move_to_index(modifier=bevel.name, index=wn_idx)
            except RuntimeError:
                pass

        target.data.update()
        _tag_view3d_redraw(context)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SHARPBOOL_OT_add_weighted_normal_helper(Operator):
    bl_idname = "sharp_boolean.add_weighted_normal_helper"
    bl_label = "+ Weighted Normal"
    bl_description = "Add a Weighted Normal modifier with Keep Sharp enabled at the bottom of the stack"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        active = context.active_object
        return active is not None and active.type == "MESH" and context.mode == "OBJECT"

    def execute(self, context):
        target = context.active_object
        existing = next((m for m in target.modifiers if m.type == "WEIGHTED_NORMAL"), None)
        if existing is not None:
            wn = existing
            msg = f"Updated '{wn.name}' with Keep Sharp enabled."
        else:
            wn = target.modifiers.new(name="SharpBool_WeightedNormal", type="WEIGHTED_NORMAL")
            msg = f"Added '{wn.name}' with Keep Sharp enabled."

        wn.keep_sharp = True

        # Ensure Weighted Normal sits at the very bottom of the stack
        last_idx = len(target.modifiers) - 1
        if get_modifier_index(target, wn) != last_idx:
            try:
                with context.temp_override(object=target, active_object=target):
                    bpy.ops.object.modifier_move_to_index(modifier=wn.name, index=last_idx)
            except RuntimeError:
                pass

        target.data.update()
        _tag_view3d_redraw(context)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class SHARPBOOL_OT_apply_boolean(Operator):
    bl_idname = "sharp_boolean.apply_boolean"
    bl_label = "Apply Boolean & Mark Sharp"
    bl_description = "Apply Boolean modifier(s) on the active mesh and mark newly created meeting edges"
    bl_options = {"REGISTER", "UNDO"}

    apply_all: BoolProperty(
        name="Apply All",
        description="Apply all Boolean modifiers on the active object",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        active = context.active_object
        if active is None or active.type != "MESH" or context.mode != "OBJECT":
            return False
        return len(get_boolean_modifiers(active)) > 0

    def execute(self, context):
        settings = context.scene.sharp_boolean
        target = context.active_object

        if self.apply_all:
            mods = get_boolean_modifiers(target)
        else:
            mod = get_selected_panel_boolean_modifier(context, target)
            mods = [mod] if mod is not None else []

        if not mods:
            msg = "No Boolean modifiers found on the active object." if self.apply_all else "No active Boolean selected."
            self.report({"WARNING"}, msg)
            return {"CANCELLED"}

        if target.data.users > 1:
            self.report(
                {"WARNING"},
                f"'{target.name}' uses linked mesh data ({target.data.users} users). Make it single-user before applying.",
            )
            return {"CANCELLED"}

        total_marked = 0
        applied_count = 0
        warnings = []
        mod_names = [m.name for m in mods]
        for name in mod_names:
            mod = target.modifiers.get(name)
            if mod is None:
                continue
            marked, err, warn = _apply_single_boolean_modifier(context, target, mod, settings)
            if err is not None:
                warnings.append(err)
                continue
            if warn is not None:
                warnings.append(warn)
            total_marked += marked
            applied_count += 1

        next_mod = get_target_boolean_modifier(target)
        if next_mod is not None:
            target.modifiers.active = next_mod
            with suppress_ui_sync():
                settings.active_mod_index = get_modifier_index(target, next_mod)
            sync_panel_from_modifier(settings, next_mod)
        else:
            with suppress_ui_sync():
                settings.active_mod_index = -1

        _tag_view3d_redraw(context)
        if warnings and applied_count == 0:
            self.report({"WARNING"}, warnings[0])
            return {"CANCELLED"}
        if warnings:
            self.report(
                {"WARNING"},
                f"Applied {applied_count} modifier(s) ({total_marked} meeting edge(s)); {warnings[0]}",
            )
        else:
            self.report(
                {"INFO"},
                f"Applied {applied_count} Boolean modifier(s); marked {total_marked} meeting edge(s).",
            )
        return {"FINISHED"}


CLASSES = (
    SHARPBOOL_OT_add_boolean,
    SHARPBOOL_OT_live_slice,
    SHARPBOOL_OT_remove_boolean,
    SHARPBOOL_OT_select_cutter,
    SHARPBOOL_OT_move_boolean,
    SHARPBOOL_OT_convert_boolean,
    SHARPBOOL_OT_add_bevel_helper,
    SHARPBOOL_OT_add_weighted_normal_helper,
    SHARPBOOL_OT_apply_boolean,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
