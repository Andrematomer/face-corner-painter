# Face Corner Painter

![Face Corner Painter panel](images/demonstration.gif)

**Face Corner Painter** is a Blender 4.2+ add-on for painting face corners directly inside **Mesh Edit Mode** and **Object Mode** eliminating the tediousness of constant back-and-forth mode-switching between Mesh Edit Mode and Vertex Paint Mode.

---

## Features

### Coloring Mode & Object Mode Painting
Select geometry in **Edit Mode**, then click a swatch or tweak the scratchpad color wheel/picker to apply color immediately. The behavior adapts to your selection mode:
- **Face**: Paints entire faces with solid, sharp color.
- **Vertex**: Paints only the corners meeting at selected vertices to create smooth gradients.
- **Edge**: Select 2 adjacent edges within a face to paint that single exact corner. Select an edge fan around a vertex to paint all corners around it at once.
- **Object Mode**: Clicking a swatch or assigning a color prompts a confirmation popup (identical to pressing `X` in Blender) to safely flood-color the entire mesh.

The active Color Attribute layer is created automatically the first time you paint.

| Vertex | Edge | Face |
|---|---|---|
| ![Vertex select mode](images/coloring-vertex.png) | ![Edge select mode](images/coloring-edge.png) | ![Face select mode](images/coloring-face.png) |

---

### Edit Palette Mode
Click swatches without modifying mesh colors. Use the **Add / Delete / `◄` / `►`** buttons beneath the palette grid to create, remove, and reorder swatches safely.

---

### Randomize Colors
Add subtle or stylized color variations across your mesh. Clicking **Randomize** opens the **Adjust Last Operation** panel (`F9` in the bottom-left corner) with controls for:
- **Domains**:
  - **Per Face**: Randomizes uniform color per face, keeping faces flat with sharp boundaries.
  - **Per Vertex**: Randomizes per vertex, blending smoothly into adjacent faces.
  - **Per Face Corner**: Randomizes each face corner independently, producing gradients inside each face.
  - **Per Vertex (Face Bound)**: Blends smoothly across vertices within the selection, while keeping the outer boundary completely sharp against unselected geometry.
- **HSV Controls**: Tweak **Hue**, **Saturation**, and **Value / Brightness** (e.g., ±5% brightness jitter).
- **RGB Jitter**: Apply direct RGB channel variations.
- **Seed**: Cycle through distinct random variations deterministically.

<p align="center">
  <img src="images/randomize.png" height="280" />
  <img src="images/demonstration2.gif" height="280" />
</p>

---

### Selection Utilities (With Threshold & Bleed)
Select geometry based on existing color attributes, even after randomizing colors:
- **Select Same**: Selects all faces mesh-wide matching any of the currently selected faces' colors.
- **Select Connected**: Flood-selects connected regions starting from multiple selected faces and distinct color islands simultaneously.
- **Threshold / Tolerance**: Adjust the **Threshold** slider in the bottom-left **Adjust Last Operation** panel (`F9`) to intentionally bleed the selection across similar shades and randomized variations.

---

### Generate Gradient
Select two parallel boundary edge rails across a quad-strip region and click **Generate Gradient**. It traverses the quad strip row-by-row and smoothly interpolates the corner colors from outside each rail across the strip.

![Generate Gradient between two edge rails](images/gradient.png)

---

### Find & Replace
Scans every face corner in the active Color Attribute layer individually:
- **Bit-Perfect Eyedropper**: 
  - With 2 adjacent edges selected, samples that exact corner's color.
  - With a vertex selected, cycles through distinct corner colors meeting at that vertex.
  - With a face selected, cycles through all distinct colors present on the active face.
- **Swap Button**: Instantly flips Find Color and Replace Color.
- **Replace Color**: Replaces all matching corner colors across the mesh in Edit Mode or Object Mode.

---

### Utilities & Material Setup
- **Create Paint Material**: Generates a standard Principled BSDF material configured with a Color Attribute node so your colors are immediately visible in Material Preview and Rendered viewport modes.
- **Open Manual**: An interactive in-Blender quick-reference card window.

---

## Known Limitation
The default Blender buttons directly above the palette grid are greyed out by Blender when working outside native Paint Modes (such as Vertex Paint or Texture Paint). Use the dedicated **Add / Delete / `◄` / `►`** buttons located below the palette grid instead.

---

## Installation

1. Download the packaged `.zip` from the [Releases](../../releases) page (do not unzip it).
2. In Blender, navigate to **Edit > Preferences > Get Extensions**.
3. Click the dropdown in the top-right corner of the Preferences window and choose **Install from Disk...**
4. Select the downloaded `.zip` file.

Or install directly from [extensions.blender.org](https://extensions.blender.org/) once published.

---

## License

GNU General Public License v3.0 or later (GPL-3.0-or-later) — see [LICENSE](LICENSE).