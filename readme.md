# Sharp Boolean (Blender 5.3 Extension)

Hard-surface Boolean workflow extension for Blender 4.2+ (built and tested on Blender 5.3.1). Automatically marks newly created Boolean meeting edges as **Sharp** (plus optional **UV Seam**, **Bevel Weight**, and **Edge Crease**) without erasing any pre-existing sharp edges on your mesh.

## Highlights

- **Live Sharp Mode (Geometry Nodes):** Marks meeting edges in real time across `Exact`, `Float`, and `Manifold` solvers for both **Object** and **Collection** cutters.
- **Standard Mode + Apply & Mark Sharp:** Works with Blender's native Boolean modifier and marks only the new meeting edges on commit using a temporary edge attribute.
- **Parent Cutter:** Auto-parents single-object cutters to the target (`Keep Transform`) so cutters move with the target, and auto-unparents on Remove or `After Apply = Keep`.
- **Live Slice:** Non-destructively splits a mesh (`Difference` on original, `Intersect` on `<Target>_Slice`) sharing the same cutter(s).
- **Active Boolean Stack:** Scrollable N-panel list inside **Sidebar (N) > Edit > Sharp Boolean** with two-way live sync, object-switch auto-sync, **Select Cutter**, in-place **Live/Standard Convert**, **Viewport Toggle**, and **Up/Down** stack reordering.
- **Hard-Surface Helpers:** 1-click `+ Bevel (Weight)` (driven by `bevel_weight_edge`) and `+ Weighted Normal` (`Keep Sharp` at bottom of stack).

## Quick Install

1. Open Blender 5.3.
2. Drag and drop `sharp_boolean_extension.zip` into Blender (or go to **Edit > Preferences > Get Extensions > Install from Disk**).
3. Open **3D Viewport > Sidebar (N) > Edit > Sharp Boolean**.

## Folder Layout

```text
sharp_boolean/
├── sharp_boolean_extension.zip   # Install-ready Blender extension archive
├── README.md                     # Project overview and quick install
├── TUTORIAL.md                   # End-user walkthrough and hard-surface recipes
├── AGENTS.md                     # Developer & AI agent architecture handoff
└── src/
    ├── blender_manifest.toml     # Extension metadata (v2.0.0)
    ├── __init__.py               # Registration + msgbus active-object sync
    ├── properties.py             # Scene PropertyGroup + two-way update callbacks
    ├── node_group.py             # Geometry Nodes SharpBool tree builder
    ├── operators.py              # Add, Slice, Remove, Select, Move, Convert, Helpers, Apply
    └── ui.py                     # Edit-tab N-panel and Active Boolean UIList
```

See [TUTORIAL.md](https://www.google.com/search?q=TUTORIAL.md) for usage guides and [AGENTS.md](AGENTS.md) for technical architecture and Blender 5.3 API constraints.
