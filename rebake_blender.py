"""Blender side of rebake.py: rebuild a generated mesh as one clean surface with a few big UV islands and bake its
texture across. Run by rebake.py, not by hand:

    blender -b -P rebake_blender.py -- JOB.json

JOB.json: {"src": "in.glb", "out": "out.gltf", "voxel": 0.012, "tris": 750, "size": 1024,
           "arm": 0.17, "head": 0.82, "leg": 0.45}

1. voxel-remesh a copy of the source (watertight and manifold, where text-to-3D meshes are cracked shells), drop the
   specks, decimate it to `tris` triangles;
2. mark seams between body parts on the T-posed mesh (head, torso, two arms, two legs; front and back of each),
   unwrap, pack;
3. bake the source's base colour onto the copy, surface to surface (emission, selected to active);
4. export the copy alone as out.gltf + .bin + .png.

Prints `REBAKE-OK {json}` with the mesh and UV numbers, or `REBAKE-FAIL message`.
"""
import json
import os
import sys
import traceback

import bpy
import bmesh

MARGIN = 0.01                 # UV island margin, as a share of the texture side


def activate(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


def mesh_report(o) -> dict:
    bm = bmesh.new()
    bm.from_mesh(o.data)
    r = dict(verts=len(bm.verts), tris=sum(len(f.verts) - 2 for f in bm.faces),
             open_edges=sum(1 for e in bm.edges if len(e.link_faces) == 1),
             nonmanifold=sum(1 for e in bm.edges if len(e.link_faces) > 2))
    bm.free()
    return r


def drop_specks(me, share=0.02) -> tuple[int, int]:
    """Delete connected pieces with fewer than share of the vertices. -> (pieces, vertices dropped)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    seen, comps = set(), []
    for v in bm.verts:
        if v.index in seen:
            continue
        st, comp = [v], []
        seen.add(v.index)
        while st:
            x = st.pop()
            comp.append(x)
            for e in x.link_edges:
                o = e.other_vert(x)
                if o.index not in seen:
                    seen.add(o.index)
                    st.append(o)
        comps.append(comp)
    drop = [v for c in comps if len(c) < share * len(bm.verts) for v in c]
    bmesh.ops.delete(bm, geom=drop, context="VERTS")
    bm.to_mesh(me)
    bm.free()
    return len(comps), len(drop)


def islands(me, layer) -> dict:
    """UV islands as artcheck.py counts them, and the share of UV area in islands of 2% or more."""
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv[layer]
    parent = list(range(len(bm.faces)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    seen, area = {}, [0.0] * len(bm.faces)
    for f in bm.faces:
        pts = [lp[uv].uv.copy() for lp in f.loops]
        for i in range(1, len(pts) - 1):
            a, b, c = pts[0], pts[i], pts[i + 1]
            area[f.index] += abs((b.x - a.x) * (c.y - a.y) - (c.x - a.x) * (b.y - a.y)) / 2
        for lp in f.loops:
            k = (lp.vert.index, round(lp[uv].uv.x, 5), round(lp[uv].uv.y, 5))
            if k in seen:
                parent[find(f.index)] = find(seen[k])
            else:
                seen[k] = f.index
    tot = {}
    for f in bm.faces:
        r = find(f.index)
        tot[r] = tot.get(r, 0.0) + area[f.index]
    s = sum(tot.values()) or 1.0
    bm.free()
    return dict(islands=len(tot), big_share=round(sum(a for a in tot.values() if a >= 0.02 * s) / s, 3))


def mark_seams(me, arm, head, leg) -> dict:
    """Seams between body parts. Parts by face centre: |x| beyond arm (share of width) is an arm, above head (share
    of height) the head, below leg a leg, the rest torso; each split front/back at the part's median depth."""
    bm = bmesh.new()
    bm.from_mesh(me)
    xs = [v.co.x for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
    w, h, cx = x1 - x0, z1 - z0, (x0 + x1) / 2
    part = {}
    for f in bm.faces:
        c = f.calc_center_median()
        u, t = (c.x - cx) / w, (c.z - z0) / h
        if abs(u) > arm:
            part[f.index] = "armL" if u > 0 else "armR"
        elif t > head:
            part[f.index] = "head"
        elif t < leg:
            part[f.index] = "legL" if u > 0 else "legR"
        else:
            part[f.index] = "torso"
    depth = {}
    for f in bm.faces:
        depth.setdefault(part[f.index], []).append(f.calc_center_median().y)
    mid = {p: sorted(v)[len(v) // 2] for p, v in depth.items()}
    cls = {f.index: part[f.index] + ("F" if f.calc_center_median().y < mid[part[f.index]] else "B")
           for f in bm.faces}
    for e in bm.edges:
        fs = e.link_faces
        e.seam = len(fs) == 2 and cls[fs[0].index] != cls[fs[1].index]
    bm.to_mesh(me)
    bm.free()
    counts = {}
    for p in part.values():
        counts[p] = counts.get(p, 0) + 1
    return counts


def run(job: dict) -> dict:
    voxel, out = float(job.get("voxel", 0.012)), os.path.abspath(job["out"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=job["src"])
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if len(meshes) != 1:
        raise ValueError(f"the source has {len(meshes)} meshes; join them into one first")
    src = meshes[0]
    if not src.data.materials or not any(n.type == "TEX_IMAGE" for n in src.data.materials[0].node_tree.nodes):
        raise ValueError("the source mesh has no base-colour image to bake")
    report = {"source": mesh_report(src)}

    # 1. clean copy
    activate(src)
    bpy.ops.object.duplicate()
    ob = bpy.context.active_object
    ob.name = os.path.splitext(os.path.basename(out))[0]
    me = ob.data
    for lay in list(me.uv_layers):
        me.uv_layers.remove(lay)
    me.materials.clear()
    rm = ob.modifiers.new("remesh", "REMESH")
    rm.mode = "VOXEL"
    rm.voxel_size = voxel
    rm.use_smooth_shade = True
    bpy.ops.object.modifier_apply(modifier="remesh")
    report["remeshed"] = mesh_report(ob)
    report["pieces"], report["dropped_verts"] = drop_specks(me)
    now = mesh_report(ob)["tris"]
    dm = ob.modifiers.new("decimate", "DECIMATE")
    dm.decimate_type = "COLLAPSE"
    dm.ratio = min(1.0, int(job.get("tris", 750)) / max(1, now))
    dm.use_collapse_triangulate = True
    bpy.ops.object.modifier_apply(modifier="decimate")
    activate(ob)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.quads_convert_to_tris()
    bpy.ops.object.mode_set(mode="OBJECT")
    report["mesh"] = mesh_report(ob)

    # 2. seams, unwrap, pack
    report["parts"] = mark_seams(me, float(job.get("arm", 0.17)), float(job.get("head", 0.82)),
                                 float(job.get("leg", 0.45)))
    me.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="CONFORMAL", margin=MARGIN)
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(margin=MARGIN, rotate=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    report["uv"] = islands(me, "UVMap")

    # 3. bake the source's base colour onto the copy
    nt = src.data.materials[0].node_tree
    simg = next(n for n in nt.nodes if n.type == "TEX_IMAGE")
    emit = nt.nodes.new("ShaderNodeEmission")
    nt.links.new(simg.outputs["Color"], emit.inputs["Color"])
    nt.links.new(emit.outputs["Emission"], next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL").inputs["Surface"])
    size = int(job.get("size", 1024))
    img = bpy.data.images.new(ob.name, size, size, alpha=False)
    mat = bpy.data.materials.new(ob.name)
    mat.use_nodes = True
    mt = mat.node_tree
    tex = mt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    mt.links.new(tex.outputs["Color"], next(n for n in mt.nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"])
    mt.nodes.active = tex
    me.materials.append(mat)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 4
    sc.cycles.device = "CPU"
    bk = sc.render.bake
    bk.use_selected_to_active = True
    bk.cage_extrusion = voxel * 2
    bk.max_ray_distance = voxel * 6
    bk.margin = max(4, size // 8)
    bk.margin_type = "EXTEND"
    bpy.ops.object.select_all(action="DESELECT")
    src.select_set(True)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.bake(type="EMIT")
    png = os.path.splitext(out)[0] + ".png"
    img.filepath_raw = png
    img.file_format = "PNG"
    img.save()

    # 4. export the copy alone
    bpy.data.objects.remove(src)
    activate(ob)
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLTF_SEPARATE", use_selection=True,
                              export_texcoords=True, export_normals=True, export_materials="EXPORT",
                              export_image_format="AUTO", export_yup=True, export_animations=False,
                              export_skins=False)
    report["out"] = out
    return report


if __name__ == "__main__":
    try:
        job = json.load(open(sys.argv[sys.argv.index("--") + 1]))
        print("REBAKE-OK " + json.dumps(run(job)), flush=True)
    except Exception as e:                      # noqa: BLE001  (reported to rebake.py)
        traceback.print_exc()
        print(f"REBAKE-FAIL {e}", flush=True)
