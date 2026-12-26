"""Give a creature's skeleton new bone chains where a mesh has limbs its bones do not reach, then fit the mesh onto it.

The route check (routecheck.py) answers "new skeleton" when a mesh has a limb no close skeleton's bones reach: a tail,
wings, a second pair of arms. This makes that skeleton from the nearest one, in three steps, all into one mod:

  1. find the limbs: the mesh is placed on the template exactly as gr2_fit.py places it, and the route check's limb
     finder names the ones no bones reach, each as a path from its tip in to the body
  2. add a chain of bones along each such path, parented to the template bone nearest where it joins the body, and
     write the template with them as a new creature (gr2_rig_writer.py): its model, every clip and a manifest. The
     clips do not move the new bones, so they hold their rest pose and ride along with their parent
  3. fit the mesh onto that creature (gr2_fit.py build): it skins to the new bones as to any other

    python gr2_extend.py chains "Characters/Monsters/Thugs/Hired Goon Sword" tailed.glb
    python gr2_extend.py build "Characters/Monsters/Thugs/Hired Goon Sword" "Characters/Monsters/Undead/Tailed Ghoul" \\
        tailed.glb --mod mods/my-mod

`chains` only reports what it would add. `build` writes the rig creature as `<new path> Rig` beside the new one: the
fitted creature's manifest names the rig's clips, so the mod ships both. A centre chain hung below the chest is named
like a shipped tail (`Bip01 Tail`, `Bip01 Tail1`, ... `Bip01 TailNub`); any other is `Bip01 Extra` or
`Bip01 L Extra` / `Bip01 R Extra`. `--name` sets the stem. The last bone of each chain is a nub that only marks the
tip, as in shipped skeletons, so the bone before it owns the end of the limb.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import tempfile
from pathlib import Path

import gr2_fit as fit
import gr2_rig_writer as rw
import gr2_to_gltf as g2g
import routecheck as rc
from gltf_to_gr2 import decompose_matrix4_colmajor, read_accessor, read_gltf_or_glb
from scale_model import _mat4_inverse_affine, _mat4_mul, _mat4_to_flat_colmajor

BONES = 4            # bones per chain, not counting the nub
SMOOTH = 2           # moving-average half-window over the voxel path, in path points


# ---------------------------------------------------------------------------
# finding the chains
# ---------------------------------------------------------------------------

def placed_mesh(tpl: fit.Template, mesh_path: Path, up="y", turn=0.0, height=None) -> dict:
    """The mesh where gr2_fit.fit places it on this template, before the arm and leg warp: gr2_fit leaves the vertices
    nearest the new chains out of the warp, so these are where they stay."""
    m = fit.read_mesh(Path(mesh_path), up)
    pos, _ = fit.place(m["pos"], tpl, turn, height)
    return dict(pos=pos, idx=list(m["idx"]))


def _resample(pts, n):
    """n + 1 points evenly spaced by arc length along the polyline pts"""
    d = [0.0]
    for a, b in zip(pts, pts[1:]):
        d.append(d[-1] + math.dist(a, b))
    out, j = [], 0
    for k in range(n + 1):
        s = d[-1] * k / n
        while j < len(d) - 2 and d[j + 1] < s:
            j += 1
        t = (s - d[j]) / ((d[j + 1] - d[j]) or 1e-9)
        out.append(tuple(pts[j][i] + t * (pts[j + 1][i] - pts[j][i]) for i in range(3)))
    return out


def _smooth(pts, w=SMOOTH):
    if len(pts) < 3:
        return list(pts)
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        win = pts[max(0, i - w):i + w + 1]
        out.append(tuple(sum(p[k] for p in win) / len(win) for k in range(3)))
    return out + [pts[-1]]


def find_chains(tpl: fit.Template, pos, idx, bones=BONES, min_length=rc.LIMB, name=None) -> list[dict]:
    """-> [{'names', 'points' (bone heads, root first, the last the nub), 'parent', 'length' (in heights),
    'near'}] for every limb of the placed mesh that no template bones reach"""
    sk = rc.Skeleton.from_template(tpl, ["template"])
    body = rc.Body(pos, idx, cell=sk.own_cell)
    lim = rc.limbs(body, sk)
    tips = [t for t in lim["extra"] + lim["small"] if t["length"] >= min_length and t["path"]]
    H = tpl.hi[2] - tpl.lo[2]
    segs = [s for s in fit.segments(tpl) if sk.skinned is None or s[0] in sk.skinned]
    px = (tpl.bone("Bip01 Pelvis") or (0.0,))[0]
    chest = (tpl.bone("Bip01 Spine2") or tpl.bone("Bip01 Spine1") or (0, 0, tpl.hi[2]))[2]
    taken = set(tpl.names)
    out = []
    for t in sorted(tips, key=lambda e: -e["length"]):
        line = _smooth(list(reversed(t["path"])))           # root first
        root = line[0]
        off = (root[0] - px) * tpl.left_sign
        side = "" if abs(off) < 0.05 * H else ("L " if off > 0 else "R ")
        # a centre chain hangs from a centre bone (a tail from the pelvis, never a thigh); a side chain from a bone of
        # its side or the centre
        ok = [s for s in segs if fit._side(s[0]) is None or (side and fit._side(s[0]) == side.strip())]
        parent = min(ok or segs, key=lambda s: fit._seg_dist(root, s[1], s[2]))[0]
        line = [tuple(tpl.world[parent])] + line if math.dist(root, tpl.world[parent]) > 0.02 * H else line
        # the chain starts at the parent's segment, not at its head: the bone between would cross the body
        a, c = next((s[1], s[2]) for s in segs if s[0] == parent)
        line[0] = rc._closest(root, a, c)
        pts = _resample(line, bones)
        stem = name or ("Tail" if not side and root[2] < chest else "Extra")
        base, k = stem, 2
        while f"Bip01 {side}{base}" in taken:
            base, k = f"{stem}{k}", k + 1
        names = [f"Bip01 {side}{base}"] + [f"Bip01 {side}{base}{i}" for i in range(1, bones)] + [f"Bip01 {side}{base}Nub"]
        taken.update(names)
        out.append(dict(names=names, points=pts, parent=parent, length=round(t["length"], 3), near=t["near"]))
    return out


# ---------------------------------------------------------------------------
# the rig: the template exported, the chains added
# ---------------------------------------------------------------------------

def add_chains(gltf: dict, bin_data: bytes, chains: list[dict]) -> tuple[dict, bytes]:
    """Add each chain's bones to the exported template's skin: nodes under their parent, joints, and inverse bind
    matrices (each bone at its point, unrotated). No animation channels: the clips hold them at rest."""
    blob = bytearray(bin_data)
    names = [n.get("name") for n in gltf["nodes"]]
    skin = next(gltf["skins"][n["skin"]] for n in gltf["nodes"] if "skin" in n and "mesh" in n)
    ibms = [tuple(m) for m in read_accessor(gltf, bin_data, skin["inverseBindMatrices"])]
    rm = lambda c: [[c[k * 4 + r] for k in range(4)] for r in range(4)]
    world = {names[j]: _mat4_inverse_affine(rm(list(m))) for j, m in zip(skin["joints"], ibms)}
    for ch in chains:
        prev = ch["parent"]
        for n, p in zip(ch["names"], ch["points"]):
            w = [[1.0, 0.0, 0.0, p[0]], [0.0, 1.0, 0.0, p[1]], [0.0, 0.0, 1.0, p[2]], [0.0, 0.0, 0.0, 1.0]]
            loc = _mat4_mul(_mat4_inverse_affine(world[prev]), w)
            t, q, _ = decompose_matrix4_colmajor(_mat4_to_flat_colmajor(loc))
            gltf["nodes"].append({"name": n, "translation": list(t), "rotation": list(q), "children": []})
            gltf["nodes"][names.index(prev)].setdefault("children", []).append(len(gltf["nodes"]) - 1)
            names.append(n)
            world[n] = w
            skin["joints"].append(len(gltf["nodes"]) - 1)
            ibms.append(tuple(_mat4_to_flat_colmajor(_mat4_inverse_affine(w))))
            prev = n
    while len(blob) % 4:
        blob.append(0)
    off = len(blob)
    for m in ibms:
        blob.extend(struct.pack("<16f", *m))
    gltf["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": len(blob) - off})
    gltf["accessors"].append({"bufferView": len(gltf["bufferViews"]) - 1, "componentType": 5126,
                              "count": len(ibms), "type": "MAT4"})
    skin["inverseBindMatrices"] = len(gltf["accessors"]) - 1
    gltf["buffers"][0]["byteLength"] = len(blob)
    return gltf, bytes(blob)


def write_rig(template: str, chains: list[dict], out: Path, dat=None, mod=None) -> Path:
    """Export the template creature (model and clips) and add the chains; writes out (.gltf + .bin)."""
    lib = fit.library(dat, mod)
    manifest, info, model, _ = fit.template_files(template, dat, mod)
    with tempfile.TemporaryDirectory() as d:
        mp = Path(d, "model.MODEL.GR2")
        mp.write_bytes(model)
        clips = []
        for a in info["animations"]:
            p = Path(d, a.rsplit("/", 1)[1] + ".ANIMATION.GR2")
            p.write_bytes(lib.read(f"Resources/{a}.ANIMATION.GR2"))
            clips.append(str(p))
        g2g.export_model(str(mp), str(Path(d, "t.gltf")), clips)
        gltf, bin_data = read_gltf_or_glb(Path(d, "t.gltf"))
    gltf, bin_data = add_chains(gltf, bin_data, chains)
    out = Path(out)
    gltf["buffers"][0]["uri"] = out.with_suffix(".bin").name
    out.with_suffix(".bin").write_bytes(bin_data)
    out.write_text(json.dumps(gltf))
    return out


def build(template: str, new_path: str, mesh_path: Path, mod: Path, dat=None, template_mod=None, bones=BONES,
          min_length=rc.LIMB, name=None, folder=None, **fit_args) -> list[str]:
    mod = Path(mod)
    if not (mod / "mod.json").is_file():
        raise ValueError(f"{mod} has no mod.json, so it is not a mod folder")
    tmod = template_mod or mod
    _, _, model, _ = fit.template_files(template, dat, tmod)
    tpl = fit.Template(model, fit_args.get("body"))
    m = placed_mesh(tpl, mesh_path, fit_args.get("up", "y"), fit_args.get("turn", 0.0), fit_args.get("height"))
    chains = find_chains(tpl, m["pos"], m["idx"], bones, min_length, name)
    if not chains:
        raise ValueError(f"every limb of the mesh is reached by {template}'s bones: fit it with gr2_fit.py build")
    log = [describe(chains, tpl)]
    rig_path = new_path + " Rig"
    with tempfile.TemporaryDirectory() as d:
        rig = write_rig(template, chains, Path(d, "rig.gltf"), dat, tmod)
        log += rw.build(template, rig_path, rig, mod, dat=dat, template_mod=tmod)
    log += fit.build(rig_path, new_path, mesh_path, mod, folder, dat, mod, **fit_args)
    return log


def describe(chains, tpl) -> str:
    H = tpl.hi[2] - tpl.lo[2]
    lines = []
    for ch in chains:
        span = sum(math.dist(a, b) for a, b in zip(ch["points"], ch["points"][1:]))
        lines.append(f"chain {ch['names'][0]} .. {ch['names'][-1]} under {ch['parent']}: {len(ch['names']) - 1} bones "
                     f"and a nub, {span:.1f} units ({span / H:.2f} heights) from "
                     f"({', '.join(f'{v:.1f}' for v in ch['points'][0])}) to "
                     f"({', '.join(f'{v:.1f}' for v in ch['points'][-1])}), near the {ch['near']} bones")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("chains", "build"):
        p = sub.add_parser(cmd)
        p.add_argument("template", help="Characters/... path of the creature to start from (shipped, or in a mod)")
        if cmd == "build":
            p.add_argument("new_path", help="Characters/... path for the new creature")
        p.add_argument("mesh", type=Path)
        if cmd == "build":
            p.add_argument("--mod", type=Path, required=True)
            p.add_argument("--folder", help="Models3D/... folder for the fitted model")
        p.add_argument("--template-mod", type=Path)
        p.add_argument("--bones", type=int, default=BONES, help=f"bones per chain, not counting the nub ({BONES})")
        p.add_argument("--min-length", type=float, default=rc.LIMB,
                       help=f"shortest limb to give bones, in heights (default {rc.LIMB}; the route check's shorter "
                            f"'small parts' from 0.15 ride along rigidly unless this is lowered)")
        p.add_argument("--name", help="name stem for the new bones (default Tail or Extra)")
        p.add_argument("--up", choices=("y", "z"), default="y")
        p.add_argument("--turn", type=float, default=0.0)
        p.add_argument("--height", type=float)
        p.add_argument("--no-warp", action="store_true")
        p.add_argument("--texture", type=Path)
        p.add_argument("--dat")
    a = ap.parse_args(argv)
    if a.cmd == "chains":
        _, _, model, _ = fit.template_files(a.template, a.dat, a.template_mod)
        tpl = fit.Template(model)
        m = placed_mesh(tpl, a.mesh, a.up, a.turn, a.height)
        chains = find_chains(tpl, m["pos"], m["idx"], a.bones, a.min_length, a.name)
        print(describe(chains, tpl) if chains else f"no limbs beyond {a.template}'s bones")
        return
    log = build(a.template, a.new_path, a.mesh, a.mod, a.dat, a.template_mod, a.bones, a.min_length, a.name,
                a.folder, up=a.up, turn=a.turn, height=a.height, warp_limbs=not a.no_warp, texture=a.texture)
    print("\n".join(log))


if __name__ == "__main__":
    main()
