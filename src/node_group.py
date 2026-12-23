import bpy


NODE_GROUP_PREFIX = "SharpBool_"
TEMP_EDGE_ATTR = "_sb_pre_bool"
MEETING_EDGE_ATTR = "_sb_meeting"
NODE_GROUP_VERSION = 2


def resolve_solver_for_blender(node_or_mod, solver: str) -> str:
    """Resolve solver enum safely across Blender 4.2 - 5.3 (FAST -> FLOAT, MANIFOLD)."""
    prop = node_or_mod.bl_rna.properties.get("solver")
    if prop is None:
        return solver
    valid = {item.identifier for item in prop.enum_items}
    if solver in valid:
        return solver
    if solver == "FLOAT" and "FAST" in valid:
        return "FAST"
    if solver == "MANIFOLD":
        if "FLOAT" in valid:
            return "FLOAT"
        if "FAST" in valid:
            return "FAST"
    return "EXACT" if "EXACT" in valid else next(iter(valid))


def normalize_solver_to_ui(solver: str) -> str:
    """Map Blender solver identifier (including legacy FAST) to UI enum."""
    if solver == "FAST":
        return "FLOAT"
    if solver in {"EXACT", "FLOAT", "MANIFOLD"}:
        return solver
    return "EXACT"


def parse_node_group_name(name: str):
    """Return (operation, solver, operand) if name is a SharpBool node group, else (None, None, None)."""
    if not name or not name.startswith(NODE_GROUP_PREFIX):
        return None, None, None
    parts = name[len(NODE_GROUP_PREFIX):].split("_")
    if len(parts) == 2:
        op, solver = parts
        operand = "OBJECT"
    elif len(parts) == 3:
        op, solver, operand = parts
    else:
        return None, None, None
    if (
        op in {"UNION", "DIFFERENCE", "INTERSECT"}
        and solver in {"EXACT", "FLOAT", "MANIFOLD"}
        and operand in {"OBJECT", "COLLECTION"}
    ):
        return op, solver, operand
    return None, None, None


def get_socket_identifier(node_group, socket_name: str):
    """Find modifier input socket identifier by display name."""
    if node_group is None:
        return None
    for item in node_group.interface.items_tree:
        if item.item_type == "SOCKET" and item.in_out == "INPUT" and item.name == socket_name:
            return item.identifier
    return None


def get_nodes_mod_input(mod, sock_id: str, default=None):
    """Read a Geometry Nodes modifier input across Blender <=5.1 and 5.2+."""
    if not sock_id:
        return default
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        sock = getattr(props.inputs, sock_id, None)
        if sock is not None and hasattr(sock, "value"):
            return sock.value
    try:
        return mod.get(sock_id, default)
    except TypeError:
        return default


def set_nodes_mod_input(mod, sock_id: str, value) -> bool:
    """Write a Geometry Nodes modifier input across Blender <=5.1 and 5.2+."""
    if not sock_id:
        return False
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        sock = getattr(props.inputs, sock_id, None)
        if sock is not None and hasattr(sock, "value"):
            sock.value = value
            return True
    mod[sock_id] = value
    return True


def _get_enabled_socket(sockets, name: str):
    """Return the active (enabled) socket matching name (handles multi-type Value/Attribute sockets)."""
    for sock in sockets:
        if sock.name == name and sock.enabled:
            return sock
    return sockets[name]


def _add_interface_socket(ng, name: str, socket_type: str, in_out: str = "INPUT", default=None, min_val=None, max_val=None):
    sock = ng.interface.new_socket(name=name, in_out=in_out, socket_type=socket_type)
    if default is not None and hasattr(sock, "default_value"):
        sock.default_value = default
    if min_val is not None and hasattr(sock, "min_value"):
        sock.min_value = min_val
    if max_val is not None and hasattr(sock, "max_value"):
        sock.max_value = max_val
    return sock


def _ensure_interface_sockets(ng, operand: str):
    """Ensure required interface sockets exist (preserving existing identifiers on in-place upgrade)."""
    expected = [
        ("Geometry", "NodeSocketGeometry", "INPUT", None, None, None),
        (
            ("Cutter Collection", "NodeSocketCollection", "INPUT", None, None, None)
            if operand == "COLLECTION"
            else ("Cutter", "NodeSocketObject", "INPUT", None, None, None)
        ),
        ("Mark Sharp", "NodeSocketBool", "INPUT", True, None, None),
        ("UV Seam", "NodeSocketBool", "INPUT", False, None, None),
        ("Bevel Weight", "NodeSocketBool", "INPUT", False, None, None),
        ("Bevel Value", "NodeSocketFloat", "INPUT", 1.0, 0.0, 1.0),
        ("Edge Crease", "NodeSocketBool", "INPUT", False, None, None),
        ("Crease Value", "NodeSocketFloat", "INPUT", 1.0, 0.0, 1.0),
        ("Capture Meeting Edges", "NodeSocketBool", "INPUT", False, None, None),
        ("Geometry", "NodeSocketGeometry", "OUTPUT", None, None, None),
    ]
    existing = {
        (item.in_out, item.name)
        for item in ng.interface.items_tree
        if item.item_type == "SOCKET"
    }
    for name, sock_type, in_out, default, min_val, max_val in expected:
        if (in_out, name) not in existing:
            _add_interface_socket(ng, name, sock_type, in_out, default=default, min_val=min_val, max_val=max_val)


def _populate_sharp_bool_nodes(ng, operation: str, solver: str, operand: str):
    """Build (or rebuild) all internal nodes and links for a SharpBool Geometry Nodes tree."""
    ng.nodes.clear()
    _ensure_interface_sockets(ng, operand)

    nodes = ng.nodes
    links = ng.links

    n_in = nodes.new("NodeGroupInput")
    n_in.location = (-1100, 0)

    n_out = nodes.new("NodeGroupOutput")
    n_out.location = (1380, 0)

    # Cutter geometry (Object or Collection) in relative space
    if operand == "COLLECTION":
        n_col = nodes.new("GeometryNodeCollectionInfo")
        n_col.transform_space = "RELATIVE"
        n_col.location = (-880, -220)
        links.new(n_in.outputs["Cutter Collection"], n_col.inputs["Collection"])

        n_realize = nodes.new("GeometryNodeRealizeInstances")
        n_realize.location = (-680, -220)
        links.new(n_col.outputs["Instances"], n_realize.inputs["Geometry"])
        cutter_geo_out = n_realize.outputs["Geometry"]
    else:
        n_obj = nodes.new("GeometryNodeObjectInfo")
        n_obj.transform_space = "RELATIVE"
        n_obj.location = (-780, -220)
        links.new(n_in.outputs["Cutter"], n_obj.inputs["Object"])
        cutter_geo_out = n_obj.outputs["Geometry"]

    # Boolean node
    n_bool = nodes.new("GeometryNodeMeshBoolean")
    n_bool.operation = operation
    resolved_solver = resolve_solver_for_blender(n_bool, solver)
    if hasattr(n_bool, "solver"):
        n_bool.solver = resolved_solver
    n_bool.location = (-220, 0)

    # Both EXACT and MANIFOLD populate native Intersecting Edges in Blender 5.x.
    # FLOAT / legacy FAST do not, so they use pre-bool edge tagging.
    use_native_intersecting = resolved_solver in {"EXACT", "MANIFOLD"}

    if use_native_intersecting:
        mesh_a_out = n_in.outputs["Geometry"]
        mesh_b_out = cutter_geo_out
    else:
        n_tag_a = nodes.new("GeometryNodeStoreNamedAttribute")
        n_tag_a.data_type = "BOOLEAN"
        n_tag_a.domain = "EDGE"
        n_tag_a.inputs["Name"].default_value = TEMP_EDGE_ATTR
        _get_enabled_socket(n_tag_a.inputs, "Value").default_value = True
        n_tag_a.location = (-480, 120)
        links.new(n_in.outputs["Geometry"], n_tag_a.inputs["Geometry"])

        n_tag_b = nodes.new("GeometryNodeStoreNamedAttribute")
        n_tag_b.data_type = "BOOLEAN"
        n_tag_b.domain = "EDGE"
        n_tag_b.inputs["Name"].default_value = TEMP_EDGE_ATTR
        _get_enabled_socket(n_tag_b.inputs, "Value").default_value = True
        n_tag_b.location = (-480, -180)
        links.new(cutter_geo_out, n_tag_b.inputs["Geometry"])

        mesh_a_out = n_tag_a.outputs["Geometry"]
        mesh_b_out = n_tag_b.outputs["Geometry"]

    if operation == "DIFFERENCE":
        links.new(mesh_a_out, n_bool.inputs["Mesh 1"])
        links.new(mesh_b_out, n_bool.inputs["Mesh 2"])
    else:
        links.new(mesh_a_out, n_bool.inputs["Mesh 2"])
        links.new(mesh_b_out, n_bool.inputs["Mesh 2"])

    if use_native_intersecting:
        meeting_edges_socket = n_bool.outputs["Intersecting Edges"]
    else:
        n_read = nodes.new("GeometryNodeInputNamedAttribute")
        n_read.data_type = "BOOLEAN"
        n_read.inputs["Name"].default_value = TEMP_EDGE_ATTR
        n_read.location = (-220, -260)

        n_not = nodes.new("FunctionNodeBooleanMath")
        n_not.operation = "NOT"
        n_not.location = (0, -260)
        links.new(_get_enabled_socket(n_read.outputs, "Attribute"), n_not.inputs[0])
        meeting_edges_socket = n_not.outputs["Boolean"]

    current_geo = n_bool.outputs["Mesh"]

    # 1. Mark Sharp (Edge domain, Shade Smooth = False on selected meeting edges)
    n_and_sharp = nodes.new("FunctionNodeBooleanMath")
    n_and_sharp.operation = "AND"
    n_and_sharp.location = (80, -60)
    links.new(meeting_edges_socket, n_and_sharp.inputs[0])
    links.new(n_in.outputs["Mark Sharp"], n_and_sharp.inputs[1])

    n_sharp = nodes.new("GeometryNodeSetShadeSmooth")
    n_sharp.domain = "EDGE"
    n_sharp.inputs["Shade Smooth"].default_value = False
    n_sharp.location = (260, 40)
    links.new(current_geo, n_sharp.inputs["Geometry"])
    links.new(n_and_sharp.outputs["Boolean"], n_sharp.inputs["Selection"])
    current_geo = n_sharp.outputs["Geometry"]

    # 2. UV Seam (.uv_seam boolean edge attribute)
    n_and_seam = nodes.new("FunctionNodeBooleanMath")
    n_and_seam.operation = "AND"
    n_and_seam.location = (260, -160)
    links.new(meeting_edges_socket, n_and_seam.inputs[0])
    links.new(n_in.outputs["UV Seam"], n_and_seam.inputs[1])

    n_seam = nodes.new("GeometryNodeStoreNamedAttribute")
    n_seam.data_type = "BOOLEAN"
    n_seam.domain = "EDGE"
    n_seam.inputs["Name"].default_value = ".uv_seam"
    _get_enabled_socket(n_seam.inputs, "Value").default_value = True
    n_seam.location = (460, 40)
    links.new(current_geo, n_seam.inputs["Geometry"])
    links.new(n_and_seam.outputs["Boolean"], n_seam.inputs["Selection"])
    current_geo = n_seam.outputs["Geometry"]

    # 3. Bevel Weight (bevel_weight_edge float edge attribute)
    n_and_bevel = nodes.new("FunctionNodeBooleanMath")
    n_and_bevel.operation = "AND"
    n_and_bevel.location = (460, -200)
    links.new(meeting_edges_socket, n_and_bevel.inputs[0])
    links.new(n_in.outputs["Bevel Weight"], n_and_bevel.inputs[1])

    n_bevel = nodes.new("GeometryNodeStoreNamedAttribute")
    n_bevel.data_type = "FLOAT"
    n_bevel.domain = "EDGE"
    n_bevel.inputs["Name"].default_value = "bevel_weight_edge"
    n_bevel.location = (660, 40)
    links.new(current_geo, n_bevel.inputs["Geometry"])
    links.new(n_and_bevel.outputs["Boolean"], n_bevel.inputs["Selection"])
    links.new(n_in.outputs["Bevel Value"], _get_enabled_socket(n_bevel.inputs, "Value"))
    current_geo = n_bevel.outputs["Geometry"]

    # 4. Edge Crease (crease_edge float edge attribute)
    n_and_crease = nodes.new("FunctionNodeBooleanMath")
    n_and_crease.operation = "AND"
    n_and_crease.location = (660, -200)
    links.new(meeting_edges_socket, n_and_crease.inputs[0])
    links.new(n_in.outputs["Edge Crease"], n_and_crease.inputs[1])

    n_crease = nodes.new("GeometryNodeStoreNamedAttribute")
    n_crease.data_type = "FLOAT"
    n_crease.domain = "EDGE"
    n_crease.inputs["Name"].default_value = "crease_edge"
    n_crease.location = (860, 40)
    links.new(current_geo, n_crease.inputs["Geometry"])
    links.new(n_and_crease.outputs["Boolean"], n_crease.inputs["Selection"])
    links.new(n_in.outputs["Crease Value"], _get_enabled_socket(n_crease.inputs, "Value"))
    current_geo = n_crease.outputs["Geometry"]

    # Optional meeting-edge capture for Apply (accurate edge count + Select Meeting Edges)
    n_store_meeting = nodes.new("GeometryNodeStoreNamedAttribute")
    n_store_meeting.data_type = "BOOLEAN"
    n_store_meeting.domain = "EDGE"
    n_store_meeting.inputs["Name"].default_value = MEETING_EDGE_ATTR
    n_store_meeting.location = (1020, -140)
    links.new(current_geo, n_store_meeting.inputs["Geometry"])
    links.new(meeting_edges_socket, _get_enabled_socket(n_store_meeting.inputs, "Value"))

    n_switch_capture = nodes.new("GeometryNodeSwitch")
    n_switch_capture.input_type = "GEOMETRY"
    n_switch_capture.location = (1140, 40)
    links.new(n_in.outputs["Capture Meeting Edges"], n_switch_capture.inputs["Switch"])
    links.new(current_geo, _get_enabled_socket(n_switch_capture.inputs, "False"))
    links.new(n_store_meeting.outputs["Geometry"], _get_enabled_socket(n_switch_capture.inputs, "True"))
    current_geo = _get_enabled_socket(n_switch_capture.outputs, "Output")

    # Clean up temporary attribute if FLOAT / FAST mode used it
    if not use_native_intersecting:
        n_remove = nodes.new("GeometryNodeRemoveAttribute")
        n_remove.inputs["Name"].default_value = TEMP_EDGE_ATTR
        n_remove.location = (1260, 40)
        links.new(current_geo, n_remove.inputs["Geometry"])
        current_geo = n_remove.outputs["Geometry"]

    links.new(current_geo, n_out.inputs["Geometry"])
    ng["sharp_bool_version"] = NODE_GROUP_VERSION


def get_or_create_sharp_bool_node_group(operation: str, solver: str, operand: str = "OBJECT"):
    """Create, upgrade in-place, or reuse the Geometry Nodes tree for (operation, solver, operand)."""
    ng_name = f"{NODE_GROUP_PREFIX}{operation}_{solver}_{operand}"
    existing = bpy.data.node_groups.get(ng_name)
    if existing is not None and existing.type == "GEOMETRY":
        if existing.get("sharp_bool_version") == NODE_GROUP_VERSION:
            return existing
        _populate_sharp_bool_nodes(existing, operation, solver, operand)
        return existing

    ng = bpy.data.node_groups.new(name=ng_name, type="GeometryNodeTree")
    ng.is_modifier = True
    _populate_sharp_bool_nodes(ng, operation, solver, operand)
    return ng
