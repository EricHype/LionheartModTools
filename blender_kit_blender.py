"""Runs inside Blender for blender_kit.py make:  blender -b --factory-startup -P blender_kit_blender.py -- spec.json

spec: {"out": .blend path, "fps": 30, "readme": text, "clips": [{"name", "frames", "markers": [[frame, label]]}],
       "template": glTF of the creature (game axes: Z up), or "rig": the artist's glTF (Blender's own axes)}

The creature stands up in Blender either way (Z up, facing -Y), so the artist exports with +Y Up unticked and the file
comes out in the game's axes. A template glTF is in game axes already, which Blender's importer reads as Y up, so it
is turned -90 degrees about X and the turn applied.
"""
import json
import math
import sys

import bpy

spec = json.load(open(sys.argv[sys.argv.index("--") + 1]))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.fps = spec["fps"]
scene.render.fps_base = 1.0

src = spec.get("template") or spec["rig"]
bpy.ops.import_scene.gltf(filepath=src)
arm = next((o for o in scene.objects if o.type == "ARMATURE"), None)
if arm is None:
    raise SystemExit("KIT-FAIL the file has no armature")

if spec.get("template"):
    for o in [o for o in scene.objects if o.parent is None]:
        o.rotation_mode = "XYZ"
        o.rotation_euler[0] += math.radians(-90)
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)

if arm.animation_data is None:
    arm.animation_data_create()
ad = arm.animation_data
existing = {a.name.lower(): a for a in bpy.data.actions}


def rest_keys(act, frames):
    """Key every bone at rest on the first and last frame, so the action exports and loops."""
    ad.action = act
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.scale = (1, 1, 1)
        for f in (0, frames):
            pb.keyframe_insert("location", frame=f)
            pb.keyframe_insert("rotation_quaternion", frame=f)
            pb.keyframe_insert("scale", frame=f)


made = []
stashed = {s.action.name for t in ad.nla_tracks for s in t.strips if s.action}
for c in spec["clips"]:
    act = existing.get(c["name"].lower())
    if act is None:
        act = bpy.data.actions.new(c["name"])
        rest_keys(act, c["frames"])
    act.name = c["name"]
    act.use_fake_user = True
    act.use_frame_range = True
    act.frame_start, act.frame_end = 0, c["frames"]
    for m in list(act.pose_markers):
        act.pose_markers.remove(m)
    for frame, label in c["markers"]:
        act.pose_markers.new(label).frame = frame
    if act.name not in stashed:                  # the exporter's Actions mode finds actions through NLA tracks
        ad.action = act
        track = ad.nla_tracks.new()
        track.name = act.name
        track.strips.new(act.name, 0, act)
        track.mute = True
    made.append(act.name)

ad.action = bpy.data.actions[made[0]]
scene.frame_start, scene.frame_end = 0, spec["clips"][0]["frames"]
text = bpy.data.texts.new("READ ME")
text.write(spec["readme"])
bpy.ops.wm.save_as_mainfile(filepath=spec["out"])
print("KIT-OK " + json.dumps({"out": spec["out"], "actions": made, "bones": len(arm.pose.bones)}))
