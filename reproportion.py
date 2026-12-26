"""Make a new creature by changing a shipped one's proportions: skeleton, mesh, animations and manifest together.

A bone's position in the game comes from the animation playing, not from the skeleton: almost every bone carries a
PositionCurve in every clip (the bear's 4 clips: 106 of 124 tracks, most of them a constant equal to the bone's length).
So a skeleton edit alone is undone the moment the idle plays; that is why scaling a whole skeleton failed in game
(docs/gltf-roundtrip.md). This tool changes both, consistently:

  skeleton    each matched bone's local translation (the segment from its parent) times its factor; every
              InverseWorldTransform recomputed from InitialPlacement down the chain, as scale_model.py does
  mesh        every vertex carried to the new pose by its own skin weights:
              v' = sum(w_i * NewWorld_i * OldInverseWorld_i * v). Only translations change, so normals do not.
              Bone OBBs are recomputed in place (rigid parts include the bone origin, as all 46 shipped ones do)
  ground      the root is raised or lowered so the mesh's lowest point at the first frame of the Idle clip stays
              where it was: longer
              legs keep their feet on the floor. The skeleton stores the root under the model's InitialPlacement, but
              a clip stores it as a world placement (the bear idles with Bip01 at height 79.3), so the clips get the
              shift straight up
  animations  copies of every clip, with the same bones' PositionCurve controls times the same factor and the root's
              curve shifted by the same ground offset; frame counts are unchanged, so this patches floats in place
  manifest    a clone of the template's (model_manifest.py) naming the new model and the copied clips

Everything goes into a mod folder as new files; the template creature is untouched. Factors apply to translations
only, so this changes lengths, not thickness: a head cannot be made bigger this way (move its vertices instead).

    python reproportion.py "Characters/Monsters/Animals/Bear Cub" "Characters/Monsters/Animals/Longbear" \\
        --scale "Bip01 ? Calf=1.5" --scale "Bip01 ? Forearm=1.5" --mod mods/longbear

Bone names take fnmatch globs (`?` and `*`). Run `--bones` to list a template's skeleton.
"""
from __future__ import annotations

import argparse
import fnmatch
import struct
import sys
import zipfile
from pathlib import Path

import gr2_format as gf
import model_manifest as mm
from gr2_mesh_writer import Gr2Doc, mat4_apply, obb
from gr2_to_gltf import field, flat, _group_repeated_records
from scale_model import _mat4_from_transform, _mat4_inverse_affine, _mat4_mul, _mat4_to_flat_colmajor

BONE_FIELDS = ["Name", "ParentIndex", "Transform", "InverseWorldTransform", "LightInfo", "CameraInfo", "ExtendedData"]
E = "<"


def _bones(model):
    return _group_repeated_records(field(field(model, "Skeleton").value, "Bones").value, BONE_FIELDS)


def _apply(m, p):  # row-major 4x4 times a point
    return tuple(m[r][0] * p[0] + m[r][1] * p[1] + m[r][2] * p[2] + m[r][3] for r in range(3))


def factors_for(names: list[str], specs: list[tuple[str, float]]) -> dict[str, float]:
    out = {}
    for pattern, k in specs:
        hit = [n for n in names if fnmatch.fnmatchcase(n, pattern)]
        if not hit:
            raise ValueError(f"no bone matches {pattern!r}")
        for n in hit:
            out[n] = out.get(n, 1.0) * k
    return out


def _worlds(ip, locals_, parents):
    world = [None] * len(locals_)

    def w(i):
        if world[i] is None:
            world[i] = _mat4_mul(ip if parents[i] < 0 else w(parents[i]), locals_[i])
        return world[i]
    return [w(i) for i in range(len(locals_))]


def posed_min_z(model_raw: bytes, anim_raw: bytes) -> float:
    """The mesh's lowest point at a clip's first frame: the root under the clip's own InitialPlacement, each tracked
    bone at its curve's first control (exact for constant curves, the clamped start for splines)."""
    g = gf.GrannyFile.load_from_bytes(model_raw)
    m = field(g.root_elements, "Models").value[0]
    ip = _mat4_from_transform(field(m, "InitialPlacement").value)
    bones = _bones(m)
    names = [field(b, "Name").value for b in bones]
    parents = [field(b, "ParentIndex").value for b in bones]
    rest = [field(b, "Transform").value for b in bones]
    iwt = [_mat4_inverse_affine(w) for w in _worlds(ip, [_mat4_from_transform(t) for t in rest], parents)]
    a = gf.GrannyFile.load_from_bytes(anim_raw)
    tg = field(field(a.root_elements, "Animations").value[0], "TrackGroups").value[0]
    tracks = {field(t, "Name").value: t for t in _group_repeated_records(field(tg, "TransformTracks").value, ["Name"])}
    locs = []
    for n, t in zip(names, rest):
        d = dict(t)
        for cname, key, dim in (("PositionCurve", "translation", 3), ("OrientationCurve", "rotation", 4)):
            c = field(tracks[n], cname).value if n in tracks else None
            if c is not None and field(c, "Knots").value:
                d[key] = tuple(e.value for e in field(c, "Controls").value[:dim])
        locs.append(_mat4_from_transform(d))
    worlds = _worlds(_mat4_from_transform(field(tg, "InitialPlacement").value), locs, parents)
    skin = [_mat4_mul(worlds[i], iwt[i]) for i in range(len(bones))]
    low = float("inf")
    for mb in _group_repeated_records(field(m, "MeshBindings").value, ["Mesh"]):
        mesh = field(mb, "Mesh").value
        bind = [field(r, "BoneName").value for r in _group_repeated_records(
            field(mesh, "BoneBindings").value, ["BoneName", "OBBMin", "OBBMax", "TriangleIndices"])]
        for v in field(field(mesh, "PrimaryVertexData").value, "Vertices").value:
            p = flat(field(v, "Position"))
            if field(v, "BoneWeights") is None:
                infl = [(names.index(bind[0]), 1.0)]
            else:
                infl = [(names.index(bind[int(i)]), w / 255.0)
                        for i, w in zip(flat(field(v, "BoneIndices")), flat(field(v, "BoneWeights"))) if w]
            low = min(low, sum(w * _apply(skin[b], p)[2] for b, w in infl))
    return low


def reproportion_model(raw: bytes, factors: dict[str, float], extra_dz: float = 0.0) -> tuple[bytes, dict]:
    """-> (new model bytes, {'root_offset': {root bone name: local (dx,dy,dz)}, 'ground': dz, ...})"""
    doc = Gr2Doc(raw)
    report = {"root_offset": {}, "ground": 0.0, "vertices": 0}
    for model in field(doc.root, "Models").value:
        ip = _mat4_from_transform(field(model, "InitialPlacement").value)
        bones = _bones(model)
        names = [field(b, "Name").value for b in bones]
        parents = [field(b, "ParentIndex").value for b in bones]
        roots = [n for n, p in zip(names, parents) if p < 0 and factors.get(n, 1.0) != 1.0]
        if roots:
            raise ValueError(f"{roots} are root bones: a clip stores a root as a world placement, not a length")
        old_t = [field(b, "Transform").value for b in bones]
        old_iwt = [_mat4_inverse_affine(w) for w in _worlds(ip, [_mat4_from_transform(t) for t in old_t], parents)]

        def new_locals(root_shift):
            out = []
            for i, t in enumerate(old_t):
                k = factors.get(names[i], 1.0)
                tr = [c * k for c in t["translation"]]
                if parents[i] < 0:
                    tr = [a + b for a, b in zip(tr, root_shift)]
                out.append(_mat4_from_transform({"translation": tuple(tr), "rotation": t["rotation"],
                                                 "scale_shear": t["scale_shear"]}))
            return out

        meshes = []
        for mb in _group_repeated_records(field(model, "MeshBindings").value, ["Mesh"]):
            mesh = field(mb, "Mesh").value
            bb = _group_repeated_records(field(mesh, "BoneBindings").value,
                                         ["BoneName", "OBBMin", "OBBMax", "TriangleIndices"])
            bind_names = [field(r, "BoneName").value for r in bb]
            verts = []
            for v in field(field(mesh, "PrimaryVertexData").value, "Vertices").value:
                pos_el = field(v, "Position")
                if field(v, "BoneWeights") is None:
                    infl = [(names.index(bind_names[0]), 1.0)]
                else:
                    infl = [(names.index(bind_names[int(i)]), w / 255.0)
                            for i, w in zip(flat(field(v, "BoneIndices")), flat(field(v, "BoneWeights"))) if w]
                verts.append((pos_el, tuple(flat(pos_el)), infl))
            meshes.append((bb, verts, field(v, "BoneWeights") is None))

        def deform(worlds):
            skin = [_mat4_mul(worlds[i], old_iwt[i]) for i in range(len(bones))]
            out = []
            for bb, verts, rigid in meshes:
                out.append([tuple(sum(w * c for w, c in zip((w for _, w in infl),
                                                            (_apply(skin[b], p)[k] for b, _ in infl)))
                                  for k in range(3)) for _, p, infl in verts])
            return out

        # pass 1: lengths only, to measure how far the lowest point moved; pass 2: with the root shifted back
        zero = [0.0, 0.0, 0.0]
        old_min = min(p[2] for _, vs, _ in meshes for _, p, _ in vs)
        moved = deform(_worlds(ip, new_locals(zero), parents))
        dz = old_min - min(p[2] for m_ in moved for p in m_) + extra_dz
        ip_lin_inv = _mat4_inverse_affine([[ip[r][c] if c < 3 else 0.0 for c in range(4)] for r in range(4)])
        shift = list(_apply(ip_lin_inv, (0.0, 0.0, dz)))
        locals_ = new_locals(shift)
        worlds = _worlds(ip, locals_, parents)
        moved = deform(worlds)
        report["ground"] = dz

        for i, b in enumerate(bones):
            t_el = field(b, "Transform")
            struct.pack_into(E + "3f", doc.data[t_el.data_sector_id], t_el.offset + 4,
                             *(locals_[i][r][3] for r in range(3)))
            iwt = _mat4_inverse_affine(worlds[i])
            i_el = field(b, "InverseWorldTransform")
            struct.pack_into(E + "16f", doc.data[i_el.data_sector_id], i_el.offset, *_mat4_to_flat_colmajor(iwt))
            if parents[i] < 0:
                # A clip's root track is a WORLD placement (the bear's Bip01 idles at height 79.3 with the full
                # rotation, under the TrackGroup's identity InitialPlacement), not a local offset under the model's
                # InitialPlacement as the skeleton stores it. So the clips get the ground shift straight up.
                report["root_offset"][names[i]] = (0.0, 0.0, dz)
        flat_iwt = {names[i]: _mat4_to_flat_colmajor(_mat4_inverse_affine(worlds[i])) for i in range(len(bones))}

        for (bb, verts, rigid), new_pos in zip(meshes, moved):
            infl_pts = {}
            for (pos_el, _, infl), p in zip(verts, new_pos):
                struct.pack_into(E + "3f", doc.data[pos_el.data_sector_id], pos_el.offset, *p)
                for b, w in infl:
                    infl_pts.setdefault(names[b], []).append(p)
            report["vertices"] += len(verts)
            for r in bb:
                n = field(r, "BoneName").value
                pts = infl_pts.get(n)
                if not pts:
                    continue                     # a zero-influence binding keeps its stored (zero) box
                if rigid:
                    pts = pts + [_apply(worlds[names.index(n)], (0.0, 0.0, 0.0))]
                lo, hi = obb([mat4_apply(flat_iwt[n], p) for p in pts])
                for el, val in ((field(r, "OBBMin"), lo), (field(r, "OBBMax"), hi)):
                    struct.pack_into(E + "3f", doc.data[el.data_sector_id], el.offset, *val)
    return doc.to_bytes(), report


def reproportion_animation(raw: bytes, factors: dict[str, float], root_offset: dict[str, tuple]) -> tuple[bytes, int]:
    """Scale matched bones' PositionCurve controls and shift the root's. -> (bytes, tracks changed)."""
    doc = Gr2Doc(raw)
    changed = 0
    for anim in field(doc.root, "Animations").value:
        for tg in field(anim, "TrackGroups").value:
            for t in _group_repeated_records(field(tg, "TransformTracks").value, ["Name"]):
                n = field(t, "Name").value
                k, off = factors.get(n, 1.0), root_offset.get(n)
                if off:
                    tip = _mat4_from_transform(field(tg, "InitialPlacement").value)
                    lin_inv = _mat4_inverse_affine([[tip[r][c] if c < 3 else 0.0 for c in range(4)] for r in range(4)])
                    off = _apply(lin_inv, off)       # the clip's own placement is identity in every clip seen
                if k == 1.0 and not off:
                    continue
                pc = field(t, "PositionCurve").value
                ctl = field(pc, "Controls").value
                if not field(pc, "Knots").value:
                    continue                     # not animated: the (already changed) skeleton stands
                if len(ctl) % 3:
                    raise ValueError(f"{n}: PositionCurve controls are not 3-wide")
                for j, el in enumerate(ctl):
                    v = el.value * k + (off[j % 3] if off else 0.0)
                    struct.pack_into(E + "f", doc.data[el.data_sector_id], el.offset, v)
                changed += 1
    return doc.to_bytes(), changed


def build(template: str, new_path: str, specs: list[tuple[str, float]], mod: Path, folder: str | None = None,
          dat: str | None = None, footprint_scale: float | None = None) -> list[str]:
    from canedit_core import default_vanilla_dat
    z = zipfile.ZipFile(dat or default_vanilla_dat())
    low = {n.lower(): n for n in z.namelist()}

    def read(path):
        return z.read(low[path.lower()])

    manifest = mm.read_manifest(template, dat)
    info = mm.describe(manifest)
    leaf = new_path.rsplit("/", 1)[1]
    folder = folder or f"Models3D/Reproportioned/{leaf}"
    model_leaf = info["model"].rsplit("/", 1)[1]
    files = mod / "files"
    out_dir = files / "Resources" / folder
    out_dir.mkdir(parents=True, exist_ok=True)
    log = []
    if not info["animations"]:
        raise ValueError(f"{template} lists no animations")

    raw = read(f"Resources/{info['model']}.MODEL.GR2")
    g = gf.GrannyFile.load_from_bytes(raw)
    names = [field(b, "Name").value for b in _bones(field(g.root_elements, "Models").value[0])]
    factors = factors_for(names, specs)
    new_model, rep = reproportion_model(raw, factors)
    # level the ground in the pose the game shows, not the bind pose: compare the lowest point at the first frame of
    # the idle (else the first clip) before and after, and move the root by the difference
    probe = next((a for a in info["animations"] if a.rsplit("/", 1)[1].lower() == "idle"), info["animations"][0])
    probe_raw = read(f"Resources/{probe}.ANIMATION.GR2")
    probe_new, _ = reproportion_animation(probe_raw, factors, rep["root_offset"])
    before, after = posed_min_z(raw, probe_raw), posed_min_z(new_model, probe_new)
    new_model, rep = reproportion_model(raw, factors, before - after)
    log.append(f"ground levelled on {probe.rsplit('/', 1)[1]}: lowest point {before:.1f} before, "
               f"{posed_min_z(new_model, reproportion_animation(probe_raw, factors, rep['root_offset'])[0]):.1f} after")
    (out_dir / f"{model_leaf}.MODEL.GR2").write_bytes(new_model)
    sidecar = f"Resources/{info['model']}.MODEL.TXT"
    if sidecar.lower() in low:
        (out_dir / f"{model_leaf}.MODEL.TXT").write_bytes(read(sidecar))
    log.append(f"model: {len(factors)} bones rescaled, {rep['vertices']} vertices moved, ground shift "
               f"{rep['ground']:+.2f}")

    seen = set()
    for a in info["animations"]:
        a_leaf = a.rsplit("/", 1)[1]
        if a_leaf.lower() in seen:
            raise ValueError(f"two clips named {a_leaf!r}; they would collide in one folder")
        seen.add(a_leaf.lower())
        new_anim, n = reproportion_animation(read(f"Resources/{a}.ANIMATION.GR2"), factors, rep["root_offset"])
        (out_dir / f"{a_leaf}.ANIMATION.GR2").write_bytes(new_anim)
        side = f"Resources/{a}.ANIMATION.TXT"
        if side.lower() in low:
            (out_dir / f"{a_leaf}.ANIMATION.TXT").write_bytes(read(side))
        log.append(f"clip {a_leaf}: {n} position tracks changed")

    new_manifest, mlog = mm.clone(manifest, new_path, f"{folder}/{model_leaf}", folder, footprint_scale)
    mpath = files / "Cache" / "Models" / f"{new_path}.mdl16"
    mpath.parent.mkdir(parents=True, exist_ok=True)
    mpath.write_bytes(new_manifest)
    log += mlog
    n = register_written(mod, [*out_dir.iterdir(), mpath])
    if n:
        log.append(f"mod.json: {n} files added to its list")
    return log


def register_written(mod: Path, paths) -> int:
    """Add written files to the mod's mod.json, if it has one, so modmanager packs them. -> how many were added."""
    from canedit_core import register_in_mod_json
    mod = Path(mod)
    if not (mod / "mod.json").is_file():
        return 0
    files = mod / "files"
    return sum(register_in_mod_json(mod, Path(p).relative_to(files).as_posix()) for p in paths if Path(p).is_file())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("template", help="Characters/... path of the shipped creature, as Model= names it")
    ap.add_argument("new_path", nargs="?", help="Characters/... path for the new creature")
    ap.add_argument("--scale", action="append", default=[], metavar="BONE=FACTOR")
    ap.add_argument("--mod", type=Path, help="mod folder to write into (files/ is created)")
    ap.add_argument("--folder", help="Models3D/... folder for the new files (default Models3D/Reproportioned/<name>)")
    ap.add_argument("--footprint-scale", type=float)
    ap.add_argument("--bones", action="store_true", help="list the template's bones and exit")
    ap.add_argument("--dat")
    a = ap.parse_args(argv)
    if a.bones:
        info = mm.describe(mm.read_manifest(a.template, a.dat))
        from canedit_core import default_vanilla_dat
        z = zipfile.ZipFile(a.dat or default_vanilla_dat())
        low = {n.lower(): n for n in z.namelist()}
        g = gf.GrannyFile.load_from_bytes(z.read(low[f"resources/{info['model']}.model.gr2".lower()]))
        for b in _bones(field(g.root_elements, "Models").value[0]):
            t = field(b, "Transform").value["translation"]
            print(f"{field(b, 'ParentIndex').value:3d}  {field(b, 'Name').value:28s} length "
                  f"{sum(c * c for c in t) ** 0.5:7.2f}")
        return
    if not (a.new_path and a.mod and a.scale):
        ap.error("new_path, --mod and at least one --scale are required")
    specs = []
    for s in a.scale:
        bone, _, k = s.rpartition("=")
        specs.append((bone, float(k)))
    for line in build(a.template, a.new_path, specs, a.mod, a.folder, a.dat, a.footprint_scale):
        print(line)


if __name__ == "__main__":
    main()
