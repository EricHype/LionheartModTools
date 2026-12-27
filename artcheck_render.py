"""Blender side of artcheck.py: render creatures standing in their Idle pose, from the game's camera, at one fixed
world-units-per-pixel so their sizes compare.

    blender -b --factory-startup -P artcheck_render.py -- jobs.json

jobs.json: {"px_per_unit": float, "supersample": int, "elevation": deg, "azimuth": deg,
            "jobs": [{"gltf": path, "out": png path, "scaling": float}, ...]}

gr2_to_gltf.py writes the game's raw Z-up axes into the glTF, which Blender's importer takes as Y-up, so each model
is turned -90 degrees about X to stand it up; it then faces Blender -Y, like the game's -Y front. The camera is
orthographic, `elevation` degrees above the ground, `azimuth` degrees round from straight in front. Workbench studio
light with texture colour: the same flat light on every creature, so the comparison is between the textures and
shapes, not the light. Each output is an RGBA PNG on a transparent background, `supersample` times the game size.
"""
import json
import math
import sys

import bpy
import mathutils

args = sys.argv[sys.argv.index("--") + 1:]
spec = json.load(open(args[0]))
ppu = spec["px_per_unit"] * spec["supersample"]
elev, azim = math.radians(spec["elevation"]), math.radians(spec["azimuth"])
view = mathutils.Vector((math.sin(azim) * math.cos(elev), -math.cos(azim) * math.cos(elev), math.sin(elev)))

for job in spec["jobs"]:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "TEXTURE"
    scene.render.film_transparent = True
    scene.view_settings.view_transform = "Standard"
    bpy.ops.import_scene.gltf(filepath=job["gltf"])
    s = float(job.get("scaling") or 1.0)
    for o in scene.objects:
        if o.parent is None:
            o.matrix_world = (mathutils.Matrix.Scale(s, 4) @ mathutils.Matrix.Rotation(-math.pi / 2, 4, "X")
                              @ o.matrix_world)
    arm = next((o for o in scene.objects if o.type == "ARMATURE"), None)
    want = (job.get("action") or "idle").lower()          # a job may name another action and a point in it ("at")
    acts = sorted(bpy.data.actions, key=lambda a: (not a.name.lower().startswith(want), a.name))
    pose = "rest"
    if arm and acts:
        act = acts[0]
        arm.animation_data_create()
        arm.animation_data.action = act
        if hasattr(arm.animation_data, "action_slot") and getattr(act, "slots", None):
            arm.animation_data.action_slot = act.slots[0]
        f0, f1 = act.frame_range
        scene.frame_set(int(round(f0 + (f1 - f0) * float(job.get("at", 0.0)))))
        pose = act.name
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in scene.objects:
        if o.type == "MESH":
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            pts += [ev.matrix_world @ v.co for v in me.vertices]
            ev.to_mesh_clear()
    if not pts:
        print("ARTCHECK-FAIL", job["out"], "no mesh")
        continue
    lo = mathutils.Vector([min(p[k] for p in pts) for k in range(3)])
    hi = mathutils.Vector([max(p[k] for p in pts) for k in range(3)])
    centre = (lo + hi) / 2
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    cam.location = centre + view * (hi - lo).length * 3
    cam.rotation_euler = (-view).to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_end = (hi - lo).length * 10
    # the projected extent, so the frame fits the creature at a fixed pixels-per-unit
    rot = cam.rotation_euler.to_matrix().transposed()
    xs = [(rot @ (p - centre)).x for p in pts]
    ys = [(rot @ (p - centre)).y for p in pts]
    w = 2 * max(abs(min(xs)), abs(max(xs))) * 1.08 + 4 / ppu
    h = 2 * max(abs(min(ys)), abs(max(ys))) * 1.08 + 4 / ppu
    rx, ry = max(8, math.ceil(w * ppu)), max(8, math.ceil(h * ppu))
    scene.render.resolution_x, scene.render.resolution_y = rx, ry
    cam.data.ortho_scale = max(rx, ry) / ppu
    scene.render.filepath = job["out"]
    bpy.ops.render.render(write_still=True)
    print("ARTCHECK-OK", json.dumps({"out": job["out"], "pose": pose, "height_units": hi.z - lo.z,
                                     "size": [rx, ry]}))
