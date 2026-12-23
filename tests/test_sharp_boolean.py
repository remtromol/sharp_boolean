"""Headless Blender 5.3+ regression test suite for Sharp Boolean v2.0.1.

Run with:
    blender.exe -b --factory-startup --python tests/test_sharp_boolean.py
"""
import os
import sys
import traceback

import bpy

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import src as sharp_boolean


def _reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _count_sharp_edges(mesh):
    attr = mesh.attributes.get("sharp_edge")
    if attr is None or len(mesh.edges) == 0:
        return 0
    vals = [False] * len(mesh.edges)
    attr.data.foreach_get("value", vals)
    return sum(1 for v in vals if v)


def _count_selected_edges(mesh):
    return sum(1 for e in mesh.edges if e.select)


def _make_pair(target_fn, cutter_fn):
    target_fn()
    target = bpy.context.active_object
    target.name = "Target"
    cutter_fn()
    cutter = bpy.context.active_object
    cutter.name = "Cutter"
    bpy.ops.object.select_all(action="DESELECT")
    cutter.select_set(True)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    return target, cutter


def test_live_all_solvers_and_operations():
    for solver in ("EXACT", "FLOAT", "MANIFOLD"):
        for op in ("DIFFERENCE", "UNION", "INTERSECT"):
            _reset_scene()
            target, _ = _make_pair(
                lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
                lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
            )
            st = bpy.context.scene.sharp_boolean
            st.mode = "LIVE"
            st.solver = solver
            st.operation = op
            st.operand_type = "OBJECT"
            st.select_meeting_edges = True

            res = bpy.ops.sharp_boolean.add_boolean()
            assert res == {"FINISHED"}, f"add_boolean failed for {solver}/{op}"
            res = bpy.ops.sharp_boolean.apply_boolean(apply_all=False)
            assert res == {"FINISHED"}, f"apply_boolean failed for {solver}/{op}"

            sharp = _count_sharp_edges(target.data)
            sel = _count_selected_edges(target.data)
            assert sharp == 6, f"Live {solver}/{op}: expected 6 sharp edges, got {sharp}"
            assert sel == 6, f"Live {solver}/{op}: expected 6 selected edges, got {sel}"
            assert "_sb_pre_bool" not in target.data.attributes
            assert "_sb_meeting" not in target.data.attributes


def test_standard_all_solvers():
    for solver in ("EXACT", "FLOAT", "MANIFOLD"):
        _reset_scene()
        target, _ = _make_pair(
            lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
            lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
        )
        st = bpy.context.scene.sharp_boolean
        st.mode = "STANDARD"
        st.solver = solver
        st.operation = "DIFFERENCE"
        st.select_meeting_edges = True

        assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
        assert bpy.ops.sharp_boolean.apply_boolean(apply_all=False) == {"FINISHED"}
        assert _count_sharp_edges(target.data) == 6
        assert _count_selected_edges(target.data) == 6
        assert "_sb_pre_bool" not in target.data.attributes


def test_non_manifold_fallback_on_add_and_apply():
    # 1. Open target (Plane) with Manifold on Add -> falls back to Exact
    _reset_scene()
    target, _ = _make_pair(
        lambda: bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "MANIFOLD"
    st.operation = "DIFFERENCE"
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    assert "EXACT" in target.modifiers[-1].node_group.name
    assert bpy.ops.sharp_boolean.apply_boolean(apply_all=False) == {"FINISHED"}
    assert len(target.data.vertices) > 0

    # 2. Valid closed cube added with Manifold, then turned non-manifold BEFORE Apply -> Apply falls back to Exact
    _reset_scene()
    target, _ = _make_pair(
        lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "MANIFOLD"
    st.operation = "DIFFERENCE"
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    assert "MANIFOLD" in target.modifiers[-1].node_group.name

    # Delete one polygon to make target non-manifold after adding
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(target.data)
    bm.faces.ensure_lookup_table()
    bm.faces.remove(bm.faces[0])
    bm.to_mesh(target.data)
    bm.free()
    target.data.update()

    assert bpy.ops.sharp_boolean.apply_boolean(apply_all=False) == {"FINISHED"}
    assert len(target.data.vertices) > 0


def test_live_slice_manifold_fallback_and_shared_cutter_hide():
    _reset_scene()
    target, cutter = _make_pair(
        lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_plane_add(size=4, location=(0, 0, 0)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "MANIFOLD"
    st.after_apply = "HIDE"

    assert bpy.ops.sharp_boolean.live_slice() == {"FINISHED"}
    slice_obj = bpy.data.objects.get("Target_Slice")
    assert slice_obj is not None
    assert "EXACT" in target.modifiers[-1].node_group.name
    assert "EXACT" in slice_obj.modifiers[-1].node_group.name

    # Apply target first -> cutter is STILL referenced by Target_Slice, so it MUST NOT be hidden
    bpy.context.view_layer.objects.active = target
    assert bpy.ops.sharp_boolean.apply_boolean(apply_all=False) == {"FINISHED"}
    assert cutter.hide_viewport is False, "Shared cutter was hidden while Target_Slice still uses it!"

    # Apply Target_Slice -> now cutter is unreferenced, so it SHOULD be hidden
    bpy.ops.object.select_all(action="DESELECT")
    slice_obj.select_set(True)
    bpy.context.view_layer.objects.active = slice_obj
    assert bpy.ops.sharp_boolean.apply_boolean(apply_all=False) == {"FINISHED"}
    assert cutter.hide_viewport is True, "Unused cutter was not hidden after all references applied!"


def test_smart_stack_order_and_bevel_helper():
    _reset_scene()
    target, cutter1 = _make_pair(
        lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "EXACT"
    st.operation = "DIFFERENCE"
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}

    # Add Weighted Normal first, then Bevel -> Bevel must sit ABOVE Weighted Normal
    assert bpy.ops.sharp_boolean.add_weighted_normal_helper() == {"FINISHED"}
    assert bpy.ops.sharp_boolean.add_bevel_helper() == {"FINISHED"}
    types = [m.type for m in target.modifiers]
    assert types == ["NODES", "BEVEL", "WEIGHTED_NORMAL"], f"Unexpected stack order: {types}"

    # Customize bevel width/segments, then click + Bevel (Weight) again -> must preserve custom values
    bevel = target.modifiers["SharpBool_Bevel"]
    bevel.width = 0.042
    bevel.segments = 5
    assert bpy.ops.sharp_boolean.add_bevel_helper() == {"FINISHED"}
    assert abs(bevel.width - 0.042) < 1e-6, "Bevel width was clobbered!"
    assert bevel.segments == 5, "Bevel segments were clobbered!"

    # Add a second Boolean AFTER helpers -> must be inserted ABOVE Bevel & Weighted Normal
    bpy.ops.mesh.primitive_cube_add(size=1, location=(-0.7, -0.7, -0.7))
    cutter2 = bpy.context.active_object
    bpy.ops.object.select_all(action="DESELECT")
    cutter2.select_set(True)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    types = [m.type for m in target.modifiers]
    assert types == ["NODES", "NODES", "BEVEL", "WEIGHTED_NORMAL"], f"New Boolean not above helpers: {types}"

    # Calling + Bevel (Weight) enables Bevel Weight on ALL Live Sharp modifiers
    from src.node_group import get_nodes_mod_input, get_socket_identifier
    assert bpy.ops.sharp_boolean.add_bevel_helper() == {"FINISHED"}
    for m in target.modifiers:
        if m.type == "NODES":
            sid = get_socket_identifier(m.node_group, "Bevel Weight")
            assert get_nodes_mod_input(m, sid) is True


def test_panel_sync_no_silent_fallback_and_convert_fidelity():
    _reset_scene()
    target, cutter = _make_pair(
        lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "EXACT"
    st.operation = "DIFFERENCE"
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    bool_mod = target.modifiers[0]
    bool_mod.name = "MyCustomCut"
    bool_mod.show_render = False
    bool_mod.show_in_editmode = False

    # Add Bevel and make Bevel the active modifier -> changing panel solver must NOT mutate MyCustomCut
    assert bpy.ops.sharp_boolean.add_bevel_helper() == {"FINISHED"}
    target.modifiers.active = target.modifiers["SharpBool_Bevel"]
    st.solver = "FLOAT"
    assert "EXACT" in target.modifiers["MyCustomCut"].node_group.name, "Panel mutated non-active Boolean!"

    # Convert Live <-> Standard preserves custom name and visibility flags
    target.modifiers.active = target.modifiers["MyCustomCut"]
    assert bpy.ops.sharp_boolean.convert_boolean(modifier_name="MyCustomCut") == {"FINISHED"}
    conv = target.modifiers.get("MyCustomCut")
    assert conv is not None and conv.type == "BOOLEAN", "Custom name lost on Convert!"
    assert conv.show_render is False
    assert conv.show_in_editmode is False

    # Verify load_post handler is registered
    assert any(getattr(h, "__name__", "") == "_on_load_post" for h in bpy.app.handlers.load_post)


def test_auto_deselect_for_new_cut_and_collection():
    _reset_scene()
    target, cutter1 = _make_pair(
        lambda: bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0)),
        lambda: bpy.ops.mesh.primitive_cube_add(size=1, location=(0.7, 0.7, 0.7)),
    )
    st = bpy.context.scene.sharp_boolean
    st.mode = "LIVE"
    st.solver = "EXACT"
    st.operation = "DIFFERENCE"
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    first_mod = target.modifiers[0]
    assert st.active_mod_index == 0

    # Select a second cutter + target (2 meshes) -> triggers auto-deselect
    bpy.ops.mesh.primitive_cube_add(size=1, location=(-0.7, -0.7, -0.7))
    cutter2 = bpy.context.active_object
    bpy.ops.object.select_all(action="DESELECT")
    cutter2.select_set(True)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    sharp_boolean.operators.sync_selection_state(bpy.context)

    assert st.active_mod_index == -1, "Expected auto-deselect when 2+ meshes selected!"
    assert not bpy.ops.sharp_boolean.remove_boolean.poll(), "Remove should be disabled while deselected"
    assert not bpy.ops.sharp_boolean.move_boolean.poll(), "Move should be disabled while deselected"

    # Change Operation & Solver for the NEW cut -> must NOT mutate first_mod
    st.operation = "UNION"
    st.solver = "FLOAT"
    assert first_mod.node_group.name == "SharpBool_DIFFERENCE_EXACT_OBJECT", (
        f"Existing Boolean was mutated while deselected: {first_mod.node_group.name}"
    )

    # Add the second Boolean -> selects the newly created Boolean
    assert bpy.ops.sharp_boolean.add_boolean() == {"FINISHED"}
    assert len(target.modifiers) == 2
    assert target.modifiers[1].node_group.name == "SharpBool_UNION_FLOAT_OBJECT"
    assert st.active_mod_index == 1

    # Return to selecting only target -> auto-reselects active Boolean
    bpy.ops.object.select_all(action="DESELECT")
    target.select_set(True)
    bpy.context.view_layer.objects.active = target
    sharp_boolean.operators.sync_selection_state(bpy.context)
    assert st.active_mod_index == 1

    # Switch Operand to COLLECTION -> auto-deselects
    st.operand_type = "COLLECTION"
    assert st.active_mod_index == -1, "Expected auto-deselect on switching to Collection operand"


def main():
    sharp_boolean.register()
    tests = [
        test_live_all_solvers_and_operations,
        test_standard_all_solvers,
        test_non_manifold_fallback_on_add_and_apply,
        test_live_slice_manifold_fallback_and_shared_cutter_hide,
        test_smart_stack_order_and_bevel_helper,
        test_panel_sync_no_silent_fallback_and_convert_fidelity,
        test_auto_deselect_for_new_cut_and_collection,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"[PASS] {fn.__name__}")
        except Exception:
            failed += 1
            print(f"[FAIL] {fn.__name__}")
            traceback.print_exc()

    if failed:
        print(f"\nRESULT: {failed}/{len(tests)} tests FAILED")
        sys.exit(1)
    print(f"\nRESULT: All {len(tests)}/{len(tests)} tests PASSED")


if __name__ == "__main__":
    main()
