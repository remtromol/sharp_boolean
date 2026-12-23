# Sharp Boolean (Blender 5.3 Extension)

Hard-surface Boolean workflow extension for Blender 4.2+ (built and tested on Blender 5.3.1). Automatically marks newly created Boolean meeting edges as **Sharp** (plus optional **UV Seam**, **Bevel Weight**, and **Edge Crease**) without erasing any pre-existing sharp edges on your mesh.

## Highlights

- **Live Sharp Mode (Geometry Nodes):** Marks meeting edges in real time across `Exact`, `Float`, and `Manifold` solvers for both **Object** and **Collection** cutters, with automatic fallback to `Exact` when `Manifold` encounters non-manifold geometry.
- **Standard Mode + Apply & Mark Sharp:** Works with Blender's native Boolean modifier and marks only the new meeting edges on commit using a temporary edge attribute.
- **Auto-Deselect for New Cuts:** Selecting a cutter + target (or switching to Collection mode) automatically deselects the active Boolean so you can configure settings for `+` or `Live Slice` without modifying existing cuts.
- **Parent Cutter:** Auto-parents single-object cutters to the target (`Keep Transform`) so cutters move with the target, and auto-unparents on Remove or `After Apply = Keep`.
- **Live Slice:** Non-destructively splits a mesh (`Difference` on original, `Intersect` on `<Target>_Slice`) sharing the same cutter(s).
- **Active Boolean Stack:** Scrollable N-panel list inside **Sidebar (N) > Edit > Sharp Boolean** with two-way live sync, object-switch auto-sync, **Select Cutter**, in-place **Live/Standard Convert**, **Viewport Toggle**, and **Up/Down** stack reordering.
- **Hard-Surface Helpers:** 1-click `+ Bevel (Weight)` (driven by `bevel_weight_edge`) and `+ Weighted Normal` (`Keep Sharp` at bottom of stack), with smart stack ordering above finishing modifiers.

## Quick Install

1. Download [`sharp_boolean_extension.zip`](sharp_boolean_extension.zip) (or grab the latest package from the repository's **Releases** tab).
2. Open Blender 5.3 (or 4.2+).
3. Drag and drop `sharp_boolean_extension.zip` into Blender (or go to **Edit > Preferences > Get Extensions > Install from Disk**).
4. Open **3D Viewport > Sidebar (N) > Edit > Sharp Boolean**.

## Folder Layout

```text
sharp_boolean/
├── sharp_boolean_extension.zip   # Install-ready Blender extension archive
├── readme.md                     # Project overview and quick install
├── TUTORIAL.md                   # End-user walkthrough and hard-surface recipes
├── tests/
│   └── test_sharp_boolean.py     # Headless Blender 5.3 regression suite
└── src/
    ├── blender_manifest.toml     # Extension metadata (v2.0.2)
    ├── __init__.py               # Registration + msgbus/selection auto-sync
    ├── properties.py             # Scene PropertyGroup + two-way update callbacks
    ├── node_group.py             # Geometry Nodes SharpBool tree builder
    ├── operators.py              # Add, Slice, Remove, Select, Move, Convert, Helpers, Apply
    └── ui.py                     # Edit-tab N-panel and Active Boolean UIList
```

## Documentation & Source

- [TUTORIAL.md](TUTORIAL.md) — End-user walkthrough, panel reference, and hard-surface workflow recipes.
- [src/](src/) — Extension source code and manifest (`blender_manifest.toml`).
- [tests/test_sharp_boolean.py](tests/test_sharp_boolean.py) — Headless Blender 5.3 regression test suite.
