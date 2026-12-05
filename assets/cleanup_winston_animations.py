import bpy
from mathutils import Quaternion
from pathlib import Path


# Historical step that produced Winston_animated_clean.blend. Its input
# (Winston_animated.blend) is kept locally but is not in Git.
# Assets folder: WINSTON_ASSETS env var, else this script's folder, else the open .blend's folder.
import os

_ASSETS = Path(os.environ["WINSTON_ASSETS"]) if os.environ.get("WINSTON_ASSETS") else (
    Path(__file__).resolve().parent if "__file__" in globals()
    else Path(bpy.data.filepath).resolve().parent if bpy.data.filepath else Path.cwd())
SOURCE = _ASSETS / "Winston_animated.blend"
CLEAN_BLEND = SOURCE.with_name("Winston_animated_clean.blend")
CLEAN_GLB = SOURCE.with_name("Winston_animated_clean.glb")


def action_bag(action, slot_name):
    slot = next(
        (slot for slot in action.slots if slot.name_display == slot_name), None
    )
    if slot is None:
        raise RuntimeError(f"{action.name} has no {slot_name!r} action slot")
    strip = next(iter(action.layers[0].strips))
    return strip.channelbag(slot)


def quaternion_curves(action, bone_name):
    bag = action_bag(action, "Winston_Rig")
    path = f'pose.bones["{bone_name}"].rotation_quaternion'
    curves = [bag.fcurves.find(path, index=index) for index in range(4)]
    return curves if all(curves) else None


def scale_bone_motion(action, bone_name, factor):
    curves = quaternion_curves(action, bone_name)
    if curves is None:
        return

    frames = sorted(key.co.x for key in curves[0].keyframe_points)
    base = Quaternion([curves[index].evaluate(frames[0]) for index in range(4)])
    for frame in frames:
        current = Quaternion(
            [curves[index].evaluate(frame) for index in range(4)]
        )
        delta = base.inverted() @ current
        delta.normalize()
        axis, angle = delta.to_axis_angle()
        adjusted = base @ Quaternion(axis, angle * factor)
        for curve, value in zip(curves, adjusted):
            key = next(
                point for point in curve.keyframe_points if abs(point.co.x - frame) < 1e-4
            )
            key.co.y = value


def flatten_slot(action, slot_name):
    for curve in action_bag(action, slot_name).fcurves:
        if curve.keyframe_points:
            curve.keyframe_points[0].co.y
            first = curve.evaluate(action.frame_start)
            for point in curve.keyframe_points:
                point.co.y = first


def remove_redundant_keys(curve):
    points = [(point.co.x, point.co.y) for point in curve.keyframe_points]
    if len(points) <= 2:
        return

    path = curve.data_path
    if "rotation_quaternion" in path:
        tolerance = 0.0007
    elif "rotation_euler" in path:
        tolerance = 0.0008
    elif "location" in path:
        tolerance = 0.0005
    elif "scale" in path:
        tolerance = 0.0006
    else:
        tolerance = 0.002

    keep = {0, len(points) - 1}
    stack = [(0, len(points) - 1)]
    while stack:
        start, end = stack.pop()
        x1, y1 = points[start]
        x2, y2 = points[end]
        greatest_error = 0.0
        greatest_index = -1
        for index in range(start + 1, end):
            x, y = points[index]
            fraction = (x - x1) / (x2 - x1) if x2 != x1 else 0.0
            estimate = y1 + ((y2 - y1) * fraction)
            error = abs(y - estimate)
            if error > greatest_error:
                greatest_error = error
                greatest_index = index
        if greatest_error > tolerance:
            keep.add(greatest_index)
            stack.append((start, greatest_index))
            stack.append((greatest_index, end))

    for index in range(len(curve.keyframe_points) - 1, -1, -1):
        if index not in keep:
            curve.keyframe_points.remove(curve.keyframe_points[index], fast=True)


def finish_action(action):
    action.use_cyclic = True
    for strip in action.layers[0].strips:
        for bag in strip.channelbags:
            for curve in bag.fcurves:
                if not curve.keyframe_points:
                    continue
                curve.keyframe_points[-1].co.y = curve.keyframe_points[0].co.y
                for point in curve.keyframe_points:
                    point.interpolation = "BEZIER"
                    point.handle_left_type = "AUTO_CLAMPED"
                    point.handle_right_type = "AUTO_CLAMPED"
                curve.update()
                remove_redundant_keys(curve)
                curve.update()


def clean_animations():
    idle = bpy.data.actions["Winston_01_Idle_Levitation"]
    present = bpy.data.actions["Winston_02_Present_Information"]
    tea = bpy.data.actions["Winston_03_Tea_Sip"]
    working = bpy.data.actions["Winston_04_Working_Console"]
    thinking = bpy.data.actions["Winston_05_Thinking"]
    greeting = bpy.data.actions["Winston_06_Courteous_Greeting"]

    # Idle is hover-only: keep levitation and shadow response, but remove blinking.
    flatten_slot(idle, "Eye_L")
    flatten_slot(idle, "Eye_R")

    arm_bones = []
    for side in ("L", "R"):
        for base in (
            "shoulder",
            "upper_arm",
            "forearm",
            "hand",
            "index_1",
            "index_2",
            "middle_1",
            "middle_2",
            "ring_1",
            "ring_2",
            "pinky_1",
            "pinky_2",
            "thumb_1",
            "thumb_2",
        ):
            arm_bones.append(f"{base}.{side}")

    # Working keeps the useful console pose while avoiding flipped wrists.
    for bone_name in ("hand.L", "hand.R"):
        scale_bone_motion(working, bone_name, 0.16)
    for side in ("L", "R"):
        scale_bone_motion(working, f"shoulder.{side}", 0.45)
        scale_bone_motion(working, f"forearm.{side}", 0.72)

    # A greeting should read from the torso, not from both raised arms.
    for bone_name in arm_bones:
        scale_bone_motion(greeting, bone_name, 0.0)
    for bone_name in ("ik_hand.L", "ik_hand.R"):
        scale_bone_motion(greeting, bone_name, 0.0)
    scale_bone_motion(greeting, "spine", 1.25)
    scale_bone_motion(greeting, "chest", 1.25)
    scale_bone_motion(greeting, "neck", 0.35)
    scale_bone_motion(greeting, "head", 0.15)

    for action in (idle, present, tea, working, thinking, greeting):
        finish_action(action)

    bpy.ops.wm.save_as_mainfile(filepath=str(CLEAN_BLEND))
    bpy.ops.export_scene.gltf(
        filepath=str(CLEAN_GLB),
        export_format="GLB",
        export_animations=True,
        export_nla_strips=True,
        export_skins=True,
        export_morph=True,
        export_force_sampling=True,
        export_frame_range=False,
        export_yup=True,
    )

    print(f"Saved cleaned source: {CLEAN_BLEND}")
    print(f"Saved cleaned GLB: {CLEAN_GLB}")


clean_animations()
