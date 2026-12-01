"""Trusted Blender script: render only validated allowlisted scene primitives."""
import argparse
import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


def arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene-json", required=True)
    parser.add_argument("--output-dir", required=True)
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return parser.parse_args(args)


def material(name, rgba):
    item = bpy.data.materials.new(name=name)
    item.diffuse_color = rgba
    item.use_nodes = True
    principled = item.node_tree.nodes.get("Principled BSDF")
    if principled:
        principled.inputs["Base Color"].default_value = rgba
        principled.inputs["Roughness"].default_value = 0.48
    return item


def main():
    args = arguments()
    scene_data = json.loads(Path(args.scene_json).read_text(encoding="utf-8"))
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    for item in scene_data["objects"]:
        location = item["position"]
        if item["type"] == "cube":
            bpy.ops.mesh.primitive_cube_add(size=2, location=location)
        elif item["type"] == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1, location=location)
        elif item["type"] == "plane":
            bpy.ops.mesh.primitive_plane_add(size=2, location=location)
        else:
            raise RuntimeError("Unrecognized primitive reached trusted Blender script.")
        obj = bpy.context.object
        obj.name = item["id"]
        obj.scale = item["scale"]
        obj.data.materials.append(material("mat-" + item["id"], item["color"]))

    bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -1.15))
    floor = bpy.context.object
    floor.name = "studio-floor"
    floor.data.materials.append(material("studio-floor-material", [0.08, 0.09, 0.12, 1]))

    bpy.ops.object.camera_add(location=(0, -8, 3))
    camera = bpy.context.object
    camera.name = "3d-scene-camera"
    scene.camera = camera
    camera.data.lens = 50

    for point in scene_data["camera_path"]:
        frame = point["frame"]
        camera.location = Vector(point["position"])
        direction = (Vector(point["target"]) - camera.location).normalized()
        up = Vector(point["up"]).normalized()
        right = direction.cross(up).normalized()
        corrected_up = right.cross(direction).normalized()
        camera.rotation_euler = Matrix((right, corrected_up, -direction)).transposed().to_euler()
        camera.data.lens = 36 / (2 * __import__("math").tan(__import__("math").radians(point["fov_deg"]) / 2))
        camera.keyframe_insert(data_path="location", frame=frame)
        camera.keyframe_insert(data_path="rotation_euler", frame=frame)
        camera.data.keyframe_insert(data_path="lens", frame=frame)

    for animated in (camera, camera.data):
        action = animated.animation_data.action if animated.animation_data else None
        if action:
            for curve in action.fcurves:
                for key in curve.keyframe_points:
                    key.interpolation = "LINEAR"
    camera.data.type = "PERSP"
    camera.data.clip_start = 0.1
    camera.data.clip_end = 1000

    bpy.ops.object.light_add(type="AREA", location=(4, -4, 7))
    key_light = bpy.context.object
    key_light.data.energy = 900
    key_light.data.shape = "DISK"
    key_light.data.size = 5
    key_light.rotation_euler = (0.35, 0.1, 0.45)

    bpy.ops.object.light_add(type="AREA", location=(-4, -1, 3))
    fill_light = bpy.context.object
    fill_light.data.energy = 350
    fill_light.data.size = 4
    fill_light.rotation_euler = (0.4, -0.2, -0.5)

    engines = bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items.keys()
    scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
    scene.render.resolution_x = scene_data["width"]
    scene.render.resolution_y = scene_data["height"]
    scene.render.resolution_percentage = 100
    scene.render.fps = scene_data["fps"]
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = False
    scene.render.filepath = str(output / "frame_")
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 2
    scene.render.use_file_extension = True
    scene.frame_start = 1
    scene.frame_end = scene_data["duration_frames"]
    scene.world.color = (0.12, 0.12, 0.12)

    for frame in range(1, scene_data["duration_frames"] + 1):
        scene.frame_set(frame)
        scene.render.filepath = str(output / ("frame_%04d.png" % frame))
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
