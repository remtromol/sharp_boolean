# AGENTS.md — Sharp Boolean Engineering Handoff

Use this document as the single source of truth when maintaining, extending, or debugging the **Sharp Boolean** Blender extension (`v2.0.1`).

## 1. Target Environment & Packaging

- **Target:** Blender `4.2.0`+ extension format (`schema_version = "1.0.0"`, `type = "add-on"`), actively developed and tested on **Blender 5.3.1** (Windows).
- **UI Location:** `VIEW_3D > UI (N-panel) > Edit > Sharp Boolean` (`VIEW3D_PT_sharp_boolean`).
- **Build Command:** Zip the contents of `src/` directly at the archive root (no nested folder required for `Install from Disk`):
  ```bash
  cd sharp_boolean/src && zip -r ../sharp_boolean_extension.zip blender_manifest.toml *.py
  ```
- **Syntax & Headless Test Check:** `python3 -m py_compile src/*.py`, validate `src/blender_manifest.toml` with Python `tomllib`, and run `blender.exe -b --factory-startup --python tests/test_sharp_boolean.py`.

## 2. Architecture & Module Responsibilities

| File | Responsibility |
| --- | --- |
| `src/blender_manifest.toml` | Extension ID (`sharp_boolean`), semver version (`2.0.1`), Blender min version, SPDX license. |
| `src/__init__.py` | Registers modules, subscribes `bpy.msgbus` to `(bpy.types.LayerObjects, "active")`, and re-subscribes in a `@persistent` `load_post` handler so object-switch auto-sync survives `File > New` / `File > Open`. |
| `src/properties.py` | `SharpBooleanSettings` (`Scene.sharp_boolean`). Holds `suppress_ui_sync()` re-entrancy guard and live update callbacks pushing `solver`, `operation`, `edge flags`, `cutter_display`, and `parent_cutter` to the **currently active** Boolean modifier only. |
| `src/node_group.py` | Builds, version-upgrades in-place (`NODE_GROUP_VERSION = 2`), and caches reusable Geometry Nodes trees named `SharpBool_{OP}_{SOLVER}_{OPERAND}`. Uses native `Intersecting Edges` for both `EXACT` and `MANIFOLD`, `_sb_pre_bool` edge-stamping for `FLOAT`/legacy `FAST`, and an optional `Capture Meeting Edges` switch (`_sb_meeting`) for accurate Apply counts and `Select Meeting Edges`. |
| `src/operators.py` | All 9 operators (`add_boolean`, `live_slice`, `remove_boolean`, `select_cutter`, `move_boolean`, `convert_boolean`, `add_bevel_helper`, `add_weighted_normal_helper`, `apply_boolean`), `bmesh` non-manifold checks with automatic `EXACT` fallback, smart stack placement above finishing helpers, shared-cutter `HIDE` protection, and temporary-attribute cleanup. |
| `src/ui.py` | `SHARPBOOL_UL_active_booleans` (filtered `UIList` on `obj.modifiers`) and `VIEW3D_PT_sharp_boolean`. |

## 3. Critical Blender 5.2+ / 5.3 Gotchas (Do Not Regress)

1. **`NodesModifier` Input Sockets (`TypeError` in 5.2+):**
   - `mod[sock_id] = val` raises `TypeError: bpy_struct[key] = val: id properties not supported for this type` in Blender 5.2+/5.3.
   - **Rule:** Always read/write via `get_nodes_mod_input()` and `set_nodes_mod_input()` in `node_group.py`, which use `getattr(mod.properties.inputs, sock_id).value` first and fall back to `mod[sock_id]` for <= 5.1.
2. **Multi-Type Geometry Nodes Sockets:**
   - `GeometryNodeStoreNamedAttribute` (`Value`), `GeometryNodeInputNamedAttribute` (`Attribute`), and `GeometryNodeSwitch` (`False`, `True`, `Output`) have multiple hidden sockets with the same name.
   - **Rule:** Always use `_get_enabled_socket(sockets, name)` instead of `sockets["Value"]`.
3. **`GeometryNodeMeshBoolean` Socket Wiring:**
   - `DIFFERENCE` uses `Mesh 1` (target) and `Mesh 2` (cutter).
   - `UNION` and `INTERSECT` hide `Mesh 1` and require **both** meshes linked to multi-input `Mesh 2`.
4. **Collection Cutters in Geometry Nodes:**
   - `GeometryNodeCollectionInfo` outputs instances; always pass its `Instances` output through `GeometryNodeRealizeInstances` before `Mesh Boolean`.
   - Always check `not any(o == target for o in _collect_collection_meshes(col))` before adding a Collection Boolean to prevent circular self-boolean graphs.
5. **Solver Enum Compatibility & Manifold Non-Manifold Guard:**
   - Blender 5.0+ renamed `FAST` to `FLOAT` and added `MANIFOLD` (`EXACT`, `FLOAT`, `MANIFOLD`).
   - Both `EXACT` and `MANIFOLD` populate native `Intersecting Edges` in Geometry Nodes (do **not** use `_sb_pre_bool` on `MANIFOLD`, because Manifold propagates `True` to all edges and yields 0 sharp edges). Only `FLOAT` / legacy `FAST` stamp `_sb_pre_bool` and remove it via `GeometryNodeRemoveAttribute`.
   - `GeometryNodeMeshBoolean (MANIFOLD)` outputs an empty `GeometrySet` (no Mesh component) on non-manifold meshes, crashing `modifier_apply` with `Evaluated geometry from modifier does not contain a mesh`. Always pre-check with `_find_non_manifold_objects()` on Add/Live Slice and catch/fallback to `EXACT` on Apply.
   - Always route solver assignments through `resolve_solver_for_blender()`.
6. **Never Mutate Objects While Iterating `col.all_objects`:**
   - Mutating `obj.display_type` during `for obj in col.all_objects` shifts Blender's RNA iterator, skipping items or yielding `None`.
   - **Rule:** Always call `_collect_collection_meshes(col)` to build a deduplicated plain Python `list` before mutating objects, then call `obj.update_tag()` and `_tag_view3d_redraw(context)`.
7. **Two-Way UI Sync Guard:**
   - Any programmatic update to `scene.sharp_boolean` properties (from clicking a `UIList` row, switching objects via `msgbus`, or finishing an operator) **must** run inside `with suppress_ui_sync():` to prevent callback loops or accidental modifier overwrites.
8. **Centered Full-Width Icon Buttons (`+` / `-`):**
   - Passing `text=" "` with `icon="ADD"` left-aligns the icon in Blender.
   - **Rule:** Keep `text=""` with `icon="ADD"` / `icon="REMOVE"` and set `row.scale_x = 10.0` on `layout.row(align=True)`.
9. **Parenting & Collection Safety Invariants:**
   - `Parent Cutter` applies **only** to single-object cutters (`operand_type == "OBJECT"`), uses matrix math for `Keep Transform`, checks `_is_ancestor()` to block cycles, and auto-unparents on `-` Remove or `Apply` with `After Apply = Keep` (if unreferenced elsewhere).
   - `After Apply = Delete` is intentionally skipped for Collection Booleans so shared cutter collections are never deleted.
   - `Apply` checks `target.data.users > 1`, validates non-empty cutters, catches `RuntimeError`, and always cleans `_sb_pre_bool` in a `finally:` block.

## 4. Built-In Mesh Edge Attributes Used

- `sharp_edge` (`BOOLEAN`, `EDGE`) — driven via `Set Shade Smooth (domain='EDGE', Shade Smooth=False)` in GeoNodes, or direct attribute write on Standard Apply.
- `.uv_seam` (`BOOLEAN`, `EDGE`) — UV seams.
- `bevel_weight_edge` (`FLOAT`, `EDGE`) — consumed by `SHARPBOOL_OT_add_bevel_helper` (`limit_method='WEIGHT'`).
- `crease_edge` (`FLOAT`, `EDGE`) — Subdivision Surface crease.

## 5. Manual Smoke-Test Checklist (Blender 5.3+)

1. **Object Live Sharp:** Select cutter + smooth target > `+` (Diff/Exact) > verify cutter turns Wire, parents to target, target moves cutter, seam is sharp.
2. **Solver & Operation Switch:** Toggle `Exact / Float / Manifold` and `Union / Diff / Intersect` > verify live viewport updates without duplicating modifiers.
3. **Collection Boolean:** Switch `Operand` to `Collection`, pick a collection of 5+ meshes > `+` > verify all meshes turn Wire immediately; verify warning if target is inside the collection.
4. **Live Slice:** Click `Live Slice` > verify `<Target>_Slice` is created with `Intersect` and original has `Difference`.
5. **Active Boolean List:** Click rows, click **Eyedropper** (Select Cutter), **Refresh** (Convert Live <-> Standard preserving stack index), **Monitor** (viewport toggle), and **Up/Down** arrows.
6. **Helpers & Commit:** Click `+ Bevel (Weight)` and `+ Weighted Normal`, then `Apply Boolean & Mark Sharp` on both Live Sharp and Standard modifiers (confirm existing sharp edges are preserved and `_sb_pre_bool` is absent from Mesh Attributes afterward).
