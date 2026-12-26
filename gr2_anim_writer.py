"""Write a new animation clip (`.ANIMATION.GR2`) from a glTF animation, onto a shipped clip of the same creature.

The shipped clip is the template: its file, track group and track list are kept, and every track's curves are
replaced by curves built from the glTF channels of the bone with the same name. Duration follows the glTF. Nothing
is fitted or resampled: a channel's keys become the curve's knots and controls exactly.

How a curve is stored and read (measured against granny2.dll's own sampler, `GrannySampleBSpline`):
    curve2, inline, 20 bytes: Degree i32, Knots [count][ptr] (f32 times), Controls [count][ptr] (dim f32 each)
    the value at t comes from the span (Knots[k-1], Knots[k]] that holds t, as a B-spline of the curve's degree over
    Controls[k-Degree .. k]; `sample_curve` (in gr2_to_gltf.py) is that evaluator, equal to the DLL's on uneven knots to 4e-5 for
    degrees 0 to 3 (3-wide controls; every shipped curve is 3- or 4-wide)
    degree 1 with knots = key times and controls = key values is exact linear interpolation through the keys, which
    is what this writer emits for a moving channel; a constant channel becomes degree 0, one knot, as shipped ones do
Tracks are local to the parent bone, except the root's: a clip stores the root as a world placement under the track
group's identity InitialPlacement (the bear idles with Bip01 at height 79.3). gr2_to_gltf exports the root the same
way, so its channel is copied verbatim.

Orientation keys are glTF xyzw, the order Granny stores. Consecutive quaternions are flipped onto one hemisphere so
the linear blend takes the short way. Scale channels become a diagonal 3x3 ScaleShear; a bone with no scale channel
keeps an empty ScaleShearCurve (bind scale), as most shipped tracks do.

Usage:
    python gr2_anim_writer.py <template.ANIMATION.GR2> <clip.gltf|.glb> <out.ANIMATION.GR2> [--animation NAME]

The glTF's node names must be the skeleton's bone names (true of anything exported by gr2_to_gltf.py and re-exported
from Blender). A template track whose bone has no channels holds the glTF node's own rest transform; the root must
have translation and rotation channels.
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
from pathlib import Path

from gltf_to_gr2 import read_accessor, read_gltf_or_glb
from gr2_mesh_writer import Gr2Doc
from gr2_to_gltf import field, _group_repeated_records

E = "<"


from gr2_to_gltf import sample_curve  # noqa: E402,F401  (re-exported: Granny's curve evaluation)


# ---------------------------------------------------------------------------
# glTF -> keys
# ---------------------------------------------------------------------------

def gltf_channels(gltf: dict, bin_data: bytes, animation: str | None):
    """-> (name, duration, {node name: {'translation'|'rotation'|'scale': (times, values)}}, {node name: node})"""
    anims = gltf.get("animations") or []
    if not anims:
        raise ValueError("the glTF has no animations")
    if animation is None:
        if len(anims) > 1:
            raise ValueError(f"the glTF has {len(anims)} animations; pick one with --animation: "
                             f"{[a.get('name') for a in anims]}")
        anim = anims[0]
    else:
        anim = next((a for a in anims if a.get("name") == animation), None)
        if anim is None:
            raise ValueError(f"no animation {animation!r}; have {[a.get('name') for a in anims]}")
    if len(gltf.get("buffers", [])) > 1:
        raise ValueError("the glTF has more than one buffer; only the first is read. Re-export it as one .glb")
    nodes = {n.get("name", ""): n for n in gltf["nodes"]}
    chans: dict[str, dict] = {}
    duration = 0.0
    for ch in anim["channels"]:
        path = ch["target"].get("path")
        if path not in ("translation", "rotation", "scale"):
            continue
        s = anim["samplers"][ch["sampler"]]
        interp = s.get("interpolation", "LINEAR")
        times = [float(x[0]) if isinstance(x, (list, tuple)) else float(x) for x in read_accessor(gltf, bin_data, s["input"])]
        values = [list(v) for v in read_accessor(gltf, bin_data, s["output"])]
        if interp == "CUBICSPLINE":
            raise ValueError("CUBICSPLINE channels are not supported; export with linear interpolation (Blender's "
                             "default 'Always Sample Animations' does)")
        if interp == "STEP":                                 # hold each value until just before the next key
            t2, v2 = [], []                                  # (Blender writes an unmoving channel as two STEP keys)
            for i, (t, v) in enumerate(zip(times, values)):
                if i and list(values[i - 1]) != list(v):
                    t2.append(t - min(1e-4, (t - times[i - 1]) / 2))
                    v2.append(values[i - 1])
                t2.append(t)
                v2.append(v)
            times, values = t2, v2
        name = gltf["nodes"][ch["target"]["node"]].get("name", "")
        _check_keys(name, path, times, values)
        chans.setdefault(name, {})[path] = (times, values)
        duration = max(duration, times[-1] if times else 0.0)
    return anim.get("name") or "clip", duration, chans, nodes


def _check_keys(name: str, path: str, times: list[float], values: list[list[float]]) -> None:
    """Refuse what the engine would draw as nothing: a broken clip made the bear vanish in game (2026-12-22)."""
    if len(times) != len(values) or not times:
        raise ValueError(f"{name} {path}: {len(times)} times for {len(values)} values")
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError(f"{name} {path}: key times do not increase")
    if times[0] < 0 or any(not math.isfinite(x) for x in times) or any(not math.isfinite(x) for v in values for x in v):
        raise ValueError(f"{name} {path}: negative or non-finite keys")
    if path == "rotation" and any(abs(math.sqrt(sum(x * x for x in q)) - 1.0) > 0.05 for q in values):
        raise ValueError(f"{name} rotation: a key is not a unit quaternion")


def _rest(node: dict) -> dict:
    if "matrix" in node:
        from gltf_to_gr2 import decompose_matrix4_colmajor
        t, q, ss = decompose_matrix4_colmajor(node["matrix"])
        return {"translation": [list(t)], "rotation": [list(q)], "scale": [[ss[0][0], ss[1][1], ss[2][2]]]}
    return {"translation": [node.get("translation", [0.0, 0.0, 0.0])],
            "rotation": [node.get("rotation", [0.0, 0.0, 0.0, 1.0])],
            "scale": [node.get("scale", [1.0, 1.0, 1.0])]}


def _hemisphere(values: list[list[float]]) -> list[list[float]]:
    out = []
    for q in values:
        if out and sum(a * b for a, b in zip(out[-1], q)) < 0:
            q = [-x for x in q]
        out.append(q)
    return out


def _constant(values, eps=1e-6) -> bool:
    return all(max(abs(a - b) for a, b in zip(v, values[0])) <= eps for v in values)


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------

TRACK_SIZE = 64                         # Name ptr, then three inline curve2s
CURVES = (("PositionCurve", 4), ("OrientationCurve", 24), ("ScaleShearCurve", 44))


def set_curve(doc: Gr2Doc, s: int, base: int, times: list[float] | None, values: list[list[float]] | None) -> str:
    """Replace the curve2 at sector s, offset base (Degree, then Knots and Controls as [count][ptr] at +4 and +12):
    None/empty -> an empty curve; constant -> degree 0, one knot; else degree 1. Arrays go in the same sector."""
    if not times:
        doc.set_u32(s, base, 0)
        for off in (base + 4, base + 12):
            doc.set_u32(s, off, 0)
            doc.unpoint(s, off + 4)
        return "empty"
    if _constant(values):
        degree, times, values = 0, [0.0], [values[0]]
    else:
        degree = 1
    flat_c = [x for v in values for x in v]
    doc.set_u32(s, base, degree)
    for off, arr in ((base + 4, times), (base + 12, flat_c)):
        doc.set_u32(s, off, len(arr))
        doc.point(s, off + 4, s, doc.append(s, struct.pack(E + "%df" % len(arr), *arr), align=4))
    return "constant" if degree == 0 else f"{len(times)} keys"


def add_string(doc: Gr2Doc, sector: int, src: int, text: str) -> None:
    """Point the string pointer at (sector, src) at a new zero-terminated copy of text in the same sector."""
    doc.point(sector, src, sector, doc.append(sector, text.encode("latin-1") + b"\0", align=1))


def new_tracks(doc: Gr2Doc, tracks_el, bones: list[str]) -> list[tuple[str, int, int]]:
    """Replace a TransformTracks array with one empty track per bone, in the same sector as the old array.
    The engine binds tracks to bones by name (shipped clips list them out of skeleton order), so order is free."""
    s = tracks_el.data_sector_id
    old = doc.ptrs[s].get(tracks_el.offset + 4)
    home = old.dst_sector if old else s
    at = doc.append(home, bytes(TRACK_SIZE * len(bones)), align=4)
    doc.set_u32(s, tracks_el.offset, len(bones))
    doc.point(s, tracks_el.offset + 4, home, at)
    out = []
    for i, b in enumerate(bones):
        add_string(doc, home, at + i * TRACK_SIZE, b)
        out.append((b, home, at + i * TRACK_SIZE))
    return out


def write_clip(template: bytes, gltf: dict, bin_data: bytes, animation: str | None = None,
               bones: list[str] | None = None) -> tuple[bytes, dict]:
    """bones: write one track per bone named here (a new skeleton, see gr2_rig_writer.py) instead of the template's
    own track list. None keeps the template's tracks."""
    doc = Gr2Doc(template)
    name, duration, chans, nodes = gltf_channels(gltf, bin_data, animation)
    if duration <= 0:
        raise ValueError("the animation has no duration (one key per channel?)")
    report = {"name": name, "duration": duration, "tracks": 0, "moving": 0, "from_rest": [], "unused": []}
    used = set()
    anims = field(doc.root, "Animations").value
    groups = field(anims[0], "TrackGroups").value if len(anims) == 1 else []
    if not groups:
        raise ValueError("template must hold one animation with a track group, as every shipped clip does")
    an = anims[0]
    dur_el = field(an, "Duration")
    struct.pack_into(E + "f", doc.data[dur_el.data_sector_id], dur_el.offset, duration)
    # the skeleton's group is the one named Bip01 (the engine reads that track); some clips also carry groups for
    # lights left in the export (the Thug Boss's: Omni01, Spot01 ...), which stay as they are. 86 of 1,638 shipped
    # clips have more than one group; in all 86 the first is Bip01 (2026-12-25)
    tg = next((g for g in groups if field(g, "Name").value == "Bip01"), None) \
        or max(groups, key=lambda g: len(field(g, "TransformTracks").value or []))
    tracks_el = field(tg, "TransformTracks")
    if bones is not None:
        if "Bip01" not in bones:
            raise ValueError("a clip needs a Bip01 track: the engine reads it for movement")
        slots = new_tracks(doc, tracks_el, bones)
    else:
        slots = [(field(t, "Name").value, field(t, "Name").data_sector_id, field(t, "Name").offset)
                 for t in _group_repeated_records(tracks_el.value, ["Name"])]
    # Every moving curve must cover the whole clip: a clip whose root and head curves stopped at 3 s of 4 crashed the
    # game when it played (2026-12-22), while the same file with full-length curves did not. So a channel that starts
    # late or stops early gets its first or last value held at 0 and at the clip's end.
    for bone, paths in chans.items():
        for path, (times, values) in list(paths.items()):
            if len(times) > 1:
                if times[0] > 0:
                    times, values = [0.0] + times, [values[0]] + values
                if times[-1] < duration:
                    times, values = times + [duration], values + [values[-1]]
                paths[path] = (times, values)
    for bone, s, rec in slots:
        ch = chans.get(bone, {})
        if bone not in chans:
            if bone not in nodes:
                raise ValueError(f"the glTF has no node named {bone!r}")
            report["from_rest"].append(bone)
        used.add(bone)
        rest = _rest(nodes[bone]) if bone in nodes else {}
        for (curve_name, off), path in zip(CURVES, ("translation", "rotation")):
            times, values = ch.get(path, ([0.0], rest.get(path)))
            if values is None:
                raise ValueError(f"{bone}: no {path} channel and no rest value")
            if path == "rotation":
                values = _hemisphere([[x / math.sqrt(sum(y * y for y in q)) for x in q] for q in values])
            kind = set_curve(doc, s, rec + off, times, values)
            report["moving"] += kind.endswith("keys")
        if "scale" in ch and not all(_constant([v, [1.0, 1.0, 1.0]]) for v in ch["scale"][1]):
            times, values = ch["scale"]
            set_curve(doc, s, rec + 44, times, [[v[0], 0.0, 0.0, 0.0, v[1], 0.0, 0.0, 0.0, v[2]] for v in values])
        else:
            set_curve(doc, s, rec + 44, None, None)
        report["tracks"] += 1
    report["unused"] = sorted(n for n in chans if n not in used)
    return doc.to_bytes(), report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("template")
    ap.add_argument("gltf")
    ap.add_argument("out")
    ap.add_argument("--animation")
    a = ap.parse_args(argv)
    gltf, bin_data = read_gltf_or_glb(Path(a.gltf))
    out, r = write_clip(Path(a.template).read_bytes(), gltf, bin_data, a.animation)
    Path(a.out).write_bytes(out)
    print(f"{r['name']}: {r['duration']:.3f} s, {r['tracks']} tracks, {r['moving']} moving curves")
    if r["from_rest"]:
        print("held at rest (no channels):", ", ".join(r["from_rest"]))
    if r["unused"]:
        print("glTF channels with no track in the template (ignored):", ", ".join(r["unused"]))


if __name__ == "__main__":
    main()
