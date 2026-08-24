# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Vinsensius Andre Wijaya

import bpy
import bmesh
from mathutils import Vector

# -----------------------------------------------------------------------------
# Runtime State Tracker (Tracks selected swatch to trigger auto-paint)
# -----------------------------------------------------------------------------
class PaletteStateTracker:
    last_color = None
    last_palette = None


class SampleCycleTracker:
    """Tracks Sample Color's cycle-through-distinct-colors state, kept
    separately per target ('FIND' / 'REPLACE'). Resets to the first distinct
    color whenever the selection or active element changes."""
    state = {}


# -----------------------------------------------------------------------------
# Color Comparer Utilities
# -----------------------------------------------------------------------------
def colors_match(col1, col2, tolerance=0.01):
    return (abs(col1[0] - col2[0]) < tolerance and
            abs(col1[1] - col2[1]) < tolerance and
            abs(col1[2] - col2[2]) < tolerance)


def is_face_flat_colored(face, color_layer, tolerance=0.01):
    """Returns True if all face loops (corners) have the exact same color (no gradient)"""
    if not face.loops:
        return True
    first_color = tuple(face.loops[0][color_layer][:3])
    for loop in face.loops[1:]:
        if not colors_match(first_color, tuple(loop[color_layer][:3]), tolerance):
            return False
    return True


def get_color_layer(bm, mesh, target_name):
    """Look up the BMesh loop color layer that matches the mesh's active
    Color Attribute. Returns None if the attribute doesn't exist yet."""
    if target_name not in mesh.color_attributes:
        return None
    attr = mesh.color_attributes[target_name]
    if attr.data_type == 'BYTE_COLOR':
        return bm.loops.layers.color.get(target_name)
    else:
        return bm.loops.layers.float_color.get(target_name)


# -----------------------------------------------------------------------------
# Paint Engine Helper
# -----------------------------------------------------------------------------
def apply_color_to_selection(context, rgb):
    """Paints the current selection in Edit Mesh mode without modifying selection state."""
    if not context or context.mode != 'EDIT_MESH':
        return
    obj = context.active_object
    if not obj or obj.type != 'MESH':
        return

    mesh = obj.data
    settings = context.scene.face_corner_painter_settings
    target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"

    bm = bmesh.from_edit_mesh(mesh)
    color_layer = get_color_layer(bm, mesh, target_name)
    if not color_layer:
        color_layer = bm.loops.layers.color.new(target_name)
        bm.loops.layers.color.active = color_layer

    rgba = (rgb[0], rgb[1], rgb[2], 1.0)
    select_mode = context.tool_settings.mesh_select_mode
    select_vertices = select_mode[0]
    select_edges = select_mode[1]

    painted = False
    if select_vertices:
        for face in bm.faces:
            for loop in face.loops:
                if loop.vert.select:
                    loop[color_layer] = rgba
                    painted = True
    elif select_edges:
        for face in bm.faces:
            for loop in face.loops:
                if loop.edge.select and loop.link_loop_prev.edge.select:
                    loop[color_layer] = rgba
                    painted = True
    else:
        for face in bm.faces:
            if face.select:
                for loop in face.loops:
                    loop[color_layer] = rgba
                painted = True

    if painted:
        bmesh.update_edit_mesh(mesh)


def update_scratchpad_color(self, context):
    """Callback triggered whenever the scratchpad color wheel/slider is changed."""
    if self.palette_mode == 'COLOR' and context and context.mode == 'EDIT_MESH':
        bpy.ops.mesh.assign_vcol_from_palette(color=self.paint_color)


def update_palette_mode(self, context):
    """When switching to Coloring mode, deselect active swatch so it can be clicked to paint."""
    if self.palette_mode == 'COLOR':
        pal = self.active_palette
        if pal:
            pal.colors.active = None
        PaletteStateTracker.last_color = None
        PaletteStateTracker.last_palette = None


# -----------------------------------------------------------------------------
# Deferred Paint Timer (Safely calls edit operator outside read-only UI draw)
# -----------------------------------------------------------------------------
def trigger_paint_deferred():
    context = bpy.context
    if (context.mode == 'EDIT_MESH' and
        context.active_object and
        context.active_object.type == 'MESH'):

        settings = context.scene.face_corner_painter_settings
        if settings.palette_mode != 'COLOR':
            return None

        pal = settings.active_palette
        if pal and pal.colors.active:
            rgb = pal.colors.active.color
            bpy.ops.mesh.assign_vcol_from_palette(color=(rgb[0], rgb[1], rgb[2], 1.0))

        # Clear selection on the palette to allow clicking the exact same swatch again
        if pal:
            pal.colors.active = None
            PaletteStateTracker.last_color = None
            PaletteStateTracker.last_palette = None

    return None


# -----------------------------------------------------------------------------
# Database-Safe Material & Color Attribute Builder
# -----------------------------------------------------------------------------
def setup_paint_material_safe(obj, target_layer_name):
    mesh = obj.data
    settings = bpy.context.scene.face_corner_painter_settings

    current_mode = obj.mode
    if current_mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')

    target_name = target_layer_name if target_layer_name else "Color"
    if target_name not in mesh.color_attributes:
        attr = mesh.color_attributes.new(name=target_name, type='BYTE_COLOR', domain='CORNER')
        mesh.color_attributes.active = attr
    else:
        mesh.color_attributes.active = mesh.color_attributes[target_name]

    mat_name = "Palette_Material"
    mat = bpy.data.materials.get(mat_name)
    if not mat:
        mat = bpy.data.materials.new(name=mat_name)

    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    node_out = nodes.new(type='ShaderNodeOutputMaterial')
    node_out.location = (300, 0)

    node_principled = nodes.new(type='ShaderNodeBsdfPrincipled')
    node_principled.location = (0, 0)

    try:
        node_vcol = nodes.new(type='ShaderNodeAttribute')
    except RuntimeError:
        node_vcol = nodes.new(type='ShaderNodeColorAttribute')

    node_vcol.location = (-300, 0)
    node_vcol.attribute_name = target_name

    links.new(node_vcol.outputs['Color'], node_principled.inputs['Base Color'])
    links.new(node_principled.outputs['BSDF'], node_out.inputs['Surface'])

    if not obj.data.materials:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat

    settings.paint_material = mat
    settings.active_attribute_name = target_name

    if current_mode != 'OBJECT':
        bpy.ops.object.mode_set(mode=current_mode)


# -----------------------------------------------------------------------------
# Operator: Apply Active Swatch or Given Color to Selected Elements
# -----------------------------------------------------------------------------
class MESH_OT_assign_vcol_from_palette(bpy.types.Operator):
    bl_idname = "mesh.assign_vcol_from_palette"
    bl_label = "Assign Color"
    bl_description = "Apply color to selected mesh elements"
    bl_options = {'REGISTER', 'UNDO'}

    color: bpy.props.FloatVectorProperty(
        name="Color",
        subtype='COLOR',
        size=4,
        default=(0.5, 0.5, 0.5, 1.0)
    )

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and
                context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        apply_color_to_selection(context, self.color[:3])
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Create New Color Palette
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_new_palette(bpy.types.Operator):
    bl_idname = "face_corner_paint.new_palette"
    bl_label = "New Palette"
    bl_description = "Create a new color palette and set it as active"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        pal = bpy.data.palettes.new(name="Palette")
        settings.active_palette = pal
        self.report({'INFO'}, f"Created and selected new palette: {pal.name}")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Setup Material
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_setup_material(bpy.types.Operator):
    bl_idname = "face_corner_paint.setup_material"
    bl_label = "Create Paint Material"
    bl_description = "Safely build the active Color Attribute layer and configure node connections"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        obj = context.active_object
        settings = context.scene.face_corner_painter_settings

        target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
        setup_paint_material_safe(obj, target_name)

        self.report({'INFO'}, "Successfully configured Paint Material & Color Layer.")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Bit-Perfect Color Sampler
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_sample_color(bpy.types.Operator):
    bl_idname = "face_corner_paint.sample_color"
    bl_label = "Sample Color"
    bl_description = (
        "Sample a corner's color based on current selection mode:\n"
        "• Vertex: Cycles distinct corner colors around the selected vertex\n"
        "• Edge: Samples exact corner from 2 adjacent edges on a face\n"
        "• Face: Cycles distinct colors across the active face"
    )
    bl_options = {'REGISTER', 'UNDO'}

    target: bpy.props.StringProperty(description="Target variable to copy into: FIND or REPLACE")

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        color = (0.5, 0.5, 0.5)
        cycle_info = ""

        obj = context.active_object
        if obj and obj.type == 'MESH':
            mesh = obj.data
            in_edit = (context.mode == 'EDIT_MESH')
            bm = bmesh.from_edit_mesh(mesh) if in_edit else bmesh.new()
            if not in_edit:
                bm.from_mesh(mesh)

            target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
            color_layer = get_color_layer(bm, mesh, target_name)

            if not color_layer:
                self.report({'WARNING'}, f"Color Attribute layer '{target_name}' not found.")
                if not in_edit:
                    bm.free()
                return {'CANCELLED'}

            distinct = []
            cycle_key = None
            is_exact_edge = False

            if in_edit:
                select_mode = context.tool_settings.mesh_select_mode
                select_vertices = select_mode[0]
                select_edges = select_mode[1]

                if select_vertices:
                    sel_verts = [v for v in bm.verts if v.select]
                    if not sel_verts:
                        self.report({'WARNING'}, "No selected vertex found to sample.")
                        return {'CANCELLED'}

                    # If multiple vertices are selected, prioritize active vert in history if selected
                    active_vert = None
                    if (hasattr(bm, "select_history") and
                            isinstance(bm.select_history.active, bmesh.types.BMVert) and
                            bm.select_history.active.select):
                        active_vert = bm.select_history.active
                    elif len(sel_verts) == 1:
                        active_vert = sel_verts[0]

                    target_verts = [active_vert] if active_vert else sel_verts
                    target_loops = [loop for v in target_verts for loop in v.link_loops]

                    for loop in target_loops:
                        c = tuple(loop[color_layer][:3])
                        if not any(colors_match(c, existing) for existing in distinct):
                            distinct.append(c)

                    if not distinct:
                        self.report({'WARNING'}, "No face corners found attached to selected vertex.")
                        return {'CANCELLED'}

                    cycle_key = ("VERT", tuple(sorted(v.index for v in target_verts)))

                elif select_edges:
                    # Find loop(s) where both adjacent edges on the face are selected
                    matching_loops = [
                        loop for f in bm.faces for loop in f.loops
                        if loop.edge.select and loop.link_loop_prev.edge.select
                    ]

                    if matching_loops:
                        is_exact_edge = True
                        for loop in matching_loops:
                            c = tuple(loop[color_layer][:3])
                            if not any(colors_match(c, existing) for existing in distinct):
                                distinct.append(c)
                        cycle_key = ("EDGE_CORNER", tuple(sorted(e.index for e in bm.edges if e.select)))
                    else:
                        # Fallback: check if edges are selected and cycle their attached loops
                        sel_edges = [e for e in bm.edges if e.select]
                        if not sel_edges:
                            self.report({'WARNING'}, "No selected edge found to sample.")
                            return {'CANCELLED'}
                        edge_loops = [loop for e in sel_edges for loop in e.link_loops]
                        for loop in edge_loops:
                            c = tuple(loop[color_layer][:3])
                            if not any(colors_match(c, existing) for existing in distinct):
                                distinct.append(c)
                        if not distinct:
                            self.report({'WARNING'}, "Please select 2 adjacent edges on a face to sample a corner.")
                            return {'CANCELLED'}
                        cycle_key = ("EDGE_LOOP", tuple(sorted(e.index for e in sel_edges)))

                else:  # Face selection mode
                    active_face = bm.faces.active if (bm.faces.active and bm.faces.active.select) else None
                    if not active_face:
                        for f in bm.faces:
                            if f.select:
                                active_face = f
                                break
                    if active_face and active_face.loops:
                        for loop in active_face.loops:
                            c = tuple(loop[color_layer][:3])
                            if not any(colors_match(c, existing) for existing in distinct):
                                distinct.append(c)
                        cycle_key = ("FACE", active_face.index)
                    else:
                        self.report({'WARNING'}, "No selected face found to sample.")
                        return {'CANCELLED'}

            else:
                # Object Mode fallback
                active_face = bm.faces.active or (bm.faces[0] if len(bm.faces) > 0 else None)
                if active_face and active_face.loops:
                    for loop in active_face.loops:
                        c = tuple(loop[color_layer][:3])
                        if not any(colors_match(c, existing) for existing in distinct):
                            distinct.append(c)
                    cycle_key = ("FACE_OBJ", active_face.index)
                else:
                    self.report({'WARNING'}, "No mesh geometry found to sample.")
                    bm.free()
                    return {'CANCELLED'}

            if not in_edit:
                bm.free()

            if not distinct:
                self.report({'WARNING'}, "No colors found to sample.")
                return {'CANCELLED'}

            # Cycle management per target
            cycle = SampleCycleTracker.state.setdefault(
                self.target, {"key": None, "cycle_index": -1}
            )
            if cycle.get("key") != cycle_key:
                cycle["key"] = cycle_key
                cycle["cycle_index"] = 0
            else:
                cycle["cycle_index"] = (cycle["cycle_index"] + 1) % len(distinct)

            color = distinct[cycle["cycle_index"]]
            if len(distinct) == 1 and is_exact_edge:
                cycle_info = " (exact corner via edge selection)"
            else:
                cycle_info = f" ({cycle['cycle_index'] + 1}/{len(distinct)} distinct)"

        if self.target == "FIND":
            settings.find_color = (color[0], color[1], color[2], 1.0)
        elif self.target == "REPLACE":
            settings.replace_color = (color[0], color[1], color[2], 1.0)

        self.report({'INFO'}, f"Sampled{cycle_info}: ({color[0]:.3f}, {color[1]:.3f}, {color[2]:.3f})")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Swap Find & Replace Colors
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_swap_colors(bpy.types.Operator):
    bl_idname = "face_corner_paint.swap_colors"
    bl_label = "Swap Colors"
    bl_description = "Swap Find Color and Replace Color"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        temp = tuple(settings.find_color)
        settings.find_color = tuple(settings.replace_color)
        settings.replace_color = temp
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Swap Primary & Secondary Scratchpad Colors
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_swap_scratchpad_colors(bpy.types.Operator):
    bl_idname = "face_corner_paint.swap_scratchpad_colors"
    bl_label = "Swap Scratchpad Colors"
    bl_description = "Swap Primary Color and Secondary Color"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        temp = tuple(settings.paint_color)
        settings.paint_color = tuple(settings.secondary_color)
        settings.secondary_color = temp
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operator: Find & Replace Color
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_find_replace(bpy.types.Operator):
    bl_idname = "face_corner_paint.find_replace"
    bl_label = "Replace Color"
    bl_description = "Find and replace all instances of a color in the active Color Attribute layer"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = context.scene.face_corner_painter_settings

        in_edit = (context.mode == 'EDIT_MESH')
        find_rgb = settings.find_color[:3]
        replace_rgb = settings.replace_color[:3]
        replace_rgba = (replace_rgb[0], replace_rgb[1], replace_rgb[2], 1.0)

        target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"

        if target_name not in mesh.color_attributes:
            self.report({'WARNING'}, f"Color Attribute layer '{target_name}' not found.")
            return {'CANCELLED'}

        replaced_count = 0

        if in_edit:
            bm = bmesh.from_edit_mesh(mesh)
            color_layer = get_color_layer(bm, mesh, target_name)

            if color_layer:
                for face in bm.faces:
                    for loop in face.loops:
                        l_color = tuple(loop[color_layer][:3])
                        if colors_match(find_rgb, l_color):
                            loop[color_layer] = replace_rgba
                            replaced_count += 1
                bmesh.update_edit_mesh(mesh)
        else:
            attr = mesh.color_attributes[target_name]
            for data in attr.data:
                l_color = tuple(data.color[:3])
                if colors_match(find_rgb, l_color):
                    data.color = replace_rgba
                    replaced_count += 1
            mesh.update_tag()

        self.report({'INFO'}, f"Replaced {replaced_count} corner color(s).")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operators: Custom Palette Swatch Management
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_color_add(bpy.types.Operator):
    bl_idname = "face_corner_paint.color_add"
    bl_label = "Add Swatch"
    bl_description = "Add a new color swatch to the active palette (seeded from the scratchpad color)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.scene.face_corner_painter_settings
        return settings.active_palette is not None

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        new_color = pal.colors.new()
        new_color.color = settings.paint_color[:3]
        pal.colors.active = new_color
        return {'FINISHED'}


class FACE_CORNER_PAINT_OT_color_delete(bpy.types.Operator):
    bl_idname = "face_corner_paint.color_delete"
    bl_label = "Delete Swatch"
    bl_description = "Delete the active color swatch from the palette"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        return pal is not None and pal.colors.active is not None

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        active = pal.colors.active
        if active:
            pal.colors.remove(active)
        return {'FINISHED'}


def _reorder_palette(pal, from_index, to_index):
    colors = [tuple(c.color) for c in pal.colors]
    if not (0 <= from_index < len(colors)) or not (0 <= to_index < len(colors)):
        return None
    colors[from_index], colors[to_index] = colors[to_index], colors[from_index]

    for c in list(pal.colors):
        pal.colors.remove(c)

    new_active = None
    for i, col in enumerate(colors):
        new_c = pal.colors.new()
        new_c.color = col
        if i == to_index:
            new_active = new_c
    return new_active


class FACE_CORNER_PAINT_OT_move_left(bpy.types.Operator):
    bl_idname = "face_corner_paint.move_left"
    bl_label = "Move Swatch Left"
    bl_description = "Move the active swatch one position earlier in the palette"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        return pal is not None and pal.colors.active is not None

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        colors = list(pal.colors)
        active = pal.colors.active
        idx = colors.index(active)
        if idx == 0:
            return {'CANCELLED'}
        new_active = _reorder_palette(pal, idx, idx - 1)
        if new_active:
            pal.colors.active = new_active
        return {'FINISHED'}


class FACE_CORNER_PAINT_OT_move_right(bpy.types.Operator):
    bl_idname = "face_corner_paint.move_right"
    bl_label = "Move Swatch Right"
    bl_description = "Move the active swatch one position later in the palette"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        return pal is not None and pal.colors.active is not None

    def execute(self, context):
        settings = context.scene.face_corner_painter_settings
        pal = settings.active_palette
        colors = list(pal.colors)
        active = pal.colors.active
        idx = colors.index(active)
        if idx >= len(colors) - 1:
            return {'CANCELLED'}
        new_active = _reorder_palette(pal, idx, idx + 1)
        if new_active:
            pal.colors.active = new_active
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Operators: Selection Utilities (Clean selection without neighbor bleed)
# -----------------------------------------------------------------------------
class MESH_OT_select_same_color(bpy.types.Operator):
    bl_idname = "mesh.select_same_color"
    bl_label = "Select Same Color"
    bl_description = "Select all flat-colored faces matching the active face's color"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and
                context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = context.scene.face_corner_painter_settings
        bm = bmesh.from_edit_mesh(mesh)

        target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
        color_layer = get_color_layer(bm, mesh, target_name)
        if not color_layer:
            self.report({'WARNING'}, f"Color Attribute layer '{target_name}' not found.")
            return {'CANCELLED'}

        active_face = bm.faces.active
        if not active_face or not is_face_flat_colored(active_face, color_layer):
            self.report({'WARNING'}, "Active face isn't flat-colored, nothing to match.")
            return {'CANCELLED'}

        target_color = tuple(active_face.loops[0][color_layer][:3])

        for v in bm.verts:
            v.select = False
        for e in bm.edges:
            e.select = False
        for f in bm.faces:
            f.select = False

        count = 0
        for face in bm.faces:
            if is_face_flat_colored(face, color_layer):
                face_col = tuple(face.loops[0][color_layer][:3])
                if colors_match(target_color, face_col):
                    face.select = True
                    for v in face.verts:
                        v.select = True
                    for e in face.edges:
                        e.select = True
                    count += 1

        bmesh.update_edit_mesh(mesh)
        self.report({'INFO'}, f"Selected {count} matching face(s).")
        return {'FINISHED'}


class MESH_OT_select_connected_color(bpy.types.Operator):
    bl_idname = "mesh.select_connected_color"
    bl_label = "Select Connected Color"
    bl_description = "Flood-select connected flat-colored faces matching the active face's color"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and
                context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = context.scene.face_corner_painter_settings
        bm = bmesh.from_edit_mesh(mesh)

        target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
        color_layer = get_color_layer(bm, mesh, target_name)
        if not color_layer:
            self.report({'WARNING'}, f"Color Attribute layer '{target_name}' not found.")
            return {'CANCELLED'}

        active_face = bm.faces.active
        if not active_face or not is_face_flat_colored(active_face, color_layer):
            self.report({'WARNING'}, "Active face isn't flat-colored, nothing to match.")
            return {'CANCELLED'}

        target_color = tuple(active_face.loops[0][color_layer][:3])

        for v in bm.verts:
            v.select = False
        for e in bm.edges:
            e.select = False
        for f in bm.faces:
            f.select = False

        visited = set()
        stack = [active_face]
        count = 0
        while stack:
            face = stack.pop()
            if face.index in visited:
                continue
            visited.add(face.index)
            if not is_face_flat_colored(face, color_layer):
                continue
            face_col = tuple(face.loops[0][color_layer][:3])
            if not colors_match(target_color, face_col):
                continue

            face.select = True
            for v in face.verts:
                v.select = True
            for e in face.edges:
                e.select = True
            count += 1

            for edge in face.edges:
                for linked in edge.link_faces:
                    if linked.index not in visited:
                        stack.append(linked)

        bmesh.update_edit_mesh(mesh)
        self.report({'INFO'}, f"Selected {count} connected face(s).")
        return {'FINISHED'}


# -----------------------------------------------------------------------------
# Gradient Generator (Edge-Rail Quad Strip Interpolation)
# -----------------------------------------------------------------------------
def show_popup_message(message, title="Invalid Selection", icon="ERROR"):
    def draw(self, context):
        for line in message.split("\n"):
            self.layout.label(text=line)
    bpy.context.window_manager.popup_menu(draw, title=title, icon=icon)


def get_active_color_layer_gradient(bm, mesh, settings):
    target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
    layer = get_color_layer(bm, mesh, target_name)
    if layer:
        return layer

    if hasattr(mesh, "color_attributes") and mesh.color_attributes.active_color:
        name = mesh.color_attributes.active_color.name
        if hasattr(bm.loops.layers, "float_color") and name in bm.loops.layers.float_color:
            return bm.loops.layers.float_color[name]
        if hasattr(bm.loops.layers, "color") and name in bm.loops.layers.color:
            return bm.loops.layers.color[name]

    if hasattr(bm.loops.layers, "float_color") and bm.loops.layers.float_color.active:
        return bm.loops.layers.float_color.active
    if hasattr(bm.loops.layers, "color") and bm.loops.layers.color.active:
        return bm.loops.layers.color.active

    return None


def lerp_color(c1, c2, t):
    t = max(0.0, min(1.0, t))
    r = c1[0] * (1.0 - t) + c2[0] * t
    g = c1[1] * (1.0 - t) + c2[1] * t
    b = c1[2] * (1.0 - t) + c2[2] * t
    a = c1[3] * (1.0 - t) + c2[3] * t if len(c1) > 3 and len(c2) > 3 else 1.0
    return Vector((r, g, b, a))


def get_connected_edge_components(selected_edges):
    edge_set = set(selected_edges)
    components = []

    while edge_set:
        start_edge = edge_set.pop()
        component = [start_edge]
        queue = [start_edge]
        visited = {start_edge}

        while queue:
            curr = queue.pop(0)
            for v in curr.verts:
                for linked in v.link_edges:
                    if linked in edge_set and linked not in visited:
                        visited.add(linked)
                        edge_set.remove(linked)
                        queue.append(linked)
                        component.append(linked)
        components.append(component)

    return components


def order_edge_chain(edge_list):
    vert_to_edges = {}
    for e in edge_list:
        for v in e.verts:
            vert_to_edges.setdefault(v, []).append(e)

    endpoints = [v for v, edges in vert_to_edges.items() if len(edges) == 1]
    branching = [v for v, edges in vert_to_edges.items() if len(edges) > 2]

    if branching:
        raise ValueError("Selected edge rails must not contain forks or branching.")

    if len(endpoints) == 2:
        curr_v = endpoints[0]
        ordered_verts = [curr_v]
        visited_edges = set()

        while len(visited_edges) < len(edge_list):
            next_edge = next(e for e in vert_to_edges[curr_v] if e not in visited_edges)
            visited_edges.add(next_edge)
            curr_v = next_edge.other_vert(curr_v)
            ordered_verts.append(curr_v)
        return ordered_verts

    elif len(endpoints) == 0:
        start_v = edge_list[0].verts[0]
        curr_v = start_v
        ordered_verts = [curr_v]
        visited_edges = set()

        while len(visited_edges) < len(edge_list):
            available = [e for e in vert_to_edges[curr_v] if e not in visited_edges]
            if not available:
                break
            next_edge = available[0]
            visited_edges.add(next_edge)
            curr_v = next_edge.other_vert(curr_v)
            if curr_v != start_v:
                ordered_verts.append(curr_v)
        return ordered_verts
    else:
        raise ValueError("Invalid edge selection: Each rail must be an open chain or a closed loop.")


def find_quad_strip_grid(chain_a_verts, chain_b_verts):
    num_rows = len(chain_a_verts) - 1
    shared_e0 = next((e for e in chain_a_verts[0].link_edges if chain_a_verts[1] in e.verts), None)
    if not shared_e0:
        return None, None, None

    for start_face in shared_e0.link_faces:
        if len(start_face.verts) != 4:
            continue

        grid_cols = [chain_a_verts]
        grid_faces = []
        curr_col = chain_a_verts
        prev_faces = set()
        reached = False

        for _ in range(250):
            next_col = [None] * (num_rows + 1)
            col_faces = []
            valid_step = True

            for i in range(num_rows):
                u_i = curr_col[i]
                u_next = curr_col[i + 1]
                edge_i = next((e for e in u_i.link_edges if u_next in e.verts), None)
                if not edge_i:
                    valid_step = False
                    break

                candidates = [f for f in edge_i.link_faces if len(f.verts) == 4 and f not in prev_faces]
                if not candidates:
                    valid_step = False
                    break

                if i == 0:
                    chosen_face = start_face if len(grid_cols) == 1 else candidates[0]
                else:
                    transversal_edge = next((e for e in u_i.link_edges if next_col[i] in e.verts), None)
                    matched = [f for f in candidates if transversal_edge and transversal_edge in f.edges]
                    if not matched:
                        valid_step = False
                        break
                    chosen_face = matched[0]

                col_faces.append(chosen_face)

                other_verts = [v for v in chosen_face.verts if v not in (u_i, u_next)]
                w_i = next((v for v in other_verts if any(e in chosen_face.edges for e in v.link_edges if u_i in e.verts)), None)
                w_next = next((v for v in other_verts if v != w_i), None)

                if not w_i or not w_next:
                    valid_step = False
                    break

                if next_col[i] is None:
                    next_col[i] = w_i
                elif next_col[i] != w_i:
                    valid_step = False
                    break
                next_col[i + 1] = w_next

            if not valid_step:
                break

            grid_cols.append(next_col)
            grid_faces.append(col_faces)
            prev_faces.update(col_faces)

            if next_col == chain_b_verts:
                reached = True
                break
            elif next_col == list(reversed(chain_b_verts)):
                chain_b_verts = list(reversed(chain_b_verts))
                reached = True
                break

            curr_col = next_col

        if reached:
            return grid_cols, grid_faces, chain_b_verts

    return None, None, None


def get_loop_color_in_face(face, vert, color_layer):
    if face is None:
        return None
    for loop in face.loops:
        if loop.vert == vert:
            return loop[color_layer]
    return None


def execute_edge_rail_gradient(context):
    obj = context.active_object
    if not obj or obj.type != "MESH" or obj.mode != "EDIT":
        raise ValueError("Please select a Mesh object and enter Edit Mode.")

    settings = context.scene.face_corner_painter_settings
    bm = bmesh.from_edit_mesh(obj.data)

    color_layer = get_active_color_layer_gradient(bm, obj.data, settings)
    if color_layer is None:
        target_name = settings.active_attribute_name if settings.active_attribute_name else "Color"
        color_layer = bm.loops.layers.color.new(target_name)
        bm.loops.layers.color.active = color_layer

    selected_edges = [e for e in bm.edges if e.select]
    if not selected_edges:
        raise ValueError("No edges selected.\nPlease select 2 separate boundary edge rails.")

    components = get_connected_edge_components(selected_edges)
    if len(components) != 2:
        raise ValueError(
            f"Expected 2 separate edge rails, but found {len(components)}.\n"
            "Please select exactly 2 boundary edge rails."
        )

    chain_a = order_edge_chain(components[0])
    chain_b = order_edge_chain(components[1])

    if len(chain_a) != len(chain_b):
        raise ValueError(
            f"Selected rails have different lengths ({len(chain_a)-1} edges vs {len(chain_b)-1} edges).\n"
            "Both rails must contain the exact same number of edges."
        )

    d_direct = (chain_a[0].co - chain_b[0].co).length + (chain_a[-1].co - chain_b[-1].co).length
    d_flipped = (chain_a[0].co - chain_b[-1].co).length + (chain_a[-1].co - chain_b[0].co).length
    if d_flipped < d_direct:
        chain_b.reverse()

    grid_cols, grid_faces, chain_b = find_quad_strip_grid(chain_a, chain_b)
    if not grid_cols:
        raise ValueError(
            "Could not find a continuous quad strip connecting the 2 selected edge rails.\n"
            "Ensure the faces between the rails are all quads."
        )

    num_cols = len(grid_faces)
    num_rows = len(chain_a) - 1

    for row_idx in range(num_rows):
        u_top = grid_cols[0][row_idx]
        u_bot = grid_cols[0][row_idx + 1]
        edge_a = next((e for e in u_top.link_edges if u_bot in e.verts), None)
        patch_face_a = grid_faces[0][row_idx]
        out_face_a = next((f for f in edge_a.link_faces if f != patch_face_a), None) if edge_a else None

        c_left_top = get_loop_color_in_face(out_face_a, u_top, color_layer)
        c_left_bot = get_loop_color_in_face(out_face_a, u_bot, color_layer)

        if c_left_top is None:
            c_left_top = u_top.link_loops[0][color_layer] if u_top.link_loops else Vector((0, 0, 0, 1))
        if c_left_bot is None:
            c_left_bot = u_bot.link_loops[0][color_layer] if u_bot.link_loops else Vector((0, 0, 0, 1))

        v_top = grid_cols[-1][row_idx]
        v_bot = grid_cols[-1][row_idx + 1]
        edge_b = next((e for e in v_top.link_edges if v_bot in e.verts), None)
        patch_face_b = grid_faces[-1][row_idx]
        out_face_b = next((f for f in edge_b.link_faces if f != patch_face_b), None) if edge_b else None

        c_right_top = get_loop_color_in_face(out_face_b, v_top, color_layer)
        c_right_bot = get_loop_color_in_face(out_face_b, v_bot, color_layer)

        if c_right_top is None:
            c_right_top = v_top.link_loops[0][color_layer] if v_top.link_loops else Vector((0, 0, 0, 1))
        if c_right_bot is None:
            c_right_bot = v_bot.link_loops[0][color_layer] if v_bot.link_loops else Vector((0, 0, 0, 1))

        for col_idx in range(num_cols):
            face = grid_faces[col_idx][row_idx]

            v_TL = grid_cols[col_idx][row_idx]
            v_BL = grid_cols[col_idx][row_idx + 1]
            v_TR = grid_cols[col_idx + 1][row_idx]
            v_BR = grid_cols[col_idx + 1][row_idx + 1]

            t_L = col_idx / num_cols
            t_R = (col_idx + 1) / num_cols

            col_TL = lerp_color(c_left_top, c_right_top, t_L)
            col_BL = lerp_color(c_left_bot, c_right_bot, t_L)
            col_TR = lerp_color(c_left_top, c_right_top, t_R)
            col_BR = lerp_color(c_left_bot, c_right_bot, t_R)

            for loop in face.loops:
                if loop.vert == v_TL:
                    loop[color_layer] = col_TL
                elif loop.vert == v_BL:
                    loop[color_layer] = col_BL
                elif loop.vert == v_TR:
                    loop[color_layer] = col_TR
                elif loop.vert == v_BR:
                    loop[color_layer] = col_BR

    bmesh.update_edit_mesh(obj.data)
    obj.data.update()

    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()

    return num_cols, num_rows


class MESH_OT_blend_edge_rail_gradient(bpy.types.Operator):
    """Blend face-corner color attributes horizontally between two edge rails"""
    bl_idname = "mesh.blend_edge_rail_gradient"
    bl_label = "Generate Gradient"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return (context.mode == 'EDIT_MESH' and
                context.active_object and
                context.active_object.type == 'MESH')

    def execute(self, context):
        try:
            num_cols, num_rows = execute_edge_rail_gradient(context)
            self.report({"INFO"}, f"Gradient applied across {num_cols} columns x {num_rows} rows.")
            return {"FINISHED"}
        except ValueError as err:
            error_message = str(err)
            self.report({"WARNING"}, error_message.replace("\n", " "))
            show_popup_message(error_message, title="Invalid Selection", icon="ERROR")
            return {"CANCELLED"}
        except Exception as err:
            error_message = f"Unexpected Error:\n{err}"
            self.report({"WARNING"}, error_message.replace("\n", " "))
            show_popup_message(error_message, title="Error", icon="ERROR")
            return {"CANCELLED"}


# -----------------------------------------------------------------------------
# Operator: Manual Window (Card Layout)
# -----------------------------------------------------------------------------
class FACE_CORNER_PAINT_OT_show_help(bpy.types.Operator):
    bl_idname = "face_corner_paint.show_help"
    bl_label = "Face Corner Painter — Quick Guide"
    bl_description = "Show a quick guide for using this add-on"
    bl_options = {'REGISTER'}

    _DIALOG_WIDTH = 480

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=self._DIALOG_WIDTH)

    def draw(self, context):
        layout = self.layout
        sections = [
            ("Modes", 'COLOR', [
                "• Edit Palette: Click a swatch to select it (for Add / Delete / < / >).",
                "• Coloring: Click a swatch or tweak scratchpad to paint selection.",
            ]),
            ("Selection", 'RESTRICT_SELECT_OFF', [
                "• Vertex: Paints vertex corners to create smooth gradients.",
                "• Face: Paints entire faces with solid, sharp color.",
                "• Edge: Select 2 adjacent edges to paint that single exact corner.",
            ]),
            ("Generate Gradient", 'COLOR', [
                "• Select 2 parallel boundary edge rails across a quad strip.",
                "• Click 'Generate Gradient' to smoothly interpolate colors row-by-row.",
            ]),
            ("Sample Color", 'EYEDROPPER', [
                "• Vertex: Cycles distinct corner colors meeting at selected vertex.",
                "• Edge: Select 2 adjacent edges to sample that exact corner.",
                "• Face: Cycles distinct colors across the active face.",
            ]),
            ("Palette Swatch Buttons", 'INFO', [
                "• Use Add / Delete / ◄ / ► below the grid to manage your palette.",
                "  (Blender's default top buttons only activate in Vertex/Texture Paint mode).",
            ]),
        ]
        for title, icon, lines in sections:
            box = layout.box()
            box.label(text=title, icon=icon)
            col = box.column(align=True)
            for line in lines:
                col.label(text=line)


# -----------------------------------------------------------------------------
# Configuration Properties
# -----------------------------------------------------------------------------
class FaceCornerPainterSettings(bpy.types.PropertyGroup):
    active_palette: bpy.props.PointerProperty(
        type=bpy.types.Palette,
        name="Palette",
        description="Active color palette to work with"
    )
    active_attribute_name: bpy.props.StringProperty(
        name="Layer",
        description="Target Color Attribute layer to apply paint to",
        default="Color"
    )
    paint_color: bpy.props.FloatVectorProperty(
        name="Primary Color",
        subtype='COLOR_GAMMA',
        size=4,
        default=(0.5, 0.5, 0.5, 1.0),
        min=0.0, max=1.0,
        soft_min=0.0, soft_max=1.0,
        description="Primary color wheel for instant painting, hex entry, or palette creation",
        update=update_scratchpad_color
    )
    secondary_color: bpy.props.FloatVectorProperty(
        name="Secondary Color",
        subtype='COLOR_GAMMA',
        size=4,
        default=(1.0, 1.0, 1.0, 1.0),
        min=0.0, max=1.0,
        soft_min=0.0, soft_max=1.0,
        description="Secondary color for quick swapping and hex color storage"
    )
    find_color: bpy.props.FloatVectorProperty(
        name="Find Color",
        subtype='COLOR_GAMMA',
        size=4,
        default=(0.0, 0.0, 0.0, 1.0),
        min=0.0, max=1.0,
        soft_min=0.0, soft_max=1.0
    )
    replace_color: bpy.props.FloatVectorProperty(
        name="Replace Color",
        subtype='COLOR_GAMMA',
        size=4,
        default=(1.0, 1.0, 1.0, 1.0),
        min=0.0, max=1.0,
        soft_min=0.0, soft_max=1.0
    )
    paint_material: bpy.props.PointerProperty(
        type=bpy.types.Material,
        name="Paint Material"
    )
    palette_mode: bpy.props.EnumProperty(
        name="Mode",
        description="Coloring paints mesh selection immediately. Edit Palette lets you manage swatches without painting",
        items=[
            ('COLOR', "Coloring", "Click a swatch or change scratchpad to paint selection"),
            ('EDIT', "Edit Palette", "Click a swatch to select it for editing, without painting"),
        ],
        default='COLOR',
        update=update_palette_mode,
    )


# -----------------------------------------------------------------------------
# N-Panel UI Layout
# -----------------------------------------------------------------------------
class VIEW3D_PT_face_corner_painter_panel(bpy.types.Panel):
    bl_label = "Face Corner Painter"
    bl_idname = "VIEW3D_PT_face_corner_painter_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Face Corner"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        settings = scene.face_corner_painter_settings
        obj = context.active_object

        if not obj or obj.type != 'MESH':
            layout.label(text="Please select a Mesh", icon='INFO')
            return

        mesh = obj.data

        # --- 1. Color Attribute Selector ---
        split = layout.row().split(factor=0.4)
        split.label(text="Color Attribute:")
        split.prop_search(settings, "active_attribute_name", mesh, "color_attributes", text="")

        # --- 2. Swatches Grid (Palette Section) ---
        layout.separator()
        layout.label(text="Palette", icon='COLOR')

        row = layout.row(align=True)
        row.template_ID(settings, "active_palette", new="face_corner_paint.new_palette")

        if settings.active_palette:
            pal = settings.active_palette

            row_mode = layout.row(align=True)
            row_mode.prop(settings, "palette_mode", expand=True)

            layout.template_palette(settings, "active_palette", color=True)

            row_ctrl = layout.row(align=True)
            row_ctrl.operator("face_corner_paint.color_add", text="Add", icon='ADD')
            row_ctrl.operator("face_corner_paint.color_delete", text="Delete", icon='REMOVE')
            row_ctrl.operator("face_corner_paint.move_left", text="", icon='TRIA_LEFT')
            row_ctrl.operator("face_corner_paint.move_right", text="", icon='TRIA_RIGHT')

            if pal.colors.active:
                current_color = tuple(pal.colors.active.color)
                if (current_color != PaletteStateTracker.last_color or
                    pal.name != PaletteStateTracker.last_palette):
                    PaletteStateTracker.last_color = current_color
                    PaletteStateTracker.last_palette = pal.name

                    if settings.palette_mode == 'COLOR':
                        bpy.app.timers.register(trigger_paint_deferred, first_interval=0.01)

        # --- 3. Scratchpad & Hex Value Pickers ---
        layout.separator()
        layout.template_color_picker(settings, "paint_color", value_slider=True)

        row_colors = layout.row(align=True)
        row_colors.prop(settings, "paint_color", text="")
        row_colors.operator("face_corner_paint.swap_scratchpad_colors", text="", icon='ARROW_LEFTRIGHT')
        row_colors.prop(settings, "secondary_color", text="")

        # --- 4. Utilities Section ---
        layout.separator()
        layout.label(text="Utilities", icon='TOOL_SETTINGS')

        layout.operator("face_corner_paint.setup_material", text="Create Paint Material", icon='MATERIAL')
        layout.operator("mesh.blend_edge_rail_gradient", text="Generate Gradient", icon='COLOR')

        # Sub-box dedicated to Color Replacement
        box_rep = layout.box()
        row_fr = box_rep.row(align=True)
        row_fr.prop(settings, "find_color", text="")
        op_find_face = row_fr.operator("face_corner_paint.sample_color", text="", icon='EYEDROPPER')
        op_find_face.target = "FIND"

        row_fr.operator("face_corner_paint.swap_colors", text="", icon='ARROW_LEFTRIGHT')

        row_fr.prop(settings, "replace_color", text="")
        op_rep_face = row_fr.operator("face_corner_paint.sample_color", text="", icon='EYEDROPPER')
        op_rep_face.target = "REPLACE"

        box_rep.operator("face_corner_paint.find_replace", text="Replace Color", icon='FILE_REFRESH')

        if context.mode == 'EDIT_MESH':
            row_sel = layout.row(align=True)
            row_sel.operator("mesh.select_connected_color", text="Select Connected")
            row_sel.operator("mesh.select_same_color", text="Select Same")

        layout.operator("face_corner_paint.show_help", text="Open Manual", icon='INFO')


# -----------------------------------------------------------------------------
# Registration / Unregistration
# -----------------------------------------------------------------------------
classes = (
    MESH_OT_assign_vcol_from_palette,
    FACE_CORNER_PAINT_OT_new_palette,
    FACE_CORNER_PAINT_OT_setup_material,
    FACE_CORNER_PAINT_OT_sample_color,
    FACE_CORNER_PAINT_OT_swap_colors,
    FACE_CORNER_PAINT_OT_swap_scratchpad_colors,
    FACE_CORNER_PAINT_OT_find_replace,
    FACE_CORNER_PAINT_OT_color_add,
    FACE_CORNER_PAINT_OT_color_delete,
    FACE_CORNER_PAINT_OT_move_left,
    FACE_CORNER_PAINT_OT_move_right,
    MESH_OT_select_connected_color,
    MESH_OT_select_same_color,
    MESH_OT_blend_edge_rail_gradient,
    FACE_CORNER_PAINT_OT_show_help,
    FaceCornerPainterSettings,
    VIEW3D_PT_face_corner_painter_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.face_corner_painter_settings = bpy.props.PointerProperty(type=FaceCornerPainterSettings)


def unregister():
    if hasattr(bpy.types.Scene, "face_corner_painter_settings"):
        del bpy.types.Scene.face_corner_painter_settings

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    try:
        unregister()
    except Exception:
        pass
    register()