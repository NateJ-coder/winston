"""Winston v2 rebuild: clean IK-driven arms, new hands, pop-in props.

Run inside Blender (Scripting tab, or exec(open(path).read())).
Reads  : Winston_animated_clean.blend   (never modified)
Writes : Winston_animated_v2.blend / Winston_animated_v2.glb

How the arm logic works now
---------------------------
* Each animation describes the WRIST position of each hand (in chest space),
  an elbow pole, a palm/aim direction for the hand and a finger pose.
* The script drives the rig's IK (forearm -> ik_hand, pole_elbow) with those
  targets, then bakes the solved result back to plain FK quaternions on
  upper_arm / forearm / hand / fingers. The IK is switched off afterwards,
  so the exported GLB only contains clean, flip-free FK rotations.
* Hand orientation is computed from the solved forearm, and the wrist bend is
  clamped, so the wrists can never spin or flip.
* Edit the ARM_SPECS below to re-time or re-pose anything, then re-run.
"""

import math
import os
import random
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector


def _assets_dir() -> Path:
    """Where the .blend/.glb files live. No machine path is hard-coded.

    1. WINSTON_ASSETS environment variable, if set.
    2. The folder containing this script (blender --background --python rework_winston_v2.py).
    3. The folder of the .blend currently open in Blender (Scripting tab / exec()).
    4. The current working directory.
    """
    if os.environ.get("WINSTON_ASSETS"):
        return Path(os.environ["WINSTON_ASSETS"]).resolve()
    if "__file__" in globals():
        return Path(__file__).resolve().parent
    if bpy.data.filepath:
        return Path(bpy.data.filepath).resolve().parent
    return Path.cwd()


ASSETS = _assets_dir()
SOURCE = ASSETS / "Winston_animated_clean.blend"
OUT_BLEND = ASSETS / "Winston_animated_v2.blend"
OUT_GLB = ASSETS / "Winston_animated_v2.glb"

HAND_SCALE = 1.3  # hands were tiny next to the head/body
MAX_WRIST_BEND = math.radians(65)

ACT_IDLE = "Winston_01_Idle_Levitation"
ACT_PRESENT = "Winston_02_Present_Information"
ACT_TEA = "Winston_03_Tea_Sip"
ACT_WORK = "Winston_04_Working_Console"
ACT_THINK = "Winston_05_Thinking"
ACT_GREET = "Winston_06_Courteous_Greeting"

FINGERS = ("index", "middle", "ring", "pinky")
ARM_BONES = ("shoulder", "upper_arm", "forearm", "hand")
FINGER_BONES = [f"{f}_{i}" for f in FINGERS + ("thumb",) for i in (1, 2)]


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def V(*a):
    return Vector(a)


def mirror(v):
    return None if v is None else Vector((-v[0], v[1], v[2]))


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * t * (t * (t * 6 - 15) + 10)


def rig_obj():
    return bpy.data.objects["Winston_Rig"]


def action_strip(action):
    return action.layers[0].strips[0]


def channelbag(action, slot_name, id_type="OBJECT"):
    slot = next((s for s in action.slots if s.name_display == slot_name), None)
    if slot is None:
        slot = action.slots.new(id_type=id_type, name=slot_name)
    return action_strip(action).channelbag(slot, ensure=True), slot


def write_curve(bag, path, index, frames, values):
    fc = bag.fcurves.find(path, index=index)
    if fc:
        bag.fcurves.remove(fc)
    fc = bag.fcurves.new(path, index=index)
    fc.keyframe_points.add(len(frames))
    co = []
    for f, v in zip(frames, values):
        co += [f, v]
    fc.keyframe_points.foreach_set("co", co)
    for k in fc.keyframe_points:
        k.interpolation = "LINEAR"
    fc.update()
    return fc


def remove_curves(bag, predicate):
    for fc in list(bag.fcurves):
        if predicate(fc.data_path):
            bag.fcurves.remove(fc)


def frames_of(action):
    a, b = action.frame_range
    return list(range(int(a), int(b) + 1))


# --------------------------------------------------------------------------
# 1. rig fixes
# --------------------------------------------------------------------------
def fix_rig():
    rig = rig_obj()
    ad = rig.animation_data
    for d in list(ad.drivers):  # broken drivers that silently zeroed the IK
        ad.drivers.remove(d)
    for key in ("ik_arm_L", "ik_arm_R"):
        if key in rig:
            del rig[key]

    bpy.context.view_layer.objects.active = rig
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones
    for side in "LR":
        # IK controls ride with the chest so hands move with the body.
        for name in (f"ik_hand.{side}", f"pole_elbow.{side}"):
            eb[name].use_connect = False
            eb[name].parent = eb["chest"]
        # Bigger hands, scaled around the wrist.
        wrist = eb[f"hand.{side}"].head.copy()
        for name in ["hand"] + FINGER_BONES:
            b = eb[f"{name}.{side}"]
            b.head = wrist + (b.head - wrist) * HAND_SCALE
            b.tail = wrist + (b.tail - wrist) * HAND_SCALE
    bpy.ops.object.mode_set(mode="POSE")

    for side in "LR":
        c = rig.pose.bones[f"forearm.{side}"].constraints["IK"]
        c.influence = 0.0
        c.iterations = 500
        c.use_stretch = False
    for pb in rig.pose.bones:
        pb.ik_stretch = 0.0


# --------------------------------------------------------------------------
# 2. hands: new mesh, rigidly skinned per segment
# --------------------------------------------------------------------------
def _add_capsule(bm, a, b, r, segs=18):
    """Capsule from a to b (rest space). Returns new verts."""
    axis = b - a
    length = axis.length
    rot = axis.to_track_quat("Z", "Y").to_matrix().to_4x4()
    mat = Matrix.Translation((a + b) / 2) @ rot
    res = bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=12, radius=r, matrix=Matrix())
    verts = res["verts"]
    half = length / 2
    for v in verts:
        z = v.co.z
        v.co.z = z + (half if z > 0 else -half if z < 0 else 0)
        v.co = mat @ v.co
    return verts


def _add_sphere(bm, c, r, segs=16):
    res = bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=8, radius=r,
                                    matrix=Matrix.Translation(c))
    return res["verts"]


def build_hands():
    rig = rig_obj()
    mats = bpy.data.materials
    shell, joint, brass = mats["W_ShellBeige"], mats["W_JointDark"], mats["W_Brass"]
    for side in "LR":
        obj = bpy.data.objects[f"Winston_Hand.{side}"]
        bm = bmesh.new()
        groups = {}  # bone -> list of verts
        mat_of = {}  # face material index

        def tag(verts, bone, mat_index):
            groups.setdefault(bone, []).extend(verts)
            for v in verts:
                for f in v.link_faces:
                    mat_of[f] = mat_index

        B = rig.data.bones
        hand = B[f"hand.{side}"]
        hm = hand.matrix_local
        s = HAND_SCALE

        # palm: rounded box in hand space
        before = set(bm.verts)
        bmesh.ops.create_cube(bm, size=1.0)
        cube = [v for v in bm.verts if v not in before]
        bmesh.ops.subdivide_edges(bm, edges=list({e for v in cube for e in v.link_edges}), cuts=3, use_grid_fill=True)
        cube = [v for v in bm.verts if v not in before]
        # spherify-ish: rounded box
        for v in cube:
            p = v.co.copy()
            n = Vector((p.x * 2, p.y * 2, p.z * 2))
            sq = Vector((math.copysign(abs(n.x) ** 0.75, n.x), math.copysign(abs(n.y) ** 0.7, n.y), math.copysign(abs(n.z) ** 0.8, n.z)))
            v.co = sq * 0.5
        knuckle_y = (B[f"middle_1.{side}"].head_local - hand.head_local).dot(hm.to_3x3().col[1])
        width = (B[f"index_1.{side}"].head_local - B[f"pinky_1.{side}"].head_local).length + 0.022 * s
        palm_len = knuckle_y * 0.98
        thick = 0.03 * s
        for v in cube:
            x, y, z = v.co
            y = (y + 0.5) * palm_len + 0.006
            v.co = hm @ Vector((x * width * (0.92 + 0.08 * (y / palm_len)), y, z * thick))
        tag(cube, f"hand.{side}", 0)

        # fingers
        radius = {"index": 0.0105, "middle": 0.011, "ring": 0.0105, "pinky": 0.0092, "thumb": 0.0118}
        for f in FINGERS + ("thumb",):
            r = radius[f] * s
            b1, b2 = B[f"{f}_1.{side}"], B[f"{f}_2.{side}"]
            h1 = b1.head_local
            if f == "thumb":
                # thumb root grows out of the palm
                root = hand.head_local + (h1 - hand.head_local) * 0.55
                tag(_add_capsule(bm, root, h1, r * 1.15), f"hand.{side}", 0)
            tag(_add_sphere(bm, h1, r * 1.05), f"{f}_1.{side}", 1)
            tag(_add_capsule(bm, h1 + (b1.tail_local - h1).normalized() * r * 0.6, b1.tail_local, r), f"{f}_1.{side}", 0)
            tag(_add_sphere(bm, b2.head_local, r * 0.98), f"{f}_2.{side}", 1)
            tip = b2.tail_local + (b2.tail_local - b2.head_local).normalized() * r * 0.4
            tag(_add_capsule(bm, b2.head_local + (b2.tail_local - b2.head_local).normalized() * r * 0.6, tip, r * 0.95), f"{f}_2.{side}", 0)

        # brass wrist ring for a finished look
        wrist_c = hand.head_local + hm.to_3x3().col[1] * 0.004
        before = set(bm.verts)
        bmesh.ops.create_circle(bm, cap_ends=False, segments=24, radius=0.03 * s)
        ring = [v for v in bm.verts if v not in before]
        rot = hm.to_3x3().col[1].to_track_quat("Z", "Y").to_matrix().to_4x4()
        for v in ring:
            v.co = Matrix.Translation(wrist_c) @ rot @ v.co
        ext = bmesh.ops.extrude_edge_only(bm, edges=list({e for v in ring for e in v.link_edges if all(w in ring for w in e.verts)}))
        ring2 = [e for e in ext["geom"] if isinstance(e, bmesh.types.BMVert)]
        for v in ring2:
            v.co += hm.to_3x3().col[1] * 0.012
        tag(ring + ring2, f"hand.{side}", 2)

        for f, mi in mat_of.items():
            if f.is_valid:
                f.material_index = mi
        for f in bm.faces:
            f.smooth = True

        bm.verts.index_update()
        idx_groups = {}
        for name, verts in groups.items():
            idx_groups[name] = sorted({v.index for v in verts if v.is_valid})
        me = obj.data
        me.materials.clear()  # clear before writing geometry: it resets material indices
        for m in (shell, joint, brass):
            me.materials.append(m)
        bm.to_mesh(me)
        bm.free()
        obj.vertex_groups.clear()
        for name, ids in idx_groups.items():
            obj.vertex_groups.new(name=name).add(ids, 1.0, "REPLACE")
        if not any(m.type == "ARMATURE" for m in obj.modifiers):
            mod = obj.modifiers.new("Armature", "ARMATURE")
            mod.object = rig


# --------------------------------------------------------------------------
# 3. arm motion specs
# --------------------------------------------------------------------------
class K:
    """One arm keyframe. pos/pole in rest armature space (chest-relative)."""

    def __init__(self, frame, pos, pole=None, hand=None, fingers="relaxed", ease=True):
        self.frame = frame
        self.pos = Vector(pos)
        self.pole = None if pole is None else Vector(pole)
        self.hand = hand  # None = straight wrist, or (palm, aim)
        self.fingers = fingers
        self.ease = ease


# Finger poses: (proximal, distal) curl in degrees, per finger, + thumb.
FINGER_POSES = {
    "relaxed": dict(index=(14, 18), middle=(18, 22), ring=(22, 26), pinky=(26, 30), thumb=(8, 10)),
    "open": dict(index=(3, 4), middle=(4, 5), ring=(5, 6), pinky=(7, 8), thumb=(-6, 2)),
    "present": dict(index=(2, 3), middle=(5, 6), ring=(9, 10), pinky=(14, 14), thumb=(-12, 0)),
    "type": dict(index=(36, 40), middle=(40, 42), ring=(42, 44), pinky=(44, 46), thumb=(14, 20)),
    "fist": dict(index=(80, 95), middle=(85, 95), ring=(88, 95), pinky=(90, 95), thumb=(30, 40)),
    "point": dict(index=(0, 0), middle=(82, 95), ring=(88, 95), pinky=(90, 95), thumb=(30, 30)),
    "pinch": dict(index=(48, 52), middle=(60, 65), ring=(72, 80), pinky=(80, 85), thumb=(28, 22)),
    "flat": dict(index=(6, 6), middle=(6, 6), ring=(7, 7), pinky=(8, 8), thumb=(4, 4)),
    "cradle": dict(index=(12, 16), middle=(14, 18), ring=(16, 20), pinky=(18, 22), thumb=(-4, 6)),
}

REST_WRIST_L = None  # filled in at runtime
REST_POLE_L = None


def behind(frame, ease=True, sway=0.0):
    return K(frame, REST_WRIST_L + V(0, 0, sway), REST_POLE_L, None, "relaxed", ease)


def side_via(frame, z=0.98, y=-0.06, fingers="relaxed"):
    """Point beside the hip used to bring a hand round from behind the back."""
    return K(frame, V(0.50, y, z), V(1.0, 0.45, 1.0), None, fingers, ease=False)


POLE_OUT_BACK = V(0.95, 0.45, 1.0)
PALM_DOWN = V(0, 0, -1)
FWD = V(0, -1, 0)


def spec_idle():
    L = [behind(1), behind(46, sway=0.006), behind(91), behind(136, sway=0.006), behind(181)]
    return {"L": L, "R": [k_mirror(k) for k in L]}


def spec_present():
    board_dir = V(1.0, -0.25, 0.25).normalized()
    up_open = (V(-0.25, -0.55, 0.8), board_dir)       # palm up, fingers toward board
    toward = (V(-0.1, -0.85, 0.35), V(1.0, -0.15, 0.45))  # palm facing camera, reaching
    pole = V(0.85, 0.55, 0.85)
    L = [
        behind(1), behind(10),
        side_via(26, z=1.05),
        K(40, V(0.50, -0.36, 1.20), pole, up_open, "present"),
        K(62, V(0.53, -0.38, 1.24), pole, up_open, "present"),
        K(84, V(0.62, -0.34, 1.38), pole, toward, "open"),
        K(104, V(0.60, -0.36, 1.34), pole, toward, "open"),
        K(118, V(0.63, -0.33, 1.40), pole, toward, "open"),
        K(132, V(0.60, -0.36, 1.34), pole, toward, "open"),
        K(158, V(0.48, -0.40, 1.22), pole, up_open, "present"),
        K(182, V(0.50, -0.38, 1.20), pole, up_open, "present"),
        side_via(204, z=1.02),
        behind(222), behind(241),
    ]
    R = [behind(1), behind(120, sway=0.006), behind(241)]
    return {"L": L, "R": [k_mirror(k) for k in R]}


TYPE_HAND = (PALM_DOWN, V(-0.4, -1, -0.32))
TYPE_POLE = V(0.62, 0.2, 0.55)
WORK_KEYS_Z = 1.185
TYPE_X, TYPE_Y = 0.165, -0.44


def spec_work():
    L = [
        behind(1), behind(6),
        side_via(20, z=1.0),
        K(34, V(TYPE_X, TYPE_Y, WORK_KEYS_Z + 0.03), TYPE_POLE, TYPE_HAND, "type"),
        K(140, V(TYPE_X, TYPE_Y, WORK_KEYS_Z), TYPE_POLE, TYPE_HAND, "type"),
        # carriage return: grab the lever on the carriage's left end and push
        K(152, V(0.375, -0.60, 1.21), V(0.9, 0.2, 0.9), (V(-1, 0, 0), V(0, -1, 0.1)), "flat"),
        K(158, V(0.36, -0.61, 1.20), V(0.9, 0.2, 0.9), (V(-1, 0, 0), V(0, -1, 0.1)), "flat"),
        K(172, V(0.16, -0.61, 1.20), V(0.9, 0.2, 0.9), (V(-1, 0, 0), V(0, -1, 0.1)), "flat"),
        K(184, V(TYPE_X, TYPE_Y, WORK_KEYS_Z + 0.03), TYPE_POLE, TYPE_HAND, "type"),
        K(258, V(TYPE_X, TYPE_Y, WORK_KEYS_Z), TYPE_POLE, TYPE_HAND, "type"),
        K(266, V(TYPE_X + 0.02, TYPE_Y + 0.03, WORK_KEYS_Z + 0.05), TYPE_POLE, TYPE_HAND, "relaxed"),
        side_via(280, z=1.0),
        behind(294), behind(301),
    ]
    R = [
        behind(1), behind(4),
        side_via(18, z=1.0),
        K(32, V(TYPE_X, TYPE_Y, WORK_KEYS_Z + 0.03), TYPE_POLE, TYPE_HAND, "type"),
        K(258, V(TYPE_X, TYPE_Y, WORK_KEYS_Z), TYPE_POLE, TYPE_HAND, "type"),
        K(266, V(TYPE_X + 0.02, TYPE_Y + 0.03, WORK_KEYS_Z + 0.05), TYPE_POLE, TYPE_HAND, "relaxed"),
        side_via(278, z=1.0),
        behind(292), behind(301),
    ]
    return {"L": L, "R": [k_mirror(k) for k in R]}


TYPING_WINDOWS = {"L": [(36, 146), (186, 258)], "R": [(34, 258)]}


def typing_offset(side, f):
    """Key-press dips and small travel along the keyboard."""
    for a, b in TYPING_WINDOWS[side]:
        if a <= f <= b:
            rnd = random.Random(f"{side}{f // 7}")
            phase = (f + (0 if side == "L" else 3)) % 7
            dip = -0.022 * math.sin(math.pi * phase / 7) ** 2 if phase < 7 else 0
            # travel changes every 7 frames, eased in
            rnd_prev = random.Random(f"{side}{f // 7 - 1}")
            t = smooth((f % 7) / 3.5)
            cur = V(rnd.uniform(-0.035, 0.035), rnd.uniform(-0.03, 0.02), 0)
            prev = V(rnd_prev.uniform(-0.035, 0.035), rnd_prev.uniform(-0.03, 0.02), 0)
            env = smooth((f - a) / 6) * smooth((b - f) / 6)
            return (prev.lerp(cur, t) + V(0, 0, dip)) * env
    return V(0, 0, 0)


CUP_GRIP = (V(-1, 0.2, 0.0), V(0, -1, 0.25))       # L hand: palm faces inward to handle
SIP_GRIP = (V(-0.85, 0.25, -0.35), V(-0.25, -0.6, 0.9))
SAUCER_HAND = (V(0, 0.05, 1), V(-0.5, -1, 0.05))  # R hand (mirrored later): palm up


def spec_tea():
    pole_l = V(0.85, 0.35, 0.95)
    L = [
        behind(1), behind(8),
        side_via(22, z=1.04),
        K(36, V(0.30, -0.45, 1.20), pole_l, CUP_GRIP, "relaxed"),
        K(56, V(0.30, -0.45, 1.20), pole_l, CUP_GRIP, "relaxed"),
        K(72, V(0.215, -0.52, 1.215), pole_l, CUP_GRIP, "pinch"),   # grab handle
        K(80, V(0.215, -0.52, 1.215), pole_l, CUP_GRIP, "pinch"),
        K(126, V(0.17, -0.58, 1.66), V(0.9, 0.1, 1.0), CUP_GRIP, "pinch", ease=False),
        K(150, V(0.12, -0.56, 1.80), V(0.9, 0.0, 1.05), SIP_GRIP, "pinch"),
        K(200, V(0.12, -0.56, 1.80), V(0.9, 0.0, 1.05), SIP_GRIP, "pinch"),
        K(228, V(0.18, -0.58, 1.58), V(0.9, 0.1, 1.0), CUP_GRIP, "pinch", ease=False),
        K(262, V(0.215, -0.52, 1.215), pole_l, CUP_GRIP, "pinch"),  # set it down
        K(270, V(0.215, -0.52, 1.215), pole_l, CUP_GRIP, "pinch"),
        K(286, V(0.30, -0.45, 1.20), pole_l, CUP_GRIP, "relaxed"),
        K(300, V(0.30, -0.45, 1.20), pole_l, CUP_GRIP, "relaxed"),
        side_via(320, z=1.04),
        behind(336), behind(361),
    ]
    pole_r = V(0.95, 0.4, 0.95)
    R = [
        behind(1), behind(6),
        side_via(20, z=1.02),
        K(34, V(0.06, -0.40, 1.08), pole_r, SAUCER_HAND, "cradle"),
        K(150, V(0.05, -0.40, 1.10), pole_r, SAUCER_HAND, "cradle"),
        K(300, V(0.06, -0.40, 1.08), pole_r, SAUCER_HAND, "cradle"),
        side_via(318, z=1.02),
        behind(334), behind(361),
    ]
    return {"L": L, "R": [k_mirror(k) for k in R]}


def spec_think():
    chin = (V(0, 0.75, 0.65), V(-0.35, -0.35, 1.0))     # knuckles up under the chin
    idea = (V(-0.2, -0.9, 0.35), V(0.1, -0.15, 1.0))     # index finger up
    pole_l = V(0.55, -0.55, 0.75)
    L = [
        behind(1), behind(8),
        side_via(24, z=1.1, y=-0.12),
        K(42, V(0.07, -0.47, 1.60), pole_l, chin, "fist"),
        K(90, V(0.06, -0.47, 1.61), pole_l, chin, "fist"),
        K(120, V(0.07, -0.47, 1.595), pole_l, chin, "fist"),
        K(142, V(0.07, -0.47, 1.60), pole_l, chin, "fist"),
        K(160, V(0.26, -0.55, 1.72), V(0.8, -0.3, 0.9), idea, "point"),
        K(186, V(0.27, -0.55, 1.74), V(0.8, -0.3, 0.9), idea, "point"),
        side_via(208, z=1.08, y=-0.12),
        behind(224), behind(241),
    ]
    under = (V(0, 0.2, 1), V(-1, -0.2, 0.1))   # R hand (mirrored): palm up, under L elbow
    pole_r = V(0.95, 0.1, 1.0)
    R = [
        behind(1), behind(12),
        side_via(28, z=1.06),
        K(44, V(-0.02, -0.40, 1.17), pole_r, under, "relaxed"),
        K(186, V(-0.02, -0.40, 1.18), pole_r, under, "relaxed"),
        side_via(206, z=1.06),
        behind(222), behind(241),
    ]
    return {"L": L, "R": [k_mirror(k) for k in R]}


def spec_greet():
    heart = (V(0, 1, 0.1), V(-1, 0, 0.35))   # R hand (mirrored): palm on chest
    pole_r = V(0.9, -0.1, 0.95)
    R = [
        behind(1), behind(10),
        side_via(26, z=1.08),
        K(46, V(-0.05, -0.37, 1.34), pole_r, heart, "flat"),
        K(176, V(-0.05, -0.37, 1.34), pole_r, heart, "flat"),
        side_via(198, z=1.08),
        behind(216), behind(241),
    ]
    L = [behind(1), behind(120, sway=0.004), behind(241)]
    return {"L": L, "R": [k_mirror(k) for k in R]}


def k_mirror(k):
    return K(k.frame, mirror(k.pos), mirror(k.pole),
             None if k.hand is None else (mirror(k.hand[0]), mirror(k.hand[1])) + tuple(k.hand[2:]),
             k.fingers, k.ease)


# --------------------------------------------------------------------------
# 4. evaluation of specs
# --------------------------------------------------------------------------
def hermite(keys, f, attr):
    """Cubic through keys; eased keys have zero tangent, via keys pass through."""
    if f <= keys[0].frame:
        return getattr(keys[0], attr)
    if f >= keys[-1].frame:
        return getattr(keys[-1], attr)
    for i in range(len(keys) - 1):
        k0, k1 = keys[i], keys[i + 1]
        if k0.frame <= f <= k1.frame:
            break
    dt = k1.frame - k0.frame
    t = (f - k0.frame) / dt

    def tangent(j):
        k = keys[j]
        if k.ease or j == 0 or j == len(keys) - 1:
            return getattr(k, attr) * 0
        a, b = keys[j - 1], keys[j + 1]
        return (getattr(b, attr) - getattr(a, attr)) / (b.frame - a.frame) * dt

    p0, p1 = getattr(k0, attr), getattr(k1, attr)
    m0, m1 = tangent(i), tangent(i + 1)
    t2, t3 = t * t, t * t * t
    return (2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0 + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1


def bracket(keys, f):
    if f <= keys[0].frame:
        return keys[0], keys[0], 0.0
    if f >= keys[-1].frame:
        return keys[-1], keys[-1], 0.0
    for i in range(len(keys) - 1):
        k0, k1 = keys[i], keys[i + 1]
        if k0.frame <= f <= k1.frame:
            return k0, k1, smooth((f - k0.frame) / (k1.frame - k0.frame))


def finger_angles(k0, k1, s):
    a, b = FINGER_POSES[k0.fingers], FINGER_POSES[k1.fingers]
    return {n: tuple(a[n][i] + (b[n][i] - a[n][i]) * s for i in range(2)) for n in a}


def prepare_via_hands(keys):
    """Via points pre-rotate the hand halfway, so wrist roll is spread out."""
    for i, k in enumerate(keys):
        if k.hand is not None or k.ease:
            continue
        for j in (i + 1, i - 1):
            if 0 <= j < len(keys) and keys[j].hand is not None:
                k.hand = (keys[j].hand[0], keys[j].hand[1], 0.5)
                break


def fill_poles(keys):
    last = REST_POLE_L
    for k in keys:
        if k.pole is None:
            k.pole = last
        last = k.pole


def rest_local(rig, name):
    return rig.data.bones[name].matrix_local


def hand_quat(rig, side, spec, forearm_pose, chest_rot):
    """Desired hand rotation (armature space)."""
    fa_rest = rest_local(rig, f"forearm.{side}").to_3x3()
    h_rest = rest_local(rig, f"hand.{side}").to_3x3()
    straight = forearm_pose.to_3x3() @ fa_rest.inverted() @ h_rest
    if spec is None:
        return straight.to_quaternion()
    weight = spec[2] if len(spec) > 2 else 1.0
    palm, aim = (chest_rot @ spec[0]).normalized(), (chest_rot @ spec[1]).normalized()
    fdir = forearm_pose.to_3x3().col[1].normalized()
    if weight < 1.0:
        # fade the pre-rotation out when the aim points back along the forearm,
        # where the wrist clamp has no stable axis
        weight *= smooth((fdir.dot(aim) + 0.35) / 0.7)
        if weight <= 1e-4:
            return straight.to_quaternion()
    ang = fdir.angle(aim, 0.0)
    if ang > MAX_WRIST_BEND:
        axis = fdir.cross(aim)
        if axis.length < 1e-6:
            axis = palm.cross(fdir)
        aim = (Quaternion(axis.normalized(), MAX_WRIST_BEND) @ fdir).normalized()
    y = aim
    z = (palm - y * palm.dot(y))
    if z.length < 1e-5:
        z = straight.col[2]
    z.normalize()
    x = y.cross(z)
    q = Matrix((x, y, z)).transposed().to_quaternion()
    if weight < 1.0:
        qs = straight.to_quaternion()
        if qs.dot(q) < 0:
            q.negate()
        gap = qs.rotation_difference(q).angle
        weight *= smooth((math.radians(150) - gap) / math.radians(45))
        q = qs.slerp(q, weight)
    return q


def finger_local_quats(rig, side, angles):
    """Curl quaternions (bone local) for each finger bone."""
    out = {}
    hand_rest = rest_local(rig, f"hand.{side}").to_3x3()
    palm = hand_rest.col[2]  # +Z of the hand bone = palm side
    index_dir = (rig.data.bones[f"index_1.{side}"].head_local - rig.data.bones[f"pinky_1.{side}"].head_local).normalized()
    for f in FINGERS + ("thumb",):
        for i in (1, 2):
            name = f"{f}_{i}.{side}"
            m = rest_local(rig, name).to_3x3()
            ydir = m.col[1]
            if f == "thumb":
                axis_w = ydir.cross(-index_dir + palm * 0.6)
            else:
                axis_w = ydir.cross(palm)
            axis_l = (m.inverted() @ axis_w).normalized()
            out[name] = Quaternion(axis_l, math.radians(angles[f][i - 1]))
    return out


def ik_local_translation(rig, name, target):
    b = rig.data.bones[name]
    return b.matrix_local.to_3x3().inverted() @ (target - b.head_local)


def bake_arms(action_name, spec, extra=None):
    rig = rig_obj()
    action = bpy.data.actions[action_name]
    bag, slot = channelbag(action, "Winston_Rig")
    arm_names = [f"{b}.{s}" for s in "LR" for b in ARM_BONES + tuple(FINGER_BONES)]
    ctrl_names = [f"{b}.{s}" for s in "LR" for b in ("ik_hand", "pole_elbow")]

    def is_arm(path):
        return any(f'"{n}"' in path for n in arm_names + ctrl_names) or "ik_arm" in path

    remove_curves(bag, is_arm)
    for side in "LR":
        fill_poles(spec[side])
        prepare_via_hands(spec[side])

    ad = rig.animation_data
    ad.action = action
    ad.action_slot = slot
    for side in "LR":
        rig.pose.bones[f"forearm.{side}"].constraints["IK"].influence = 1.0

    frames = frames_of(action)
    chest_rest = rest_local(rig, "chest")
    samples = {n: [] for n in arm_names}
    hand_world = {"L": [], "R": []}
    prev_hand = {"L": None, "R": None}
    scene = bpy.context.scene
    for f in frames:
        scene.frame_set(f)
        for pb in rig.pose.bones:
            if pb.name in arm_names or pb.name in ctrl_names:
                pb.matrix_basis.identity()
        for side in "LR":
            keys = spec[side]
            pos = hermite(keys, f, "pos")
            if extra:
                pos = pos + extra(side, f)
            pole = hermite(keys, f, "pole")
            rig.pose.bones[f"ik_hand.{side}"].location = ik_local_translation(rig, f"ik_hand.{side}", pos)
            rig.pose.bones[f"pole_elbow.{side}"].location = ik_local_translation(rig, f"pole_elbow.{side}", pole)
        bpy.context.view_layer.update()
        chest_rot = (rig.pose.bones["chest"].matrix @ chest_rest.inverted()).to_3x3()
        for side in "LR":
            keys = spec[side]
            k0, k1, s = bracket(keys, f)
            fa = rig.pose.bones[f"forearm.{side}"].matrix.copy()
            q0 = hand_quat(rig, side, k0.hand, fa, chest_rot)
            q1 = hand_quat(rig, side, k1.hand, fa, chest_rot)
            # pick the blend direction that continues from the previous frame,
            # so near-180-degree rolls never switch direction (= flip) mid-move
            qa = q0.slerp(q1, s)
            qb = q0.slerp(-q1, s)
            prev = prev_hand[side]
            if prev is None:
                q = qa if q0.dot(q1) >= 0 else qb
            else:
                q = qa if abs(prev.dot(qa)) >= abs(prev.dot(qb)) else qb
            prev_hand[side] = q.copy()
            for name in ("upper_arm", "forearm"):
                pb = rig.pose.bones[f"{name}.{side}"]
                loc = rig.convert_space(pose_bone=pb, matrix=pb.matrix, from_space="POSE", to_space="LOCAL")
                samples[pb.name].append(loc.to_quaternion())
            samples[f"shoulder.{side}"].append(Quaternion())
            hand_pb = rig.pose.bones[f"hand.{side}"]
            hm = Matrix.Translation(fa @ Vector((0, rig.data.bones[f"forearm.{side}"].length, 0))) @ q.to_matrix().to_4x4()
            hl = rig.convert_space(pose_bone=hand_pb, matrix=hm, from_space="POSE", to_space="LOCAL")
            samples[hand_pb.name].append(hl.to_quaternion())
            hand_world[side].append(rig.matrix_world @ hm)
            for name, fq in finger_local_quats(rig, side, finger_angles(k0, k1, s)).items():
                samples[name].append(fq)

    for side in "LR":
        rig.pose.bones[f"forearm.{side}"].constraints["IK"].influence = 0.0
    for pb in rig.pose.bones:
        if pb.name in ctrl_names:
            pb.matrix_basis.identity()

    for name, quats in samples.items():
        prev = None
        for q in quats:
            q.normalize()
            if prev is not None and prev.dot(q) < 0:
                q.negate()
            prev = q
        path = f'pose.bones["{name}"].rotation_quaternion'
        for i in range(4):
            write_curve(bag, path, i, frames, [q[i] for q in quats])
    ad.action = None
    return frames, hand_world


# --------------------------------------------------------------------------
# 5. props
# --------------------------------------------------------------------------
def new_obj(name, bm, mats, parent_coll):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    parent_coll.objects.link(ob)
    for p in me.polygons:
        p.use_smooth = True
    return ob


def rounded_box(bm, size, center, bevel, mat_index=0, segments=3, rot=None):
    before = set(bm.faces)
    res = bmesh.ops.create_cube(bm, size=1.0)
    verts = res["verts"]
    for v in verts:
        v.co = Vector((v.co.x * size[0], v.co.y * size[1], v.co.z * size[2]))
    edges = list({e for v in verts for e in v.link_edges})
    if bevel > 0:
        bmesh.ops.bevel(bm, geom=edges, offset=bevel, segments=segments, affect="EDGES", profile=0.5)
    new_faces = [f for f in bm.faces if f not in before]
    vs = {v for f in new_faces for v in f.verts}
    for v in vs:
        if rot is not None:
            v.co = rot @ v.co
        v.co += Vector(center)
    for f in new_faces:
        f.material_index = mat_index
    return new_faces


def cylinder(bm, r1, r2, depth, center, axis="Z", mat_index=0, segs=20):
    before = set(bm.faces)
    rot = {"Z": Matrix(), "X": Matrix.Rotation(math.pi / 2, 4, "Y"), "Y": Matrix.Rotation(math.pi / 2, 4, "X")}[axis]
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r1, radius2=r2, depth=depth,
                          matrix=Matrix.Translation(center) @ rot)
    new_faces = [f for f in bm.faces if f not in before]
    for f in new_faces:
        f.material_index = mat_index
    return new_faces


def parent_to_bone(ob, bone, world):
    """Parent to a bone so that, in the rest pose, the object sits at `world`."""
    rig = rig_obj()
    b = rig.data.bones[bone]
    parent_rest = rig.matrix_world @ Matrix.Translation(b.tail_local) @ b.matrix_local.to_3x3().to_4x4()
    ob.parent = rig
    ob.parent_type = "BONE"
    ob.parent_bone = bone
    ob.matrix_parent_inverse = Matrix()
    ob.matrix_basis = parent_rest.inverted() @ world


TYPEWRITER_CENTER = V(0.0, -0.68, 0.97)
CARRIAGE_OFFSET = V(0.0, -0.11, 0.175)


def build_typewriter(coll):
    M = bpy.data.materials
    mats = [M["P_Dark"], M["W_Brass"], M["W_ShellBeige"], M["W_JointDark"], M["P_Cream"]]
    # --- body (static part) ---
    bm = bmesh.new()
    rounded_box(bm, (0.44, 0.30, 0.07), (0, 0, 0.035), 0.025, 0)            # base
    rounded_box(bm, (0.40, 0.12, 0.10), (0, -0.07, 0.10), 0.03, 0)          # rear hood
    rounded_box(bm, (0.452, 0.312, 0.012), (0, 0, 0.004), 0.004, 1)         # brass foot trim
    rounded_box(bm, (0.36, 0.012, 0.012), (0, 0.152, 0.055), 0.004, 1)      # front brass strip
    # keys: 3 stepped rows (character sits on +Y side of the machine)
    rows = [(0.115, 0.074, 10), (0.085, 0.086, 10), (0.055, 0.098, 9)]
    for ry, rz, n in rows:
        span = 0.031 * (n - 1)
        for i in range(n):
            x = -span / 2 + i * 0.031 + (0.008 if n == 9 else 0)
            cylinder(bm, 0.0022, 0.0022, 0.03, (x, ry, rz - 0.015), "Z", 3, 8)
            cylinder(bm, 0.0115, 0.0115, 0.008, (x, ry, rz + 0.004), "Z", 1, 16)
            cylinder(bm, 0.0098, 0.0098, 0.004, (x, ry, rz + 0.009), "Z", 2, 16)
    rounded_box(bm, (0.17, 0.022, 0.012), (0, 0.142, 0.064), 0.005, 2)      # space bar
    body = new_obj("Prop_Typewriter", bm, mats, coll)

    # --- carriage (slides along X) ---
    bm = bmesh.new()
    cylinder(bm, 0.032, 0.032, 0.42, (0, 0, 0), "X", 3, 28)                 # platen
    for sx in (-1, 1):
        cylinder(bm, 0.022, 0.022, 0.03, (sx * 0.225, 0, 0), "X", 1, 20)    # knobs
    rounded_box(bm, (0.46, 0.05, 0.018), (0, 0.035, -0.03), 0.006, 0)       # rail
    # return lever on the typist's left end (+X)
    rounded_box(bm, (0.012, 0.11, 0.012), (0.235, 0.05, 0.045), 0.005, 1,
                rot=Matrix.Rotation(math.radians(17), 3, "X"))
    cylinder(bm, 0.013, 0.013, 0.026, (0.235, 0.102, 0.062), "Z", 1, 14)
    carriage = new_obj("Prop_TypewriterCarriage", bm, mats, coll)

    # --- paper (child of carriage, feeds upward) ---
    bm = bmesh.new()
    res = bmesh.ops.create_grid(bm, x_segments=1, y_segments=6, size=0.5)
    for v in res["verts"]:
        x, y, _ = v.co
        t = y + 0.5  # 0 bottom -> 1 top
        h = t * 0.21
        lean = -0.03 * math.sin(t * math.pi * 0.5)
        v.co = Vector((x * 0.21 / 0.5 * 0.5 * 2 / 2, -0.035 + lean, h - 0.01))
    for f in bm.faces:
        f.material_index = 4
    paper = new_obj("Prop_TypewriterPaper", bm, mats, coll)
    sol = paper.modifiers.new("Solidify", "SOLIDIFY")
    sol.thickness = 0.002

    # All three parts hang off the chest bone as siblings (not a parent chain):
    # glTF exporters mangle children of a parent that is scaled to zero.
    world = Matrix.Translation(TYPEWRITER_CENTER)
    parent_to_bone(body, "chest", world)
    parent_to_bone(carriage, "chest", world @ Matrix.Translation(CARRIAGE_OFFSET))
    parent_to_bone(paper, "chest", world @ Matrix.Translation(CARRIAGE_OFFSET))
    return body, carriage, paper


PRESENT_BOARD_POS = V(0.98, -0.28, 1.50)


def build_board(coll):
    M = bpy.data.materials
    mats = [M["P_Dark"], M["W_Brass"], M["P_Cream"], M["P_Amber"], M["P_Accent"]]
    bm = bmesh.new()
    W, H = 0.62, 0.42
    rounded_box(bm, (W, 0.02, H), (0, 0, 0), 0.012, 0)                      # panel
    for z in (H / 2, -H / 2):
        rounded_box(bm, (W + 0.03, 0.03, 0.022), (0, 0, z), 0.008, 1)      # brass rails
    for x in (W / 2, -W / 2):
        rounded_box(bm, (0.022, 0.03, H + 0.03), (x, 0, 0), 0.008, 1)
    # bar chart (front face = -Y)
    heights = (0.10, 0.16, 0.13, 0.22, 0.27)
    for i, h in enumerate(heights):
        x = -0.20 + i * 0.1
        rounded_box(bm, (0.06, 0.012, h), (x, -0.014, -0.15 + h / 2), 0.004, 3 if i == 4 else 2)
    rounded_box(bm, (0.48, 0.01, 0.006), (0, -0.014, -0.155), 0.002, 2)     # baseline
    rounded_box(bm, (0.26, 0.01, 0.018), (-0.1, -0.014, 0.165), 0.004, 2)   # title bar
    cylinder(bm, 0.018, 0.018, 0.012, (0.2, -0.016, 0.165), "Y", 4, 18)     # little badge
    board = new_obj("Prop_PresentBoard", bm, mats, coll)
    rot = Matrix.Rotation(math.radians(-22), 4, "Z") @ Matrix.Rotation(math.radians(-6), 4, "X")
    parent_to_bone(board, "hips", Matrix.Translation(PRESENT_BOARD_POS) @ rot)
    return board


def pop_values(frames, t_in, t_out, length_in=12, length_out=10):
    """Scale curve: 0 -> overshoot -> 1 ... 1 -> small swell -> 0."""
    out = []
    for f in frames:
        if f < t_in or f > t_out + length_out:
            v = 0.0
        elif f < t_in + length_in:
            t = (f - t_in) / length_in
            v = 1 + math.sin(t * math.pi * 1.25) * 0.18 * (1 - t) if t > 0.45 else smooth(t / 0.45) * 1.12
            v = min(v, 1.14)
        elif f <= t_out:
            v = 1.0
        else:
            t = (f - t_out) / length_out
            v = (1 + 0.08 * math.sin(t * math.pi)) * (1 - smooth(t))
        out.append(max(0.0, v))
    return out


def key_object(action, ob, frames, scale=None, matrices=None, loc=None):
    bag, slot = channelbag(action, ob.name)
    if matrices is not None:
        locs, quats, prev = [], [], None
        for m in matrices:
            l, q, _ = m.decompose()
            if prev is not None and prev.dot(q) < 0:
                q.negate()
            prev = q
            locs.append(l)
            quats.append(q)
        ob.rotation_mode = "QUATERNION"
        for i in range(3):
            write_curve(bag, "location", i, frames, [l[i] for l in locs])
        for i in range(4):
            write_curve(bag, "rotation_quaternion", i, frames, [q[i] for q in quats])
    if loc is not None:
        for i in range(3):
            write_curve(bag, "location", i, frames, [l[i] for l in loc])
    if scale is not None:
        for i in range(3):
            write_curve(bag, "scale", i, frames, scale)
    return slot


def hide_in_action(action, ob):
    frames = frames_of(action)
    key_object(action, ob, [frames[0], frames[-1]], scale=[0.0, 0.0])


# --------------------------------------------------------------------------
# 6. NLA wiring for export
# --------------------------------------------------------------------------
ACTION_ORDER = [ACT_PRESENT, ACT_WORK, ACT_THINK, ACT_GREET, ACT_TEA, ACT_IDLE]


def wire_nla(ob):
    """Give every animated object the same per-action NLA tracks as the rig."""
    ad = ob.animation_data or ob.animation_data_create()
    ad.action = None
    for t in list(ad.nla_tracks):
        ad.nla_tracks.remove(t)
    for name in ACTION_ORDER:
        act = bpy.data.actions[name]
        slot = next((s for s in act.slots if s.name_display == ob.name), None)
        if slot is None:
            # object not used by this action: keep it hidden (props) / static
            continue
        tr = ad.nla_tracks.new()
        tr.name = name
        st = tr.strips.new(name, int(act.frame_range[0]), act)
        st.action_slot = slot
        st.extrapolation = "HOLD"
        tr.mute = name != ACT_IDLE


# --------------------------------------------------------------------------
# tea solver: makes the fingers really meet the handle and the rim the mouth
# --------------------------------------------------------------------------
CUP_HANDLE = Vector((0.086, 0.0, 0.048))   # cup-local
CUP_RIM = Vector((-0.045, 0.0, 0.088))      # far side of rim, cup-local
MOUTH = Vector((0.0, -0.455, 1.865))        # just under the moustache (rest space)
GRAB_FRAMES = (72, 80, 262, 270)
SIP_FRAMES = (150, 200)
LIFT_FRAMES = (126, 228)


def _tea_matrices(frames, hands):
    saucer_m = [hm @ Matrix.Translation((0, 0.085 * HAND_SCALE, 0.024)) for hm in hands["R"]]
    cup_rest = []
    for sm in saucer_m:
        z = sm.to_3x3().col[2].normalized()
        x = Vector((1, 0, 0)) - z * z.x
        x.normalize()
        y = z.cross(x)
        rot = Matrix((x, y, z)).transposed().to_4x4()
        cup_rest.append(Matrix.Translation(sm.translation + z * 0.012) @ rot)
    grab_i, release_i = frames.index(80), frames.index(262)
    rel = hands["L"][grab_i].inverted() @ cup_rest[grab_i]
    cup_m = []
    for i, f in enumerate(frames):
        held = hands["L"][i] @ rel
        if i < grab_i:
            cup_m.append(cup_rest[i])
        elif i < release_i:
            cup_m.append(held)
        else:
            t = smooth((i - release_i) / 6)
            la, qa, _ = held.decompose()
            lb, qb, _ = cup_rest[i].decompose()
            cup_m.append(Matrix.LocRotScale(la.lerp(lb, t), qa.slerp(qb, t), None))
    return saucer_m, cup_rest, cup_m


def _to_chest_rest(f, delta):
    rig = rig_obj()
    bpy.context.scene.frame_set(f)
    chest = rig.pose.bones["chest"].matrix @ rest_local(rig, "chest").inverted()
    return chest.to_3x3().inverted() @ delta


def _pinch_point(f):
    rig = rig_obj()
    tea = bpy.data.actions[ACT_TEA]
    ad = rig.animation_data
    ad.action = tea
    ad.action_slot = next(s for s in tea.slots if s.name_display == "Winston_Rig")
    bpy.context.scene.frame_set(f)
    pb = rig.pose.bones
    p = (pb["index_2.L"].head + pb["thumb_2.L"].tail) / 2
    ad.action = None
    return rig.matrix_world @ p


def solve_tea(spec):
    keys = {k.frame: k for k in spec["L"]}
    frames, hands = bake_arms(ACT_TEA, spec)
    # pass 1: move the grip onto the handle
    saucer_m, cup_rest, _ = _tea_matrices(frames, hands)
    handle = cup_rest[frames.index(80)] @ CUP_HANDLE
    shift = _to_chest_rest(80, handle - _pinch_point(80))
    for fr in GRAB_FRAMES:
        keys[fr].pos += shift
    frames, hands = bake_arms(ACT_TEA, spec)
    # pass 2: bring the rim to the mouth while sipping
    for _ in range(2):
        _, _, cup_m = _tea_matrices(frames, hands)
        i = frames.index(175)
        mouth_w = rig_obj().matrix_world @ MOUTH
        shift = _to_chest_rest(175, mouth_w - cup_m[i] @ CUP_RIM)
        for fr in SIP_FRAMES:
            keys[fr].pos += shift
        for fr in LIFT_FRAMES:
            keys[fr].pos += shift * 0.6
        frames, hands = bake_arms(ACT_TEA, spec)
    saucer_m, cup_rest, cup_m = _tea_matrices(frames, hands)
    return frames, saucer_m, cup_m



# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(open_source=True, export=True, save=True):
    """open_source=False when the source file is already open (live sessions)."""
    global REST_WRIST_L, REST_POLE_L
    if open_source:
        bpy.ops.wm.open_mainfile(filepath=str(SOURCE))
    rig = rig_obj()
    fix_rig()
    REST_WRIST_L = rig.data.bones["hand.L"].head_local.copy()
    REST_POLE_L = rig.data.bones["pole_elbow.L"].head_local.copy()

    # mute NLA while baking
    for t in rig.animation_data.nla_tracks:
        t.mute = True

    build_hands()

    props_coll = bpy.data.collections["Winston_Props"]
    actions = {n: bpy.data.actions[n] for n in ACTION_ORDER}

    # remove the old flat console + highlight + saucer stand
    for name in ("Prop_Console", "Prop_ConsoleHover", "Prop_ConsoleLight1", "Prop_ConsoleLight2",
                 "Prop_ConsoleLight3", "Prop_PresentHighlight", "Prop_SaucerSupport"):
        ob = bpy.data.objects.get(name)
        if ob:
            bpy.data.objects.remove(ob, do_unlink=True)
    for act in actions.values():
        for slot in list(act.slots):
            if slot.name_display in ("Prop_Console", "Prop_ConsoleHover", "Prop_ConsoleLight1",
                                     "Prop_ConsoleLight2", "Prop_ConsoleLight3",
                                     "Prop_PresentHighlight", "Prop_SaucerSupport"):
                act.slots.remove(slot)

    typewriter, carriage, paper = build_typewriter(props_coll)
    board = build_board(props_coll)

    # --- arms ---
    bake_arms(ACT_IDLE, spec_idle())
    bake_arms(ACT_PRESENT, spec_present())
    bake_arms(ACT_WORK, spec_work(), extra=typing_offset)
    bake_arms(ACT_THINK, spec_think())
    bake_arms(ACT_GREET, spec_greet())
    tea_spec = spec_tea()

    # --- typewriter: pops in as the hands arrive, out when they leave ---
    work = actions[ACT_WORK]
    wf = frames_of(work)
    tw_scale = pop_values(wf, 8, 266)
    key_object(work, typewriter, wf, scale=tw_scale)
    car_x = []
    for f in wf:
        if f < 36:
            x = -0.11
        elif f < 146:
            x = -0.11 + 0.20 * ((f - 36) / 110)
        elif f < 158:
            x = 0.09
        elif f < 172:
            x = 0.09 - 0.20 * smooth((f - 158) / 14)
        elif f < 186:
            x = -0.11
        elif f <= 258:
            x = -0.11 + 0.14 * ((f - 186) / 72)
        else:
            x = 0.03 - 0.14 * smooth((f - 258) / 30)
        # little step per keystroke
        if 36 <= f <= 258 and not 146 <= f < 186:
            x += -0.004 * smooth((f % 7) / 2)
        car_x.append(x)
    paper_z = [0.0 if f < 165 else 0.025 * smooth((f - 165) / 8) for f in wf]
    tw_basis = typewriter.matrix_basis.copy()
    car_m, paper_m = [], []
    for x, z, sc in zip(car_x, paper_z, tw_scale):
        # scale around the typewriter origin so the parts pop as one object
        base = tw_basis @ Matrix.Diagonal((max(sc, 1e-4),) * 3 + (1,))
        car_m.append(base @ Matrix.Translation(CARRIAGE_OFFSET + V(x, 0, 0)))
        paper_m.append(base @ Matrix.Translation(CARRIAGE_OFFSET + V(x, 0, z)))
    key_object(work, carriage, wf, matrices=car_m, scale=tw_scale)
    key_object(work, paper, wf, matrices=paper_m, scale=tw_scale)
    for act in actions.values():
        if act is not work:
            for ob in (typewriter, carriage, paper):
                hide_in_action(act, ob)

    # --- presentation board ---
    pres = actions[ACT_PRESENT]
    pf = frames_of(pres)
    key_object(pres, board, pf, scale=pop_values(pf, 24, 196, 14, 12))
    for act in actions.values():
        if act is not pres:
            hide_in_action(act, board)

    # --- tea: saucer rides on the right palm, cup on saucer / in left hand ---
    tea = actions[ACT_TEA]
    cup, saucer = bpy.data.objects["Prop_Teacup"], bpy.data.objects["Prop_Saucer"]
    steams = [bpy.data.objects[f"Prop_Steam{i}"] for i in (1, 2, 3)]
    tea_frames, saucer_m, cup_m = solve_tea(tea_spec)
    vis = pop_values(tea_frames, 28, 300, 12, 10)
    key_object(tea, saucer, tea_frames, scale=vis, matrices=saucer_m)
    key_object(tea, cup, tea_frames, scale=vis, matrices=cup_m)
    # steam rises from the cup, upright
    for j, st in enumerate(steams):
        bag, _ = channelbag(tea, st.name)
        sc = bag.fcurves.find("scale", index=0)
        base = [sc.evaluate(f) if sc else 1.0 for f in tea_frames]
        sipping = [0.25 if 128 <= f <= 222 else 1.0 for f in tea_frames]
        locs = [m.translation + Vector(((j - 1) * 0.025, 0, 0.1)) for m in cup_m]
        key_object(tea, st, tea_frames, scale=[b * v * s for b, v, s in zip(base, vis, sipping)])
        st.rotation_mode = "QUATERNION"
        key_object(tea, st, tea_frames, loc=locs)
        for i in range(4):
            write_curve(bag, "rotation_quaternion", i, [tea_frames[0]], [Quaternion()[i]])

    # --- export wiring ---
    for ob in bpy.data.objects:
        if ob.type in ("MESH", "ARMATURE") and any(
            any(s.name_display == ob.name for s in a.slots) for a in actions.values()
        ):
            wire_nla(ob)
    for act in actions.values():
        act.use_cyclic = True
        act.use_frame_range = True

    # leave the file showing the working animation
    rig.data.pose_position = "POSE"
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 301
    if save:
        bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND))
    if export:
        export_glb()
    print("done:", OUT_BLEND, OUT_GLB)


def export_glb():
    props = bpy.ops.export_scene.gltf.get_rna_type().properties
    kw = dict(filepath=str(OUT_GLB), export_format="GLB", export_animations=True,
              export_skins=True, export_morph=True, export_force_sampling=True, export_yup=True)
    if "export_animation_mode" in props:
        kw["export_animation_mode"] = "NLA_TRACKS"
    if "export_frame_range" in props:
        kw["export_frame_range"] = False
    if "export_apply" in props:
        kw["export_apply"] = False
    bpy.ops.export_scene.gltf(**kw)


if __name__ == "__main__":
    # From the Scripting tab: open Winston_animated_clean.blend first, then run.
    main(open_source=not bpy.data.filepath or Path(bpy.data.filepath).resolve() != SOURCE.resolve())
