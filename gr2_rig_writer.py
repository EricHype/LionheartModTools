"""Write a creature with its own skeleton: a rigged glTF (armature, skinned mesh, animations) onto a shipped creature.

gr2_mesh_writer.py and gr2_anim_writer.py work on a shipped skeleton. This writes a new one: any number of bones, any
names and hierarchy, any rest pose. The shipped model is only the container (materials, texture, file layout).

    python gr2_rig_writer.py model <template.MODEL.GR2> <rig.glb> <out.MODEL.GR2>
    python gr2_rig_writer.py build "Characters/Monsters/Animals/Bear Cub" "Characters/Monsters/Animals/Tailbear" \\
        rig.glb --mod mods/tailbear

`build` writes the model, one clip per template clip, their sidecars and a manifest, under
`Models3D/Rigged/<name>`; every template clip needs a glTF animation of the same name (case ignored), because the game
asks for clips by name (a creature with no Death clip would break). `--map NEW=OLD` takes a clip's sidecar from a
differently named template clip.

What the engine requires of a skeleton (2026-12-22, from Lionheart.exe and all 260 shipped character models):
    exactly one root bone, named Bip01: the engine reads the Bip01 track of every clip for movement ("Granny wrapper
    could not find the transformation track it was looking for (usually 'Bip01')"), and all 220 animated skeletons
    have it as their first bone and only root
    any bone a script names: ability cans and skills name a launch bone (`Parents Bone Launch Location`, mostly
    `Bip01 R Hand`, also L Hand, Head, HeadNub, R Foot), and the game reports a bone it cannot find; keep those names
    or edit the can. `Bip01 HeadNub` is in the exe too, but 160 of 260 models lack it, so it is optional
Parents come before children (as in every shipped skeleton). A bone record is 156 bytes: Name, ParentIndex,
Transform (flags, position, orientation, scale-shear), InverseWorldTransform, LightInfo, CameraInfo, ExtendedData.

The bind pose comes from the skin's inverse bind matrices, the matrices the mesh was skinned against. The template's
InitialPlacement is kept and the root's local transform is placed under it, so a shipped skeleton exported by
gr2_to_gltf.py and written back is unchanged.
"""
from __future__ import annotations

import argparse
import struct
import sys
import zipfile
from pathlib import Path

import gr2_format as gf
import model_manifest as mm
from gltf_to_gr2 import decompose_matrix4_colmajor, read_accessor, read_gltf_or_glb
from gr2_anim_writer import add_string, write_clip
from gr2_mesh_writer import Gr2Doc, mesh_from_gltf, replace_mesh, skeleton_bones
from gr2_to_gltf import field, _group_repeated_records
from scale_model import _mat4_from_transform, _mat4_inverse_affine, _mat4_mul, _mat4_to_flat_colmajor

E = "<"
BONE_SIZE = 156
BONE_FIELDS = ["Name", "ParentIndex", "Transform", "InverseWorldTransform", "LightInfo", "CameraInfo", "ExtendedData"]
IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def _rowmajor(colmajor: list[float]) -> list[list[float]]:
    return [[colmajor[c * 4 + r] for c in range(4)] for r in range(4)]


# ---------------------------------------------------------------------------
# glTF skin -> bones
# ---------------------------------------------------------------------------

def gltf_skeleton(gltf: dict, bin_data: bytes) -> list[dict]:
    """-> [{'name', 'parent' (index in this list), 'world' (row-major bind matrix)}], parents first."""
    used = {n["skin"] for n in gltf["nodes"] if "skin" in n and "mesh" in n}
    if len(used) != 1:
        raise ValueError(f"the glTF must have exactly one skin used by its meshes; it has {len(used)}")
    skin = gltf["skins"][used.pop()]
    joints = skin["joints"]
    if "inverseBindMatrices" not in skin:
        raise ValueError("the skin has no inverse bind matrices")
    ibms = read_accessor(gltf, bin_data, skin["inverseBindMatrices"])
    names = [gltf["nodes"][j].get("name", "") for j in joints]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup or "" in names:
        raise ValueError(f"bone names must be unique and non-empty: {dup or 'an unnamed joint'}")
    node_parent = {c: i for i, n in enumerate(gltf["nodes"]) for c in n.get("children", [])}
    jset = set(joints)

    def joint_parent(j):
        p = node_parent.get(j)
        while p is not None and p not in jset:
            p = node_parent.get(p)
        return p
    parent_of = {j: joint_parent(j) for j in joints}
    roots = [j for j in joints if parent_of[j] is None]
    if len(roots) != 1 or gltf["nodes"][roots[0]].get("name") != "Bip01":
        raise ValueError(f"the skeleton needs exactly one root bone, named Bip01 (the engine reads its track for "
                         f"movement); roots are {[gltf['nodes'][r].get('name') for r in roots]}")
    children = {j: [c for c in joints if parent_of[c] == j] for j in joints}
    order = []
    stack = [roots[0]]
    while stack:                                  # depth first, glTF joint order among siblings
        j = stack.pop()
        order.append(j)
        stack += reversed(children[j])
    world = {j: _mat4_inverse_affine(_rowmajor(list(m))) for j, m in zip(joints, ibms)}
    index = {j: i for i, j in enumerate(order)}
    return [{"name": gltf["nodes"][j].get("name"), "parent": -1 if parent_of[j] is None else index[parent_of[j]],
             "world": world[j], "node": j} for j in order]


def _flags(t, q, ss, eps=1e-5) -> int:
    f = 0
    if any(abs(x) > eps for x in t):
        f |= 1
    if any(abs(a - b) > eps for a, b in zip(q, (0.0, 0.0, 0.0, 1.0))):
        f |= 2
    if any(abs(ss[r][c] - (1.0 if r == c else 0.0)) > eps for r in range(3) for c in range(3)):
        f |= 4
    return f


def bone_records(skel: list[dict], ip: list[list[float]]) -> list[dict]:
    """Local transforms (the root under ip) and inverse world transforms for each bone."""
    out = []
    ip_inv = _mat4_inverse_affine(ip)
    for b in skel:
        parent_world = ip if b["parent"] < 0 else skel[b["parent"]]["world"]
        local = _mat4_mul(ip_inv if b["parent"] < 0 else _mat4_inverse_affine(parent_world), b["world"])
        t, q, ss = decompose_matrix4_colmajor(_mat4_to_flat_colmajor(local))
        if q[3] < 0:
            q = tuple(-x for x in q)
        out.append({"name": b["name"], "parent": b["parent"], "flags": _flags(t, q, ss), "translation": t,
                    "rotation": q, "scale_shear": ss, "iwt": _mat4_to_flat_colmajor(_mat4_inverse_affine(b["world"]))})
    return out


def write_skeleton(doc: Gr2Doc, model, records: list[dict]) -> None:
    """Replace the model's Bones array with a new one in the same sector; the old array is left unreferenced."""
    bones_el = field(field(model, "Skeleton").value, "Bones")
    s = bones_el.data_sector_id
    old = doc.ptrs[s].get(bones_el.offset + 4)
    home = old.dst_sector if old else s
    blob = bytearray(BONE_SIZE * len(records))
    for i, r in enumerate(records):
        o = i * BONE_SIZE
        struct.pack_into(E + "i", blob, o + 4, r["parent"])
        ss = r["scale_shear"]
        struct.pack_into(E + "I3f4f9f", blob, o + 8, r["flags"], *r["translation"], *r["rotation"],
                         *ss[0], *ss[1], *ss[2])
        struct.pack_into(E + "16f", blob, o + 76, *r["iwt"])
    at = doc.append(home, bytes(blob), align=4)
    doc.set_u32(s, bones_el.offset, len(records))
    doc.point(s, bones_el.offset + 4, home, at)
    for i, r in enumerate(records):
        add_string(doc, home, at + i * BONE_SIZE, r["name"])


# ---------------------------------------------------------------------------
# model
# ---------------------------------------------------------------------------

def write_model(template: bytes, gltf: dict, bin_data: bytes) -> tuple[bytes, dict]:
    doc = Gr2Doc(template)
    models = field(doc.root, "Models").value
    if len(models) != 1:
        raise ValueError("template must hold one model, as every shipped character does")
    ip_el = field(models[0], "InitialPlacement")
    ip = _mat4_from_transform(ip_el.value) if ip_el is not None else IDENTITY
    skel = gltf_skeleton(gltf, bin_data)
    records = bone_records(skel, ip)
    write_skeleton(doc, models[0], records)
    doc = Gr2Doc(doc.to_bytes())                         # re-read so the mesh writer sees the new bones
    model = field(doc.root, "Models").value[0]
    bones = skeleton_bones(doc, model)
    skinned = [i for i, m in enumerate(gltf["meshes"])
               if any(n.get("mesh") == i and "skin" in n for n in gltf["nodes"])]
    report = {"bones": len(records), "meshes": []}
    mesh_recs = _group_repeated_records(field(model, "MeshBindings").value, ["Mesh"])
    for mb in mesh_recs:
        mesh = field(mb, "Mesh").value
        name = field(mesh, "Name").value
        gi = next((i for i in skinned if gltf["meshes"][i].get("name") == name), None)
        if gi is None and len(mesh_recs) == 1 and len(skinned) == 1:
            gi = skinned[0]                             # one mesh each side: pair them whatever the names
        if gi is None:
            need = [field(r, "BoneName").value for r in
                    _group_repeated_records(field(mesh, "BoneBindings").value, ["BoneName"])]
            missing = sorted(set(need) - set(bones))
            if missing:
                raise ValueError(f"template mesh {name!r} has no glTF mesh of that name and binds bones the new "
                                 f"skeleton lacks: {missing}")
            continue
        mats = [field(field(r, "Material").value, "Name").value
                for r in _group_repeated_records(field(mesh, "MaterialBindings").value or [], ["Material"])]
        verts, groups, indices = mesh_from_gltf(gltf, bin_data, gi, mats or [""])
        report["meshes"].append(replace_mesh(doc, mesh, bones, verts, groups, indices))
    out = doc.to_bytes()
    gf.GrannyFile.load_from_bytes(out)                   # must read back
    report["names"] = [r["name"] for r in records]
    return out, report


# ---------------------------------------------------------------------------
# a whole creature
# ---------------------------------------------------------------------------

def build(template: str, new_path: str, rig: Path, mod: Path, folder: str | None = None, dat: str | None = None,
          footprint_scale: float | None = None, clip_map: dict[str, str] | None = None,
          template_mod: Path | None = None, texture: Path | None = None) -> list[str]:
    """The template may be shipped or in a mod (template_mod, default `mod`): files are read as the game would.
    texture: a PNG for the body's diffuse texture (else the template's stays), encoded as gr2_fit.py does."""
    from gr2_fit import library
    mod = Path(mod)
    lib = library(dat, template_mod or mod)

    def read(path):
        return lib.read(path)

    gltf, bin_data = read_gltf_or_glb(rig)
    manifest = read(f"Cache/Models/{template}.mdl16")
    info = mm.describe(manifest)
    leaf = new_path.rsplit("/", 1)[1]
    folder = folder or f"Models3D/Rigged/{leaf}"
    model_leaf = info["model"].rsplit("/", 1)[1]
    out_dir = mod / "files" / "Resources" / folder
    clip_map = {k.lower(): v.lower() for k, v in (clip_map or {}).items()}
    by_name = {a.get("name", "").lower(): a.get("name") for a in gltf.get("animations", [])}
    template_clips = {a.rsplit("/", 1)[1].lower(): a for a in info["animations"]}
    wanted = {name: clip_map.get(name, name) for name in template_clips}   # template clip -> glTF animation
    missing = sorted(t for t, g in wanted.items() if g not in by_name)
    if missing:
        raise ValueError(f"the glTF has no animation for template clips {missing}; have {sorted(by_name)}. "
                         f"Name them to match, or use --map TEMPLATE=ANIMATION")
    model, rep = write_model(read(f"Resources/{info['model']}.MODEL.GR2"), gltf, bin_data)
    tex_log = []
    if texture:
        import gr2_fit
        index = gr2_fit.Template(model).texture_index()
        if index is None:
            raise ValueError("the template's body mesh has no diffuse texture to replace")
        doc = Gr2Doc(model)
        r = gr2_fit._texture(doc, index, Path(texture).read_bytes(), None)
        model = doc.to_bytes()
        tex_log.append(f"texture {index} set to {r['width']}x{r['height']} from {Path(texture).name}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{model_leaf}.MODEL.GR2").write_bytes(model)
    side = f"Resources/{info['model']}.MODEL.TXT"
    if lib.exists(side):
        (out_dir / f"{model_leaf}.MODEL.TXT").write_bytes(read(side))
    log = [f"model: {rep['bones']} bones; " + "; ".join(f"{m['mesh']} {m['vertices']} vertices, {m['triangles']} "
                                                        f"triangles" for m in rep["meshes"])] + tex_log
    for t_low, path in template_clips.items():
        a_leaf = path.rsplit("/", 1)[1]
        out, r = write_clip(read(f"Resources/{path}.ANIMATION.GR2"), gltf, bin_data, by_name[wanted[t_low]],
                            bones=rep["names"])
        (out_dir / f"{a_leaf}.ANIMATION.GR2").write_bytes(out)
        s = f"Resources/{path}.ANIMATION.TXT"
        if lib.exists(s):
            (out_dir / f"{a_leaf}.ANIMATION.TXT").write_bytes(read(s))
        log.append(f"clip {a_leaf}: {r['duration']:.2f} s from {by_name[wanted[t_low]]!r}, {r['moving']} moving "
                   f"curves" + (f", held at rest: {', '.join(r['from_rest'])}" if r["from_rest"] else ""))
    new_manifest, mlog = mm.clone(manifest, new_path, f"{folder}/{model_leaf}", folder, footprint_scale)
    mpath = mod / "files" / "Cache" / "Models" / f"{new_path}.mdl16"
    mpath.parent.mkdir(parents=True, exist_ok=True)
    mpath.write_bytes(new_manifest)
    from reproportion import register_written
    n = register_written(mod, [*out_dir.iterdir(), mpath])
    return log + mlog + ([f"mod.json: {n} files added to its list"] if n else [])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("model", help="write one MODEL.GR2")
    m.add_argument("template")
    m.add_argument("rig")
    m.add_argument("out")
    b = sub.add_parser("build", help="write a whole creature into a mod")
    b.add_argument("template", help="Characters/... path of the shipped creature to build on")
    b.add_argument("new_path", help="Characters/... path for the new creature")
    b.add_argument("rig", type=Path)
    b.add_argument("--mod", type=Path, required=True)
    b.add_argument("--folder")
    b.add_argument("--footprint-scale", type=float)
    b.add_argument("--map", action="append", default=[], metavar="TEMPLATE=ANIMATION")
    b.add_argument("--texture", type=Path, help="a PNG for the body's texture (default: keep the template's)")
    b.add_argument("--dat")
    a = ap.parse_args(argv)
    if a.cmd == "model":
        gltf, bin_data = read_gltf_or_glb(Path(a.rig))
        out, r = write_model(Path(a.template).read_bytes(), gltf, bin_data)
        Path(a.out).write_bytes(out)
        print(f"{r['bones']} bones; " + "; ".join(f"{x['mesh']}: {x['vertices']} vertices" for x in r["meshes"]))
        return
    cmap = dict(s.split("=", 1) for s in a.map)
    for line in build(a.template, a.new_path, a.rig, a.mod, a.folder, a.dat, a.footprint_scale, cmap,
                      texture=a.texture):
        print(line)


if __name__ == "__main__":
    main()
