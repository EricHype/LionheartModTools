"""Run inside Blender on the wolf's kit: duplicate Howl as Roar, rear it up onto its hind legs on top of the howl,
and export the kit as a modder would (glTF, +Y Up unticked, animation mode Actions).

    python blender_kit.py make "Characters/Monsters/Own/Sound Test Wolf" wolf_kit.blend --mod <mod>
    blender -b wolf_kit.blend -P examples/wolf_roar/roar_blender.py -- roar.gltf

then Add an animation... (Model card) with roar.gltf, animation Roar, like Howl. The rear-up is a turn about the axis
across the wolf's body, keyed on Bip01 on top of the howl's own pose: in a pose bone's rest frame R that is
R^-1 q R, as examples/serpent/animate_kit.py does.

Proven in game 2026-12-27: the first animation made in Blender and exported with Blender's own exporter to go through
Add an animation. Set to play on sight, the test wolf reared up and howled once as it noticed the player, then
attacked; the user watched it.
"""
import math
import sys

import bpy
from mathutils import Quaternion, Vector

out = sys.argv[sys.argv.index("--") + 1]
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
ad = arm.animation_data
howl = bpy.data.actions["Howl"]
roar = howl.copy()
roar.name = "Roar"
roar.use_fake_user = True
ad.action = roar
fps = bpy.context.scene.render.fps
frames = int(roar.frame_range[1])

root = arm.pose.bones["Bip01"]
names = [b.name for b in arm.pose.bones]
head_name = next(n for n in names if n.lower().endswith("head"))
print("ROAR bones", len(names), "head", head_name, "frames", frames)

# which way it faces, and the axis across its body, in the armature's rest pose
rest_root = arm.data.bones["Bip01"].head_local
rest_head = arm.data.bones[head_name].head_local
fwd = Vector((rest_head.x - rest_root.x, rest_head.y - rest_root.y, 0)).normalized()
side = Vector((0, 0, 1)).cross(fwd).normalized()
# the sign that lifts the head: try a small turn about `side` and keep the one that raises it
up_sign = 1 if (Quaternion(side, 0.3) @ (rest_head - rest_root)).z > (rest_head - rest_root).z else -1
R = arm.data.bones["Bip01"].matrix_local.to_quaternion()
Rinv = R.inverted()
peak, lift = math.radians(40) * up_sign, 18.0

bpy.context.scene.frame_start, bpy.context.scene.frame_end = 0, frames
for f in range(frames + 1):
    bpy.context.scene.frame_set(f)          # the howl's own pose at this frame
    t = f / frames
    k = math.sin(math.pi * min(1.0, t * 1.4)) if t < 1 / 1.4 else 0.0   # up, hold, back down before the end
    q = root.rotation_quaternion.copy()
    loc = root.location.copy()
    turn = Quaternion(side, peak * k)
    root.rotation_mode = "QUATERNION"
    root.rotation_quaternion = (Rinv @ turn @ R) @ q
    root.location = loc + Rinv @ Vector((0, 0, lift * k))
    root.keyframe_insert("rotation_quaternion", frame=f)
    root.keyframe_insert("location", frame=f)

bpy.ops.export_scene.gltf(filepath=out, export_format="GLTF_SEPARATE", export_yup=False,
                          export_animation_mode="ACTIONS")
print("ROAR-OK", [a.name for a in bpy.data.actions])
