# Face Corner Painter

![Face Corner Painter panel](images/main-image.png)

**Face Corner Painter** is a Blender 4.2+ add-on for painting face corners directly inside **Mesh Edit Mode**. The image above shows a 3D models colored only using face corner attributes, without any texture file.

---

## Features

### Coloring Mode
Select geometry in Edit Mode, then click a swatch or drag the scratchpad color wheel to pick a color, done!
The behavior changes based on what is selected:
- **Face**: paints the whole face, flat and sharp.
- **Vertex**: paints only the corners touching selected vertices, so colors blend smoothly into gradients.
- **Edge**: select exactly two adjacent edges within one face to paint that single face corner precisely. Select a fan of edges around a vertex to paint every corner around it at once.

The face corner attribute will be created automatically the first time you paint.

| Vertex | Edge | Face |
|---|---|---|
| ![Vertex select mode](images/coloring-vertex.png) | ![Edge select mode](images/coloring-edge.png) | ![Face select mode](images/coloring-face.png) |

### Edit Palette Mode
Click a swatch to select it without touching your mesh, so you can safely use the Add / Delete / `<` / `>` buttons to build and reorder your palette.

### Generate Gradient
Select two boundary edge rails on either side of a quad-strip region and click **Generate Gradient**. It walks the quad strip between the two rails and interpolates the existing corner colors just outside each rail across every row, producing a smooth blended fill without hand-painting each face.

![Generate Gradient between two edge rails](images/adding-gradient.png)

### Find & Replace
Scans every corner in the active Color Attribute layer individually so it works correctly even on faces with multiple colors. Each color field has its own sampler, and a swap button flips Find and Replace:
- With two adjacent edges selected, the sampler grabs that exact corner's color.
- Otherwise it cycles through only the distinct colors present on the active face or vertex, one click at a time.

### Utilities
- **Create Paint Material**: Automatically builds a simple node material so your Color Attribute is visible in the viewport.
- **Select Same**: Automatically selects all single-color faces with the same color as the current active face.
- **Select Connected**: Automatically selects all connected faces within the same flood-filled color region.
- **Open Manual** — a short in-Blender quick-reference popup.

---

## Known limitation
The 5 buttons above the palette grid are greyed out. The reason is Blender's built-in palette Add/Delete/Move/Sort buttons only enable themselves when a Paint Mode tool (Vertex Paint, Texture Paint, etc.) owns the active palette. Since this add-on paints from Edit Mode, that condition is never true, and Blender has no way to turn them on or hide them. Use the **Add / Delete / `<` / `>`** row below the palette grid instead; it does the same job without that restriction.

---

## Installation

1. Download the packaged `.zip` from the [Releases](../../releases) page (don't unzip it).
2. In Blender: **Edit > Preferences > Get Extensions**.
3. Click the dropdown in the top-right corner of the Preferences window and choose **Install from Disk**.
4. Select the `.zip` file.

Or install directly from [extensions.blender.org](https://extensions.blender.org/add-ons/face-corner-painter) once published there.

---

## License

GNU General Public License v3.0 or later (GPL-3.0-or-later) — see [LICENSE](LICENSE).
