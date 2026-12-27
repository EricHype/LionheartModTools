"""Fit an unrigged mesh (a generated or downloaded model) onto a shipped creature's skeleton, as a new creature.

A text-to-3D tool gives a textured mesh with no bones. This places it over a shipped creature's skeleton, skins it to
that skeleton's bones and writes it as a model that plays the creature's own animations: a new look with every clip
already working. In game 2026-12-22, a grave ghoul from a FLUX.1-schnell image and a TRELLIS mesh, fitted to the Thug
Boss by hand with these steps, walked the Barcelona Gate District on the Thug Boss's clips; this module reproduces
that model to 1.24 units per vertex, and its own `build` output rendered and walked there the same day
(docs/adding-a-new-character.md, Recipe G).

What it does, in order:
1. **Reads the mesh**: one mesh in a .glb/.gltf (all its primitives merged), its UVs and its base-colour image if
   embedded as PNG. glTF is Y-up, the game Z-up; `--up z` takes a file exported Z-up. Normals are computed when the
   file has none (TRELLIS writes none).
2. **Places it**: scaled to the height of the template's body mesh, feet on its ground, centred over the pelvis, and
   turned to face the way the template does (glTF's front is +Z; `--turn` fixes a mesh that faces elsewhere). The
   body's height counts hair, crests and horns: the Ghoul Male is 107 tall to its crest, its head bone at 85, so
   give `--height` (96.6 fits a head like the Thug Boss's, 1.132 times the head bone's height).
3. **Warps the limbs onto the bones** (two-legged Biped skeletons; `--no-warp` skips it): arms are moved up or
   down to the shoulder, each slice of forearm and hand centred on the arm line (a generated hand reaching ahead
   of its wrist bone turns about a pivot behind it and looks broken), and, if the template's arms angle down
   (A-pose, as the shipped ghouls), swung down about the shoulders to its upper arm-to-hand angle; legs are moved out or in to its leg bones, all blended in smoothly
   from the shoulders and the crotch. A generated figure's limbs rarely sit where the skeleton's do, and a limb
   skinned to a bone it does not surround tears when that bone moves.
4. **Skins it**. `--weights bones` (default): each vertex to the two nearest bone segments on its own side of the
   body (by the template's L/R names), weights by inverse distance to the 4th power; above the hips no leg bone,
   well below them only leg bones. Coarse, but enough for upright clips like the Thug Boss's. `--weights template`:
   copy the template artist's weights from its 6 nearest body vertices on the same side, up to four bones a
   vertex. Use it for a template whose clips bend hard: on the Ghoul Male's crouching clips it cut the vertices
   on edges stretched past double length from 174 to 101 of 1,358 in the walk (the Ghoul Male's own: 31 of 451).
   Then, either way: cloth spanning the gap between the legs (a loincloth) gives half its weight to the pelvis, so
   the thighs do not pull it apart, and the weights are smoothed over the mesh (`--smooth`, 4 passes; 0 turns it
   off), so no bone's weight ends at a single edge. On the rebaked Grave Ghoul (`rebake.py`) these cut the walk's
   stretched vertices from 67 to 8 of 543.
5. **Writes it** over the template's body mesh (`gr2_mesh_writer.replace_mesh`) and puts the image, resized to the
   body texture's size, on that texture (`gr2_texture_writer`). The template's other meshes (a weapon, say) stay; a
   mesh cannot be shrunk away (a zero-area mesh made the whole model invisible in game).

`build` then lays the creature out the way the game loads it: the model under the template's own file name in a new
folder, its sidecar copied unchanged, and a manifest cloned from the template's naming it (`model_manifest.clone`,
which renames the slot table with the file). The template's animations are reused where they are. Make the creature
itself (the can) in the enemy editor: **Make a new enemy from this** on the template, then set its model.

    python gr2_fit.py fit "Characters/Monsters/Thugs/Thug Boss" ghoul.glb Ghoul.MODEL.GR2
    python gr2_fit.py build "Characters/Monsters/Thugs/Thug Boss" "Characters/Monsters/Undead/Grave Ghoul" ghoul.glb \\
        --mod mods/my-mod

Decimate first: most shipped enemies have 710 to 1,030 triangles (character-art-guide.md); the ghoul was cut from
6,970 to 1,100 in Blender with a symmetric collapse decimate. The fit itself takes any count. The input should
stand upright with its arms out; the warp brings them down to an A-posed template's.

    python gr2_fit.py build "Characters/Monsters/Undead/Ghoul Male" "Characters/Monsters/Undead/Grave Ghoul" \
        ghoul.glb --mod mods/my-mod --height 96.6 --weights template
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import gr2_mesh_writer as mw  # noqa: E402
import gr2_texture_writer as tw  # noqa: E402
import model_manifest as mm  # noqa: E402
from gltf_to_gr2 import read_accessor, read_gltf_or_glb  # noqa: E402
from gr2_to_gltf import _group_repeated_records, field, flat  # noqa: E402
from png_io import read_rgba  # noqa: E402
from scale_model import _mat4_inverse_affine  # noqa: E402

BONE_FIELDS = ["Name", "ParentIndex", "Transform", "InverseWorldTransform", "LightInfo", "CameraInfo", "ExtendedData"]


# ---------------------------------------------------------------------------
# input mesh
# ---------------------------------------------------------------------------

def read_mesh(path: Path, up: str = "y") -> dict:
    """-> {'pos', 'nrm', 'uv', 'idx', 'png'} in the game's axes (Z up, front -Y). png: the embedded base-colour image
    as PNG bytes, or None."""
    gltf, bin_data = read_gltf_or_glb(Path(path))
    if len(gltf.get("meshes", [])) != 1:
        raise ValueError(f"{path} has {len(gltf.get('meshes', []))} meshes; join them into one first")
    for node in gltf.get("nodes", []):
        if node.get("mesh") is not None and any(k in node for k in ("matrix", "rotation", "scale", "translation")):
            raise ValueError("the mesh's node is transformed; apply its transforms in your 3D tool and export again")
    pos, nrm, uv, idx = [], [], [], []
    have_normals = True
    for prim in gltf["meshes"][0]["primitives"]:
        if prim.get("mode", 4) != 4:
            raise ValueError("only triangle meshes can be fitted")
        a = prim["attributes"]
        p = read_accessor(gltf, bin_data, a["POSITION"])
        base = len(pos)
        pos += [tuple(v) for v in p]
        if "NORMAL" in a:
            nrm += [tuple(v) for v in read_accessor(gltf, bin_data, a["NORMAL"])]
        else:
            have_normals = False
            nrm += [(0.0, 0.0, 1.0)] * len(p)
        uv += [tuple(v) for v in read_accessor(gltf, bin_data, a["TEXCOORD_0"])] if "TEXCOORD_0" in a \
            else [(0.0, 0.0)] * len(p)
        ii = read_accessor(gltf, bin_data, prim["indices"]) if "indices" in prim else list(range(len(p)))
        idx += [base + int(i) for i in ii]
    if up == "y":                              # glTF (x, y, z) Y-up, front +Z  ->  game (x, -z, y) Z-up, front -Y
        pos = [(x, -z, y) for x, y, z in pos]
        nrm = [(x, -z, y) for x, y, z in nrm]
    elif up != "z":
        raise ValueError("up must be 'y' or 'z'")
    if not have_normals:
        nrm = vertex_normals(pos, idx)
    return {"pos": pos, "nrm": nrm, "uv": uv, "idx": idx, "png": embedded_png(gltf, bin_data, path),
            "normals": have_normals}


INSIDE_OUT, MIXED = 0.5, 0.9    # every shipped body mesh has 98% or more of its triangles facing out (median 99.8%)


def facing(m: dict) -> float:
    """The share of triangles wound counter-clockwise seen from outside, as glTF and the game want: judged against
    the file's own normals, or, when it has none (they would be worked out from the winding itself), by the sign of
    the volume it encloses (1.0 or 0.0). A mesh below INSIDE_OUT is inside out and draws dark and hollow in the game;
    one below MIXED has patches turned in."""
    pos, idx = m["pos"], m["idx"]
    if m.get("normals", True):
        ok = n = 0
        nrm = m["nrm"]
        for t in range(0, len(idx) - 2, 3):
            a, b, c = (pos[i] for i in idx[t:t + 3])
            u = [b[k] - a[k] for k in range(3)]
            v = [c[k] - a[k] for k in range(3)]
            fn = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            d = sum(fn[k] * sum(nrm[i][k] for i in idx[t:t + 3]) for k in range(3))
            if d:
                n += 1
                ok += d > 0
        return ok / n if n else 1.0
    c0 = [sum(p[k] for p in pos) / len(pos) for k in range(3)]
    vol = 0.0
    for t in range(0, len(idx) - 2, 3):
        a, b, c = ([p[k] - c0[k] for k in range(3)] for p in (pos[i] for i in idx[t:t + 3]))
        vol += a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0])
    return 1.0 if vol >= 0 else 0.0


INSIDE_OUT_FIX = ("In Blender, select the mesh, go to Edit Mode, select all, and use Mesh > Normals > Recalculate "
                  "Outside, then export again.")


def embedded_png(gltf: dict, bin_data: bytes, path: Path) -> bytes | None:
    for mat in gltf.get("materials", []):
        t = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture")
        if t is None:
            continue
        img = gltf["images"][gltf["textures"][t["index"]]["source"]]
        if "bufferView" in img:
            bv = gltf["bufferViews"][img["bufferView"]]
            data = bin_data[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
        elif "uri" in img and not img["uri"].startswith("data:"):
            data = (Path(path).parent / img["uri"]).read_bytes()
        else:
            continue
        return data if data[:8] == b"\x89PNG\r\n\x1a\n" else None
    return None


def vertex_normals(pos, idx):
    acc = [[0.0, 0.0, 0.0] for _ in pos]
    for t in range(0, len(idx) - 2, 3):
        a, b, c = idx[t:t + 3]
        u = [pos[b][k] - pos[a][k] for k in range(3)]
        v = [pos[c][k] - pos[a][k] for k in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])   # area-weighted
        for i in (a, b, c):
            for k in range(3):
                acc[i][k] += n[k]
    out = []
    for n in acc:
        ln = math.sqrt(sum(c * c for c in n))
        out.append(tuple(c / ln for c in n) if ln > 0 else (0.0, 0.0, 1.0))
    return out


# ---------------------------------------------------------------------------
# template
# ---------------------------------------------------------------------------

class Template:
    """The parts of a shipped model the fit reads: bone positions and parents, the body mesh and its texture."""

    def __init__(self, raw: bytes, body: str | None = None):
        self.raw = raw
        self.doc = mw.Gr2Doc(raw)
        self.model = field(self.doc.root, "Models").value[0]
        recs = _group_repeated_records(field(field(self.model, "Skeleton").value, "Bones").value, BONE_FIELDS)
        self.names = [field(r, "Name").value for r in recs]
        self.parent = {}
        self.world = {}
        for r in recs:
            n = field(r, "Name").value
            pi = field(r, "ParentIndex").value
            self.parent[n] = self.names[pi] if pi >= 0 else None
            c = flat(field(r, "InverseWorldTransform"))
            w = _mat4_inverse_affine([[c[k * 4 + i] for k in range(4)] for i in range(4)])
            self.world[n] = (w[0][3], w[1][3], w[2][3])
        self.meshes = {field(field(mb, "Mesh").value, "Name").value: field(mb, "Mesh").value
                       for mb in _group_repeated_records(field(self.model, "MeshBindings").value, ["Mesh"])}
        counts = {n: len(field(field(m, "PrimaryVertexData").value, "Vertices").value) for n, m in self.meshes.items()}
        if body is None:
            body = max(counts, key=counts.get)
        elif body not in self.meshes:
            raise ValueError(f"no mesh {body!r}; the model has {sorted(self.meshes)}")
        self.body = body
        pts = [flat(field(v, "Position")) for v in
               field(field(self.meshes[body], "PrimaryVertexData").value, "Vertices").value]
        self.lo = [min(p[k] for p in pts) for k in range(3)]
        self.hi = [max(p[k] for p in pts) for k in range(3)]

    def bone(self, name: str):
        return self.world.get(name)

    @property
    def left_sign(self) -> float:
        """+1 if the template's L bones sit at +x."""
        xs = [p[0] for n, p in self.world.items() if " L " in n]
        return 1.0 if not xs or sum(xs) >= 0 else -1.0

    @property
    def faces_minus_y(self) -> bool:
        d = [self.world[f"Bip01 {s} Toe0"][1] - self.world[f"Bip01 {s} Foot"][1] for s in "LR"
             if f"Bip01 {s} Toe0" in self.world and f"Bip01 {s} Foot" in self.world]
        return not d or sum(d) <= 0

    def texture_index(self) -> int | None:
        """Index in the file's Textures list of the body mesh's first diffuse texture."""
        texs = tw.textures(self.doc)
        names = [field(t, "FromFileName").value for t in texs]
        for mb in field(self.meshes[self.body], "MaterialBindings").value or []:
            mat = field(mb if isinstance(mb, list) else [mb], "Material")
            mat = mat.value if mat is not None else None
            if not mat:
                continue
            cands = []
            tex = field(mat, "Texture")
            if tex is not None and tex.value:
                cands.append(tex.value)
            maps = field(mat, "Maps")
            for m in (maps.value or []) if maps is not None else []:
                if getattr(m, "name", None) == "Map" and m.value:
                    t = field(m.value, "Texture")
                    if t is not None and t.value:
                        cands.append(t.value)
            for t in cands:
                fn = field(t, "FromFileName")
                if fn is not None and fn.value in names:
                    return names.index(fn.value)
        return None


# ---------------------------------------------------------------------------
# place, warp, skin
# ---------------------------------------------------------------------------

def smooth(a: float, b: float, x: float) -> float:
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def place(pos, tpl: Template, turn: float = 0.0, height: float | None = None):
    """Scale to the body's height (or `height`), feet on its ground, centred over the pelvis, facing the template's
    way."""
    lo = [min(p[k] for p in pos) for k in range(3)]
    hi = [max(p[k] for p in pos) for k in range(3)]
    if hi[2] - lo[2] <= 0:
        raise ValueError("the mesh has no height")
    s = (height or (tpl.hi[2] - tpl.lo[2])) / (hi[2] - lo[2])
    a = math.radians(turn) + (0.0 if tpl.faces_minus_y else math.pi)
    ca, sa = math.cos(a), math.sin(a)
    cx, cy = (tpl.bone("Bip01 Pelvis") or ((tpl.lo[0] + tpl.hi[0]) / 2, (tpl.lo[1] + tpl.hi[1]) / 2))[:2]
    out = []
    for x, y, z in pos:
        x, y = (x - (lo[0] + hi[0]) / 2) * s, (y - (lo[1] + hi[1]) / 2) * s
        out.append((x * ca - y * sa + cx, x * sa + y * ca + cy, (z - lo[2]) * s + tpl.lo[2]))
    return out, s


def _turn_normals(nrm, tpl: Template, turn: float):
    a = math.radians(turn) + (0.0 if tpl.faces_minus_y else math.pi)
    ca, sa = math.cos(a), math.sin(a)
    return [(x * ca - y * sa, x * sa + y * ca, z) for x, y, z in nrm]


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def _centre_arms(pos, tpl: Template, px: float, shoulder: float, waist: float, a_posed: bool):
    """Centre each slice of the (still outstretched) arms on the template's arm line. A generated arm often curves
    forward from the elbow, the hand reaching ahead: the Grave Ghoul's hands sat 5 units in front of the hand bone,
    so they swung about a wrist behind them and looked broken whenever the hand bone turned. Slices are 3% of the
    height wide, measured from the shoulder; the shift blends in from 10% to 40% of the way to the hand, so the
    shoulder stays joined to the body. The target line runs from the upper arm bone to the hand bone (level, for
    an A-posed template, whose angle the swing that follows supplies). -> (positions, largest shift)."""
    W = tpl.bone
    height = tpl.hi[2] - tpl.lo[2]
    step = 0.03 * height
    out, worst = list(pos), 0.0
    for sign in (1, -1):
        ua = W("Bip01 L UpperArm") if (W("Bip01 L UpperArm")[0] - px) * sign > 0 else W("Bip01 R UpperArm")
        hand = W("Bip01 L Hand") if (W("Bip01 L Hand")[0] - px) * sign > 0 else W("Bip01 R Hand")
        if ua is None or hand is None:
            continue
        reach = abs(hand[0] - px) - shoulder
        if a_posed or reach <= 0:
            reach = math.dist(ua, hand)
            dz_dr = 0.0
        else:
            dz_dr = (hand[2] - ua[2]) / reach
        dy_dr = (hand[1] - ua[1]) / reach if not a_posed else 0.0
        arm = [i for i, (x, y, z) in enumerate(pos) if (x - px) * sign > shoulder and z > waist]
        if not arm:
            continue
        bins: dict = {}
        for i in arm:
            x, y, z = pos[i]
            r = abs(x - px) - shoulder
            bins.setdefault(int(r // step), []).append((y - (ua[1] + dy_dr * r), z - (ua[2] + dz_dr * r)))
        keys = sorted(bins)
        cen = {k: (_mean(o[0] for o in bins[k]), _mean(o[1] for o in bins[k])) for k in keys}
        sm = {}                                     # each slice's centre averaged with its neighbours'
        for k in keys:
            near = [cen[j] for j in (k - 1, k, k + 1) if j in cen]
            sm[k] = (_mean(c[0] for c in near), _mean(c[1] for c in near))

        def at(r):
            f = r / step - 0.5
            k0 = max((k for k in keys if k <= f), default=keys[0])
            k1 = min((k for k in keys if k > f), default=keys[-1])
            if k1 == k0:
                return sm[k0]
            t = (f - k0) / (k1 - k0)
            return tuple(sm[k0][j] + (sm[k1][j] - sm[k0][j]) * t for j in (0, 1))
        for i in arm:
            x, y, z = pos[i]
            r = abs(x - px) - shoulder
            a = smooth(0.1 * reach, 0.4 * reach, r)
            if a:
                oy, oz = at(r)
                out[i] = (x, y - a * oy, z - a * oz)
                worst = max(worst, a * math.hypot(oy, oz))
    return out, worst


def warp(pos, tpl: Template, centre: bool = True) -> tuple[list, list[str]]:
    """Move arms and legs onto the template's limb bones. Biped names only; returns (positions, log). centre=False
    leaves the forearms and hands where they are (routecheck.py poses a mesh without reshaping it)."""
    log = []
    need = ["Bip01 Pelvis", "Bip01 Spine1", "Bip01 L UpperArm", "Bip01 L Hand", "Bip01 L Thigh", "Bip01 L Calf",
            "Bip01 L Foot"]
    if any(tpl.bone(n) is None for n in need):
        return pos, ["no limb warp: the skeleton is not a two-legged Biped"]
    sx = tpl.left_sign
    W = tpl.bone
    height = tpl.hi[2] - tpl.lo[2]
    half = max(abs(p[0] - W("Bip01 Pelvis")[0]) for p in pos)
    px = W("Bip01 Pelvis")[0]
    out = list(pos)
    # arms: only for a T-posed template (upper arm to hand nearly level)
    ua, hand = W("Bip01 L UpperArm"), W("Bip01 L Hand")
    span = math.dist(ua, hand)
    waist = (W("Bip01 Pelvis")[2] + 5 * height / 94, W("Bip01 Spine1")[2])
    band = [p for p in pos if 0.45 * half < abs(p[0] - px) < 0.75 * half and p[2] > waist[0]]
    if not band:
        log.append("no arm warp: no arms found out to the sides")
    else:
        # lift the mesh's arms to the shoulder; this is all a T-posed template needs
        dz, dy = ua[2] - _mean(p[2] for p in band), ua[1] - _mean(p[1] for p in band)
        shoulder = abs(ua[0] - px)
        out = [(x, y + a * dy, z + a * dz) for (x, y, z) in out
               for a in [smooth(shoulder, 2 * shoulder, abs(x - px)) * smooth(waist[0], waist[1], z)]]
        log.append(f"arms moved {dz:+.1f} up, {dy:+.1f} forward-back onto the arm bones")
        a_posed = abs(hand[2] - ua[2]) > 0.2 * span
        out, worst = _centre_arms(out, tpl, px, shoulder, waist[0], a_posed) if centre else (out, 0.0)
        if worst > 0.01 * height:
            log.append(f"forearms and hands centred on the arm bones (moved up to {worst:.1f})")
        if a_posed:
            # an A-posed template (arms angled down, as the shipped ghouls): swing the arms down about the shoulder
            # to the upper arm-to-hand angle, in the front view. Measured on the mesh's arms as they now stand.
            want = math.atan2(hand[2] - ua[2], abs(hand[0] - px) - shoulder)
            inner = [p for p in out if 0.45 * half < abs(p[0] - px) < 0.6 * half and p[2] > waist[0]]
            outer = [p for p in out if 0.6 * half < abs(p[0] - px) < 0.75 * half and p[2] > waist[0]]
            have = 0.0
            if inner and outer:
                have = math.atan2(_mean(p[2] for p in outer) - _mean(p[2] for p in inner),
                                  _mean(abs(p[0] - px) for p in outer) - _mean(abs(p[0] - px) for p in inner))
            turn = want - have
            res = []
            for x, y, z in out:
                r, h = abs(x - px) - shoulder, z - ua[2]
                a = turn * smooth(0.0, shoulder, r) * smooth(waist[0], waist[1], z) if r > 0 else 0.0
                if a:
                    r, h = r * math.cos(a) - h * math.sin(a), r * math.sin(a) + h * math.cos(a)
                    x = px + math.copysign(shoulder + r, x - px)
                    z = ua[2] + h
                res.append((x, y, z))
            out = res
            log.append(f"arms swung {math.degrees(turn):+.0f} degrees about the shoulders to the template's "
                       f"{math.degrees(want):+.0f}")
    # legs: the skeleton's leg line (hip, knee, ankle) against the mesh's, measured on the left
    hip, knee, ankle = W("Bip01 L Thigh"), W("Bip01 L Calf"), W("Bip01 L Foot")
    line = sorted([(ankle[2], abs(ankle[0] - px)), (knee[2], abs(knee[0] - px)), (hip[2], abs(hip[0] - px))])
    tol = 0.03 * height
    meas = []
    for zz in (ankle[2] + 0.5 * (knee[2] - ankle[2]), knee[2], knee[2] + 0.5 * (hip[2] - knee[2])):
        m = _mean(abs(p[0] - px) for p in pos if abs(p[2] - zz) < tol and (p[0] - px) * sx > 0.5)
        if m is not None:
            meas.append((zz, m))
    if len(meas) < 2:
        log.append("no leg warp: legs not found")
        return out, log

    def interp(pts, z):
        z = min(max(z, pts[0][0]), pts[-1][0])
        for (z0, x0), (z1, x1) in zip(pts, pts[1:]):
            if z0 <= z <= z1:
                return x0 + (x1 - x0) * (z - z0) / ((z1 - z0) or 1)
        return pts[-1][1]
    crotch = (hip[2] - 10 * height / 94, hip[2] - 2 * height / 94)
    res = []
    for x, y, z in out:
        k = 1.0 - smooth(crotch[0], crotch[1], z)
        d = interp(line, z) - interp(meas, z)
        res.append((x + (math.copysign(d, x - px) if abs(x - px) > 0.5 else 0.0) * k, y, z))
    log.append("legs moved " + ", ".join(f"{interp(line, z) - m:+.1f} at z {z:.0f}" for z, m in meas)
               + " outward onto the leg bones")
    return res, log


def _side(name: str) -> str | None:
    return "L" if " L " in name else "R" if " R " in name else None


def segments(tpl: Template) -> list[tuple[str, tuple, tuple]]:
    """(owner bone, start, end): every bone to each child, owned by the bone. The root and footstep markers own none,
    and neither does a centre bone's link to a side bone (a Biped hangs the thighs off the spine and the clavicles off
    the neck): those cut across the hips and shoulders and would pull them onto the wrong bone."""
    out = []
    for child, par in tpl.parent.items():
        if par is None or tpl.parent.get(par) is None or "Footsteps" in par or "Footsteps" in child:
            continue
        if _side(par) is None and _side(child) is not None:
            continue
        out.append((par, tpl.world[par], tpl.world[child]))
    return out


def _seg_dist(p, a, c):
    d = [c[i] - a[i] for i in range(3)]
    ln = sum(x * x for x in d) or 1e-9
    t = min(max(sum((p[i] - a[i]) * d[i] for i in range(3)) / ln, 0.0), 1.0)
    return math.dist(p, [a[i] + t * d[i] for i in range(3)])


LEG = ("Thigh", "Calf", "Foot", "Toe")
FREE = ("Tail", "Wing", "Extra")    # chains outside the Biped body plan: never filtered out by side or by height


def free_owners(tpl: Template) -> set[str]:
    return {b for b, _, _ in segments(tpl) if any(k in b for k in FREE)}


def free_vertices(pos, tpl: Template) -> set[int]:
    """Vertices nearest a bone outside the Biped body plan (a tail, a wing: FREE). The arm and leg warp leaves them
    alone: a tail hanging behind the knees is not part of the legs, and pushed out with them it would split."""
    segs = segments(tpl)
    if not any(any(k in b for k in FREE) for b, _, _ in segs):
        return set()
    out = set()
    for i, p in enumerate(pos):
        b = min(segs, key=lambda s: _seg_dist(p, s[1], s[2]))[0]
        if any(k in b for k in FREE):
            out.add(i)
    return out


def skin(pos, tpl: Template) -> list[tuple[list[str], list[float]]]:
    segs = segments(tpl)
    if not segs:
        raise ValueError("the skeleton has no bones to skin to")
    height = tpl.hi[2] - tpl.lo[2]
    px = (tpl.bone("Bip01 Pelvis") or (0.0,))[0]
    hip = tpl.bone("Bip01 L Thigh")
    hip_z = hip[2] if hip else None
    sx = tpl.left_sign
    mid = 0.016 * height
    out = []
    for p in pos:
        off = (p[0] - px) * sx
        wrong = " R " if off > mid else " L " if off < -mid else None
        cand = [(_seg_dist(p, a, c), b) for b, a, c in segs if wrong is None or wrong not in b]
        if hip_z is not None:
            # a tail hangs below the hips without being a leg: its bones survive the low filter
            if p[2] > hip_z - 2 * height / 94 or wrong is None:
                cand = [x for x in cand if not any(k in x[1] for k in LEG)] or cand
            if p[2] < hip_z - 10 * height / 94:
                cand = [x for x in cand if any(k in x[1] for k in LEG + FREE)] or cand
        best = {}
        for d, b in sorted(cand):
            if b not in best:
                best[b] = d
            if len(best) == 2:
                break
        ws = [1.0 / max(d, 0.005 * height) ** 4 for d in best.values()]
        t = sum(ws)
        out.append((list(best), [w / t for w in ws]))
    return out


def template_weights(tpl: Template) -> list[tuple[tuple, dict]]:
    """The template body's own skin: [(bind-pose position, {bone name: weight})] for each vertex."""
    mesh = tpl.meshes[tpl.body]
    names = [field(r, "BoneName").value for r in
             _group_repeated_records(field(mesh, "BoneBindings").value, ["BoneName"])]
    out = []
    for v in field(field(mesh, "PrimaryVertexData").value, "Vertices").value:
        p = tuple(flat(field(v, "Position")))
        wf, jf = field(v, "BoneWeights"), field(v, "BoneIndices")
        if wf is None or jf is None:
            out.append((p, {names[0]: 1.0}))
            continue
        ws = {}
        for w, j in zip(flat(wf), flat(jf)):
            if w:
                ws[names[int(j)]] = ws.get(names[int(j)], 0.0) + w / 255
        out.append((p, ws))
    return out


def transfer(pos, tpl: Template, k: int = 6) -> list[tuple[list[str], list[float]]]:
    """Skin by copying the template artist's weights: each vertex takes the inverse-distance blend of the weights
    of its k nearest template vertices on the same side (the middle strip may use both), keeping the four
    strongest bones. Needs the mesh placed and warped onto the template first."""
    src = template_weights(tpl)
    height = tpl.hi[2] - tpl.lo[2]
    px = (tpl.bone("Bip01 Pelvis") or (0.0,))[0]
    mid = 0.016 * height
    side = [0 if abs(p[0] - px) <= mid else (1 if p[0] > px else -1) for p, _ in src]
    out = []
    for p in pos:
        s = 0 if abs(p[0] - px) <= mid else (1 if p[0] > px else -1)
        near = sorted((math.dist(p, q), i) for i, (q, _) in enumerate(src) if s == 0 or side[i] in (0, s))[:k]
        acc = {}
        for d, i in near:
            w = 1.0 / max(d, 0.005 * height) ** 2
            for b, bw in src[i][1].items():
                acc[b] = acc.get(b, 0.0) + w * bw
        best = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
        t = sum(w for _, w in best)
        out.append(([b for b, _ in best], [w / t for _, w in best]))
    return out


def _top4(ws: dict) -> tuple[list[str], list[float]]:
    best = sorted(ws.items(), key=lambda kv: -kv[1])[:4]
    t = sum(w for _, w in best) or 1.0
    return [b for b, _ in best], [w / t for _, w in best]


def between_legs(pos, vw, tpl: Template, share: float = 0.5) -> tuple[list[tuple[list[str], list[float]]], int]:
    """Hand part of the weight of cloth spanning the gap between the legs (a loincloth, a skirt) to the pelvis. Such
    a vertex is about as far from one thigh bone as the other, where a vertex on a leg is much nearer its own: up to
    `share` of its weight moves to the pelvis by that ratio (nearer / farther thigh: none below 0.45, all of share
    from 0.8), between the knees and just above the pelvis, fading in above the knees, and only on vertices weighted
    mostly to the legs (the hands of an A-posed template hang beside the thighs). Half, not all: cloth pinned wholly
    to the pelvis turns with the hips and stuck out behind the Grave Ghoul like a tail in its crawl.
    -> (weights, vertices changed). Templates without Biped pelvis, thigh and calf bones are left alone."""
    names = ("Bip01 Pelvis", "Bip01 L Thigh", "Bip01 R Thigh", "Bip01 L Calf", "Bip01 R Calf")
    if any(tpl.bone(n) is None for n in names):
        return vw, 0
    pelvis, lt, rt, lc, rc = (tpl.bone(n) for n in names)
    knee = (lc[2] + rc[2]) / 2
    top = pelvis[2] + 0.25 * (pelvis[2] - knee)
    out, changed = [], 0
    for p, (bones, ws) in zip(pos, vw):
        if not knee < p[2] < top or sum(w for b, w in zip(bones, ws) if "Thigh" in b or "Calf" in b) < 0.5:
            out.append((bones, ws))
            continue
        dl, dr = _seg_dist(p, lt, lc), _seg_dist(p, rt, rc)
        a = share * smooth(0.45, 0.8, min(dl, dr) / max(dl, dr, 1e-9)) \
            * smooth(knee, knee + 0.25 * (pelvis[2] - knee), p[2])
        if a < 0.01:
            out.append((bones, ws))
            continue
        acc = {b: w * (1 - a) for b, w in zip(bones, ws)}
        acc[names[0]] = acc.get(names[0], 0.0) + a
        out.append(_top4(acc))
        changed += 1
    return out, changed


def smooth_weights(pos, vw, idx, passes: int = 4) -> list[tuple[list[str], list[float]]]:
    """Each pass sets every vertex's weights halfway to the mean of its neighbours' (along the mesh's edges, with
    vertices split at UV seams joined); the four strongest bones are kept at the end, not each pass (that stops the
    spread). A boundary where one bone's weight ends at a single edge tears when the bones part; spread over a few
    edges it bends. On the Grave Ghoul fitted to
    the Ghoul Male (template weights), vertices on edges stretched past double fell from 67 / 37 / 32 of 543 in
    Walk / Attack01 / Idle to 8 / 4 / 7, below the Ghoul Male's own rate."""
    if passes <= 0:
        return vw
    key: dict = {}
    weld = [key.setdefault(tuple(round(c, 3) for c in p), len(key)) for p in pos]
    nb = [set() for _ in key]
    for t in range(0, len(idx) - 2, 3):
        tri = [weld[j] for j in idx[t:t + 3]]
        for u in tri:
            nb[u].update(x for x in tri if x != u)
    first = {}
    for i, k in enumerate(weld):
        first.setdefault(k, i)
    cur = {k: dict(zip(*vw[i])) for k, i in first.items()}
    for _ in range(passes):
        nxt = {}
        for k, ws in cur.items():
            if not nb[k]:
                nxt[k] = ws
                continue
            avg: dict = {}
            for o in nb[k]:
                for b, w in cur[o].items():
                    avg[b] = avg.get(b, 0.0) + w / len(nb[k])
            nxt[k] = {b: 0.5 * ws.get(b, 0.0) + 0.5 * avg.get(b, 0.0) for b in set(ws) | set(avg)}
        cur = nxt
    return [_top4(cur[k]) for k in weld]


# ---------------------------------------------------------------------------
# texture
# ---------------------------------------------------------------------------

def resize_rgba(w: int, h: int, rgba: bytes, nw: int, nh: int) -> bytes:
    """Area-average resample (each target pixel averages the source pixels it covers)."""
    out = bytearray(nw * nh * 4)
    for ty in range(nh):
        y0, y1 = ty * h // nh, max((ty + 1) * h // nh, ty * h // nh + 1)
        for tx in range(nw):
            x0, x1 = tx * w // nw, max((tx + 1) * w // nw, tx * w // nw + 1)
            acc = [0, 0, 0, 0]
            for y in range(y0, y1):
                row = (y * w) * 4
                for x in range(x0, x1):
                    i = row + x * 4
                    acc[0] += rgba[i]
                    acc[1] += rgba[i + 1]
                    acc[2] += rgba[i + 2]
                    acc[3] += rgba[i + 3]
            n = (y1 - y0) * (x1 - x0)
            o = (ty * nw + tx) * 4
            out[o:o + 4] = bytes(round(c / n) for c in acc)
    return bytes(out)


def _texture(doc: mw.Gr2Doc, index: int, png: bytes, size: int | None) -> dict:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d, "skin.png")
        p.write_bytes(png)
        w, h, rgba = read_rgba(p)
    tex = tw.textures(doc)[index]
    nw = nh = size or field(tex, "Width").value
    if (w, h) != (nw, nh):
        rgba = resize_rgba(w, h, rgba, nw, nh)
    alpha = any(rgba[i] != 255 for i in range(3, len(rgba), 4))
    return tw.set_texture(doc, tex, nw, nh, bytes(rgba), alpha)


# ---------------------------------------------------------------------------
# fit and build
# ---------------------------------------------------------------------------

def fit(template_raw: bytes, mesh_path: Path, up: str = "y", turn: float = 0.0, warp_limbs: bool = True,
        body: str | None = None, texture: Path | None = None, texture_size: int | None = None,
        height: float | None = None, weights: str = "bones", smooth_passes: int = 4,
        keep_texture: bool = False) -> tuple[bytes, list[str]]:
    """-> (MODEL.GR2 bytes, log). keep_texture: leave the template's texture even if the mesh embeds one."""
    tpl = Template(template_raw, body)
    m = read_mesh(Path(mesh_path), up)
    pos, s = place(m["pos"], tpl, turn, height)
    nrm = _turn_normals(m["nrm"], tpl, turn)
    log = [f"{len(m['idx']) // 3} triangles, {len(pos)} vertices, scaled x{s:.3g} to {height or tpl.hi[2] - tpl.lo[2]:.1f} tall "
           f"onto {tpl.body!r}"]
    if warp_limbs:
        free = free_vertices(pos, tpl)
        rest = [i for i in range(len(pos)) if i not in free]
        moved, wl = warp([pos[i] for i in rest], tpl)
        pos = list(pos)
        for i, p in zip(rest, moved):
            pos[i] = p
        log += wl
        if free:
            log.append(f"{len(free)} vertices nearest the {', '.join(sorted({b.split()[-1].rstrip('0123456789') for b in free_owners(tpl)}))} "
                       f"bones left where they are")
    if weights == "template":
        vw = transfer(pos, tpl)
        log.append("weights copied from the template's own mesh")
    else:
        vw = skin(pos, tpl)
    vw, n = between_legs(pos, vw, tpl)
    if n:
        log.append(f"{n} vertices between the legs blended toward the pelvis")
    if smooth_passes > 0:
        vw = smooth_weights(pos, vw, m["idx"], smooth_passes)
        log.append(f"weights smoothed over the mesh ({smooth_passes} passes)")
    verts = [(p, names, ws, n, uv) for p, (names, ws), n, uv in zip(pos, vw, nrm, m["uv"])]
    bones = mw.skeleton_bones(tpl.doc, tpl.model)
    rep = mw.replace_mesh(tpl.doc, tpl.meshes[tpl.body], bones, verts, [(0, 0, len(m["idx"]) // 3)], list(m["idx"]))
    log.append(f"skinned to {rep['bones']} bones")
    raw = tpl.doc.to_bytes()
    png = Path(texture).read_bytes() if texture else m["png"]
    if keep_texture and not texture:
        log.append("texture: the template's kept, as asked")
        return raw, log
    if png is None:
        log.append("no texture: the mesh has no embedded PNG and --texture was not given; the template's stays")
        return raw, log
    doc = mw.Gr2Doc(raw)
    index = Template(raw, tpl.body).texture_index()
    if index is None:
        log.append("no texture: the body mesh has no diffuse texture to replace")
        return raw, log
    r = _texture(doc, index, png, texture_size)
    log.append(f"texture {index} ({r['name'].rsplit(chr(92), 1)[-1]}) set to {r['width']}x{r['height']}")
    return doc.to_bytes(), log


def library(dat: str | None = None, mod: Path | None = None):
    """Game files as the game would read them: `mod`'s files/ first (if it has one), then the vanilla archive."""
    from canedit_core import default_vanilla_dat
    from icontool import Library
    return Library(Path(dat) if dat else default_vanilla_dat(),
                   mod if mod is not None and (Path(mod) / "files").is_dir() else None)


def template_files(template: str, dat: str | None = None, mod: Path | None = None) -> tuple[bytes, dict, bytes, bytes | None]:
    """The template creature's manifest, its description, model and sidecar, read as the game would: from `mod`'s
    files/ if it has them (a creature reproportion.py or this tool made), else from the vanilla archive."""
    lib = library(dat, mod)
    rel = f"Cache/Models/{template}.mdl16"
    if not lib.exists(rel):
        raise FileNotFoundError(f"no {rel} in {'the mod or ' if lib.mod else ''}the vanilla archive")
    manifest = lib.read(rel)
    info = mm.describe(manifest)
    model = lib.read(f"Resources/{info['model']}.MODEL.GR2")
    side = f"Resources/{info['model']}.MODEL.TXT"
    return manifest, info, model, lib.read(side) if lib.exists(side) else None


def build(template: str, new_path: str, mesh_path: Path, mod: Path, folder: str | None = None,
          dat: str | None = None, template_mod: Path | None = None, **fit_args) -> list[str]:
    """Write a new creature model into `mod`: the fitted MODEL.GR2 and its sidecar under the template's file name in
    `folder`, and a manifest at Cache/Models/<new_path>.mdl16. The template may be a shipped creature or one in a mod
    (template_mod, default `mod` itself): a creature reproportion.py made, so its stretched skeleton and clips are used.
    Returns a log."""
    mod = Path(mod)
    if not (mod / "mod.json").is_file():
        raise ValueError(f"{mod} has no mod.json, so it is not a mod folder")
    manifest, info, model, side = template_files(template, dat, template_mod or mod)
    leaf = info["model"].rsplit("/", 1)[1]
    folder = (folder or f"Models3D/Fitted/{new_path.rsplit('/', 1)[1]}").strip("/")
    out_dir = mod / "files" / "Resources" / folder
    raw, log = fit(model, mesh_path, **fit_args)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{leaf}.MODEL.GR2").write_bytes(raw)
    if side:
        (out_dir / f"{leaf}.MODEL.TXT").write_bytes(side)       # unchanged
    new_manifest, mlog = mm.clone(manifest, new_path, f"{folder}/{leaf}")
    mp = mod / "files" / "Cache" / "Models" / f"{new_path}.mdl16"
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_bytes(new_manifest)
    log += mlog
    from reproportion import register_written
    n = register_written(mod, [out_dir / f"{leaf}.MODEL.GR2", out_dir / f"{leaf}.MODEL.TXT", mp])
    if n:
        log.append(f"mod.json: {n} files added to its list")
    log.append(f"wrote {out_dir / (leaf + '.MODEL.GR2')} and {mp}")
    log.append(f"next: in the enemy editor, make a new enemy from a creature that uses {template} and set its model "
               f"to {new_path}")
    return log


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("fit", "build"):
        p = sub.add_parser(name)
        p.add_argument("template", help="Characters/... path of the creature whose skeleton and clips to use: shipped, "
                                        "or in a mod (a reproportioned one)")
        if name == "build":
            p.add_argument("new_path", help="Characters/... path for the new creature's model")
        p.add_argument("mesh", type=Path, help=".glb or .gltf with one mesh")
        if name == "fit":
            p.add_argument("out", type=Path, help="the .MODEL.GR2 to write")
        else:
            p.add_argument("--mod", type=Path, required=True)
            p.add_argument("--folder", help="Models3D/... folder for the model (default Models3D/Fitted/<name>)")
        p.add_argument("--up", choices=("y", "z"), default="y", help="the file's up axis (glTF is y)")
        p.add_argument("--turn", type=float, default=0.0, help="degrees to turn the mesh about the vertical")
        p.add_argument("--no-warp", action="store_true", help="leave the limbs where they are")
        p.add_argument("--body", help="the template mesh to replace (default: the one with most vertices)")
        p.add_argument("--smooth", type=int, default=4,
                       help="passes of weight smoothing over the mesh (0: none; default 4)")
        p.add_argument("--texture", type=Path, help="a PNG to use instead of the mesh's embedded image")
        p.add_argument("--texture-size", type=int, help="texture side in pixels (default: the template texture's)")
        p.add_argument("--height", type=float, help="height to scale the mesh to, in model units (default: the template body's, which counts hair, crests and horns)")
        p.add_argument("--weights", choices=("bones", "template"), default="bones",
                       help="bones: the two nearest bones; template: copy the template mesh's own weights")
        p.add_argument("--template-mod", type=Path,
                       help="mod folder holding the template, if it is not shipped (build: default --mod)")
        p.add_argument("--dat")
    a = ap.parse_args(argv)
    kw = dict(up=a.up, turn=a.turn, warp_limbs=not a.no_warp, body=a.body, texture=a.texture,
              texture_size=a.texture_size, height=a.height, weights=a.weights,
              smooth_passes=a.smooth)
    if a.cmd == "fit":
        _, _, model, _ = template_files(a.template, a.dat, a.template_mod)
        raw, log = fit(model, a.mesh, **kw)
        a.out.write_bytes(raw)
        log.append(f"wrote {a.out}")
    else:
        log = build(a.template, a.new_path, a.mesh, a.mod, a.folder, a.dat, a.template_mod, **kw)
    print("\n".join(log))


if __name__ == "__main__":
    main()
