"""Executed only by Blender inside the worker. Changes stay in memory."""
import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

GEOMETRY = {"MESH", "CURVE", "FONT", "SURFACE", "META", "VOLUME", "POINTCLOUD", "CURVES", "GREASEPENCIL"}
SIMULATIONS = {"CLOTH", "FLUID", "SOFT_BODY", "PARTICLE_SYSTEM", "MESH_CACHE", "MESH_SEQUENCE_CACHE", "DYNAMIC_PAINT"}


def inspect_scene(scene):
    render = scene.render
    missing = []
    for asset in [*bpy.data.images, *bpy.data.libraries, *bpy.data.cache_files]:
        if getattr(asset, "source", None) in {"GENERATED", "VIEWER"} or getattr(asset, "packed_file", None):
            continue
        if asset.filepath and not Path(bpy.path.abspath(asset.filepath, library=asset.library)).is_file():
            missing.append(asset.name)
    modifiers = [m for obj in scene.objects for m in obj.modifiers if m.show_render]
    warnings = []
    if missing:
        warnings.append("Check external assets: " + ", ".join(missing[:6]))
    if scene.rigidbody_world or any(m.type in SIMULATIONS for m in modifiers):
        warnings.append("Simulation detected. Include baked caches and check the first and last frames.")
    if any(m.type == "NODES" for m in modifiers):
        warnings.append("Geometry Nodes detected. Check external dependencies and simulation bakes.")
    if any(m.type == "NONE" or getattr(m, "error", "") for m in modifiers):
        warnings.append("Some modifiers need review in Blender.")
    if any(text.use_module for text in bpy.data.texts):
        warnings.append("Embedded startup scripts are disabled on this worker.")
    if not any(o.type in GEOMETRY and not o.hide_render for o in scene.objects):
        warnings.append("No direct renderable geometry found. Automatic framing may be unavailable.")
    width = render.resolution_x * render.resolution_percentage // 100
    height = render.resolution_y * render.resolution_percentage // 100
    return {
        "version": ".".join(map(str, bpy.data.version)), "camera": scene.camera.name if scene.camera else "",
        "engine": render.engine, "first": scene.frame_start, "last": scene.frame_end,
        "animation": bool(bpy.data.actions or scene.rigidbody_world or any(m.type in SIMULATIONS for m in modifiers)),
        "width": width, "height": height, "missing": len(missing), "warnings": warnings,
        "vertices": sum(len(o.data.vertices) for o in scene.objects if o.type == "MESH"),
    }


def add_camera(scene, start, end, orbit):
    rigged = any(o.type == "MESH" and not o.hide_render and o.find_armature() for o in scene.objects)
    low = Vector((math.inf,) * 3)
    high = -low
    for frame in sorted({start, (start + end) // 2, end}):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for instance in graph.object_instances:
            obj = instance.object
            if obj.hide_render or obj.type not in GEOMETRY or not instance.show_self:
                continue
            if rigged and not obj.find_armature():
                continue
            for corner in obj.bound_box:
                point = instance.matrix_world @ Vector(corner)
                for axis in range(3):
                    low[axis] = min(low[axis], point[axis])
                    high[axis] = max(high[axis], point[axis])
    radius = (high - low).length / 2
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("RV_NO_GEOMETRY")
    scene.frame_set(start)
    camera = bpy.data.objects.new("RenderVerse Camera", bpy.data.cameras.new("RenderVerse Lens"))
    pivot = bpy.data.objects.new("RenderVerse Orbit", None)
    scene.collection.objects.link(pivot)
    scene.collection.objects.link(camera)
    pivot.location = (low + high) / 2
    camera.parent = pivot
    # Use the smaller half-angle so portrait and landscape outputs fit the same sphere.
    corner = camera.data.view_frame(scene=scene)[0]
    angle = math.atan2(min(abs(corner.x), abs(corner.y)), abs(corner.z))
    distance = 1.08 * radius / math.sin(angle)
    camera.location = Vector((1, -1, 0.42)).normalized() * distance
    camera.rotation_euler = (-camera.location).to_track_quat("-Z", "Y").to_euler()
    camera.data.clip_start = max(0.0001, distance / 1000)
    camera.data.clip_end = distance + 3 * radius
    for marker in scene.timeline_markers:
        if marker.camera:
            marker.camera = None
    scene.camera = camera
    if orbit:
        for frame in range(start, end + 1):
            pivot.rotation_euler.z = math.tau * (frame - start) / (end - start + 1)
            pivot.keyframe_insert(data_path="rotation_euler", index=2, frame=frame)
    scene.frame_set(start)


def prepare(settings, output):
    scene = bpy.context.scene
    if settings["inspect"]:
        (output / "scene.json").write_text(json.dumps(inspect_scene(scene)), encoding="utf-8")
        return
    mode = settings["camera"]
    if mode != "scene":
        add_camera(scene, settings["start"], settings["end"], mode == "turntable")
    elif not scene.camera and not any(m.camera for m in scene.timeline_markers):
        raise ValueError("RV_NO_CAMERA")
    scene.frame_step = 1
    scene.render.use_file_extension = True


if __name__ == "__main__":
    prepare(json.loads(Path("/input/settings.json").read_text()), Path("/output"))
