# Sharp Boolean v2.0.0 Tutorial

**Sharp Boolean** is a Blender 5.x (4.2+) hard-surface modeling extension that automatically marks newly created Boolean meeting edges as sharp (plus optional UV Seams, Bevel Weights, and Creases) without erasing any existing sharp edges on your mesh.

---

## 1. Installation

1. Open Blender 5.3.
2. Drag and drop `sharp_boolean_extension.zip` directly into the Blender window (or go to **Edit > Preferences > Get Extensions > Install from Disk** and pick `sharp_boolean_extension.zip`).
3. Make sure **Sharp Boolean** is enabled.
4. In the 3D Viewport, press **`N`** to open the Sidebar and open the **Edit** tab. You will see the **Sharp Boolean** panel.

---

## 2. Quick Start (30 Seconds)

1. Make sure your target mesh is **Shade Smooth** (Right-click > **Shade Smooth**) so sharp edges are immediately visible.
2. Select your **cutter mesh(es)** first, then **Shift-select your target mesh last** (so the target is active, highlighted in bright orange).
3. In **Sidebar (N) > Edit > Sharp Boolean**:
   - Leave **Mode** on **Live Sharp**.
   - Choose a **Solver** (`Exact`, `Float`, or `Manifold`).
   - Pick an **Operation** (`Union`, `Diff`, or `Intersect`).
   - Click **`+`**.
4. Your cutter switches to **Wire** display, gets **parented** to your target mesh (so moving the target moves the cutter with it), and the meeting seam becomes sharp in real time.

---

## 3. Panel Reference

### Mode (`Live Sharp | Standard`)
Controls which modifier type **`+`** and **`Live Slice`** create:
- **Live Sharp:** Creates a Geometry Nodes modifier that marks meeting edges in real time while you position the cutter.
- **Standard:** Creates Blender's native Boolean modifier. Meeting edges stay unmarked until you click **Apply Boolean & Mark Sharp** at the bottom.

### Solver (`Exact | Float | Manifold`)
Live-updates the currently selected Boolean modifier and sets the default for new ones:
- **Exact:** Best for overlapping or coplanar faces; uses Geometry Nodes' native `Intersecting Edges` output.
- **Float:** Fast solver (formerly Fast in Blender 4.x).
- **Manifold:** Fastest and cleanest on closed, watertight meshes.

### Boolean Operation (`Union | Diff | Intersect`)
Switches the currently selected Boolean modifier's operation immediately (works on both Live Sharp and Standard modifiers) and sets the operation used when you click **`+`**.

### Operand (`Object | Collection`)
- **Object:** Uses selected cutter mesh(es) with the active mesh as target. **`+`** stays grayed out if only 1 object is selected.
- **Collection:** Displays Blender's Collection dropdown picker so you can cut with an entire collection of meshes at once (for example, a collection of bolt-hole cylinders).

### Add (`+`), Remove (`-`), and `Live Slice`
- **`+` (Add):** Adds a new Boolean modifier using the current Mode, Solver, Operation, and Operand.
- **`-` (Remove):** Deletes the selected Boolean modifier, unparents single-object cutters (keeping world transform), and restores their viewport/render display if no other modifier uses them.
- **`Live Slice`:** Keeps a **Difference** cut on your target mesh and creates a duplicate (`<Target>_Slice`) with an **Intersect** cut sharing the same cutter(s). Great for panel lines and split housings.

### Active Boolean (Scrollable List)
Shows every Live Sharp and Standard Boolean modifier on the active mesh. Clicking a row selects that modifier in Blender's Modifier stack and syncs the N-panel controls to match it. Switching objects in the viewport also auto-syncs the panel.
- **Eyedropper icon (Select Cutter):** Jumps viewport selection straight to that modifier's cutter object(s) (and unhides them if hidden).
- **Refresh icon (Convert):** Swaps that modifier in-place between **Live Sharp** and **Standard** while preserving its cutter, operation, solver, and stack order.
- **Monitor icon (Viewport Toggle):** Turns realtime viewport display on or off.
- **Up / Down arrows:** Reorders the selected Boolean modifier up or down in the stack.

### Edge Flags (Live-Synced)
- **Mark Sharp:** Marks meeting edges as sharp (`sharp_edge = True`).
- **UV Seam:** Marks meeting edges as UV seams (`.uv_seam = True`).
- **Bevel Weight + Slider:** Writes `bevel_weight_edge` on meeting edges so a Bevel modifier can bevel only the cut seam.
- **Edge Crease + Slider:** Writes `crease_edge` for Subdivision Surface workflows.
- **Select Meeting Edges (Apply):** Leaves newly created meeting edges selected after clicking Apply so you can immediately tab into Edit Mode to inspect or tweak them.

### Cutter Options
- **Parent Cutter (ON by default):** Parents single-object cutters to the target (`Keep Transform`) so moving or rotating the target brings its cutters along. Intentionally skipped on Collection Booleans to protect shared hierarchies. Automatically unparents on `-` Remove or when applying with `After Apply = Keep`.
- **Cutter Display (`Wire | Bounds | Keep`):** Controls how cutters display in the viewport.
- **Hide Cutter in Render:** Disables cutter visibility in renders.
- **After Apply (`Keep | Hide | Delete`):** Controls what happens to cutters when you commit a Boolean. For safety, **Delete** is skipped on Collection Booleans so shared cutter collections are never wiped.

### Hard-Surface Helpers
- **`+ Bevel (Weight)`:** Enables `Bevel Weight` in Edge Flags and adds a Bevel modifier driven by `bevel_weight_edge` (`Width: 0.01`, `Segments: 2`, `Clamp Overlap: On`).
- **`+ Weighted Normal`:** Adds a Weighted Normal modifier with **Keep Sharp** enabled at the very bottom of the stack for clean curved-surface shading.

### Commit & Mark Meeting Edges (Bottom)
- **Apply Boolean & Mark Sharp:** Applies the selected Boolean modifier and bakes your Edge Flags onto only the newly created meeting edges (preserving all pre-existing sharp edges).
- **Apply All Booleans:** Commits every Boolean modifier on the active object in order.

---

## 4. Workflow Recipes

### Recipe A: Clean Curved-Surface Cut (Bevel + Weighted Normal)
1. Shade Smooth your base mesh.
2. Select cutter + target, set **Live Sharp / Diff / Manifold**, and click **`+`**.
3. Click **`+ Bevel (Weight)`**, then **`+ Weighted Normal`**.
4. Move or scale the cutter (use the **Eyedropper** icon in `Active Boolean` to grab it fast) and watch the beveled, sharp-shaded seam update live.

### Recipe B: Bolt Holes with a Collection Boolean
1. Put all your bolt-hole cylinders into a collection (for example, `Bolts_Cutters`). Make sure the target mesh is **not** inside that same collection.
2. Select only your target mesh.
3. Switch **Operand** to **Collection**, pick `Bolts_Cutters` in the dropdown, choose **Diff**, and click **`+`**.
4. When finished, click **Apply Boolean & Mark Sharp** with **After Apply = Hide**.

### Recipe C: Split a Housing with Live Slice
1. Position a plane or thin box cutter through your mesh.
2. Select cutter + target and click **`Live Slice`**.
3. Both the main mesh and `<Target>_Slice` now share the cutter live with sharp meeting seams.

---

## 5. Troubleshooting

- **Sharp edges are not visible in Object Mode:** Make sure the target mesh uses **Shade Smooth**. Sharp edges only visibly split shading across smooth-shaded faces (you can still see them as cyan lines in Edit Mode).
- **"Linked mesh data" warning on Apply:** If the object is an `Alt+D` linked duplicate, make its mesh data single-user first (**Object > Relations > Make Single User > Object & Data**).
- **"Target is inside collection" warning:** Move your target mesh out of the cutter collection so the Collection Boolean does not cut the mesh with itself.
- **No shading change with Float/Manifold on non-manifold geometry:** Switch the **Solver** bar to **Exact** for overlapping faces or open shells.
