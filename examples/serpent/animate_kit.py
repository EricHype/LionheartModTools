"""Animate a Blender kit from code, as an artist would by hand: the serpent's motion keyed into each action.

    python blender_kit.py make "Characters/Monsters/Undead/Ghoul Male" kit.blend --rig serpent_rig.glb
    blender -b kit.blend -P examples/serpent/animate_kit.py -- animated.blend

then export animated.blend as the kit's READ ME says. Every clip of build_serpent.py whose name is an action in the
kit is keyed frame by frame over the action's own length (the template's), so the strike lands where the kit's
STRIKE marker is. build_serpent's rotations are about the world axes at each bone; a Blender pose bone's rotation is
in that bone's rest frame R, so each is keyed as R^-1 q R.

Proven in game 2026-12-26: built through the enemy editor's import on the Ghoul Male, it was summoned and hit the
player for 4 and 10.
"""
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import build_serpent as s  # noqa: E402

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
ad = arm.animation_data
fps = bpy.context.scene.render.fps
done = []
for act in bpy.data.actions:
    if act.name not in s.CLIPS:
        continue
    ad.action = act
    frames = int(act.frame_range[1])
    dur = frames / fps
    for f in range(frames + 1):
        p, drop = s.pose(act.name, dur * f / frames, dur)
        for pb in arm.pose.bones:
            if pb.name not in p:
                continue
            R = pb.bone.matrix_local.to_quaternion()
            x, y, z, w = s.rotation(p[pb.name])
            pb.rotation_mode = "QUATERNION"
            pb.rotation_quaternion = R.inverted() @ Quaternion((w, x, y, z)) @ R
            pb.keyframe_insert("rotation_quaternion", frame=f)
            if pb.name == "Bip01":
                pb.location = R.inverted() @ Vector(s.root(act.name, dur * f / frames, dur, drop))
                pb.keyframe_insert("location", frame=f)
    done.append(act.name)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
print("ANIMATED", done)
