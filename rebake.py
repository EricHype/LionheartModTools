"""Rebuild a generated creature mesh so its texture reads like the shipped art, before fitting it with gr2_fit.py.

Text-to-3D meshes come back as cracked shells: the Grave Ghoul's 1,100 triangles were 131 patches that touched
without sharing edges, so its texture lay in 142 crumbs no unwrap could join, and it was half as light and a third
as colourful as its peers. artcheck.py flags both. This fixes them:

1. In Blender (rebake_blender.py): voxel-remesh the mesh into one watertight surface, decimate it to --tris, cut
   seams between the body parts (head, torso, arms, legs, front and back of each), unwrap, and bake the old
   texture across. About 20 islands, nearly all the texture area in big pieces, like the shipped models.
2. Here: grade the baked texture so its lightness at 10/50/90% and its median colourfulness match a target, keeping
   each pixel's hue. --like takes the target from a shipped model's texture.

    python rebake.py IN.glb OUT.gltf --like "Characters/Monsters/Undead/Ghoul Male"
    python rebake.py IN.glb OUT.gltf --grade 0.05,0.26,0.42,0.106
    python gr2_fit.py build ... OUT.gltf ...

OUT is a .gltf with its .bin and .png beside it. The mesh must be T-posed (arms out), as gr2_fit.py wants it anyway;
--arm, --head and --leg move the part boundaries (shares of width and height) if the seams land badly.
See docs/art-check.md.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import artcheck as ac
import enemyedit_core as ec
import gr2_fit
import gr2_texture_writer as tw
import png_io
from canedit_core import default_vanilla_dat
from icontool import Library

HERE = Path(__file__).resolve().parent


def targets(w: int, h: int, px: bytes) -> tuple[float, float, float, float]:
    """(lightness at 10%, 50%, 90%, median colourfulness) of an RGB or RGBA image, measured as artcheck.py does."""
    bpp = len(px) // (w * h)
    step = max(1, (w * h) // 20000)
    light, colour = [], []
    for i in range(0, w * h, step):
        if bpp == 4 and px[i * 4 + 3] < 128:
            continue
        r, g, b = px[i * bpp:i * bpp + 3]
        light.append(ac.lightness(r, g, b))
        colour.append(ac.colourfulness(r, g, b))
    if not light:
        raise ValueError("the image has no opaque pixels")
    return ac.pct(light, .1), ac.pct(light, .5), ac.pct(light, .9), ac.pct(colour, .5)


def like(lib: Library, ref: str) -> tuple[float, float, float, float]:
    """targets() of a model's body texture."""
    info = ec.model_info(lib, ref)
    if not info.exists or not info.mesh:
        raise FileNotFoundError(f"no model {ref}")
    raw = lib.read("Resources/" + info.mesh + ".MODEL.GR2")
    k = gr2_fit.Template(raw).texture_index()
    if k is None:
        raise ValueError(f"{ref} has no body texture")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "m.gr2"
        p.write_bytes(raw)
        w, h, px, _ = tw.read_back(p, k)
    return targets(w, h, px)


def _interp(x, xs, ys):
    for i in range(1, len(xs)):
        if x <= xs[i] or i == len(xs) - 1:
            x0, x1 = xs[i - 1], xs[i]
            return ys[i] if x1 <= x0 else ys[i - 1] + (ys[i] - ys[i - 1]) * min(1.0, max(0.0, (x - x0) / (x1 - x0)))


def grade(w: int, h: int, rgb: bytes, want: tuple[float, float, float, float]) -> bytes:
    """Map the image's lightness percentiles 10/50/90 onto want's and scale its colourfulness so the median is
    want's, keeping each pixel's hue (its channels' places between its darkest and brightest). RGB in, RGB out."""
    s10, s50, s90, sc = targets(w, h, rgb)
    t10, t50, t90, tc = want
    xs, ys = [0.0, s10, s50, s90, 1.0], [0.0, t10, t50, t90, 1.0]
    k = tc / max(1e-4, sc)
    out, memo = bytearray(len(rgb)), {}
    for i in range(0, len(rgb), 3):
        key = bytes(rgb[i:i + 3])
        new = memo.get(key)
        if new is None:
            r, g, b = key
            mx, mn = max(r, g, b), min(r, g, b)
            light = _interp((mx + mn) / 510, xs, ys)
            c = min((mx - mn) / 255 * k, 1 - abs(2 * light - 1))
            base = light - c / 2
            new = memo[key] = bytes(
                max(0, min(255, round(255 * (base + ((v - mn) / (mx - mn) if mx > mn else 0.5) * c))))
                for v in (r, g, b))
        out[i:i + 3] = new
    return bytes(out)


def texture_of(gltf_path: Path) -> Path:
    doc = json.loads(gltf_path.read_text())
    return gltf_path.parent / doc["images"][0]["uri"]


def run(src: Path, out: Path, want, blender: Path, voxel=0.012, tris=750, size=512, arm=0.17, head=0.82,
        leg=0.45, log=print) -> dict:
    out = out.with_suffix(".gltf")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        job = Path(d) / "job.json"
        job.write_text(json.dumps(dict(src=str(Path(src).resolve()), out=str(out.resolve()), voxel=voxel,
                                       tris=tris, size=size, arm=arm, head=head, leg=leg)))
        r = subprocess.run([str(blender), "-b", "--factory-startup", "-P", str(HERE / "rebake_blender.py"), "--",
                            str(job)], capture_output=True, text=True, errors="replace")
    lines = r.stdout.splitlines()
    ok = [ln for ln in lines if ln.startswith("REBAKE-OK ")]
    if not ok:
        fail = [ln for ln in lines if ln.startswith("REBAKE-FAIL")]
        raise RuntimeError(fail[-1] if fail else "Blender gave no result:\n" + "\n".join((lines + [r.stderr])[-15:]))
    rep = json.loads(ok[-1][len("REBAKE-OK "):])
    log(f"source: {rep['source']['tris']} triangles, {rep['source']['open_edges']} open edges")
    log(f"remeshed at {voxel}: {rep['pieces']} pieces, {rep['dropped_verts']} vertices of specks dropped")
    m, uv = rep["mesh"], rep["uv"]
    log(f"mesh: {m['tris']} triangles, {m['verts']} vertices, {m['open_edges']} open edges")
    log(f"uv: {uv['islands']} islands, {uv['big_share']:.0%} of the area in big ones; faces per part {rep['parts']}")
    png = texture_of(out)
    w, h, rgba = png_io.read_rgba(png)
    rgb = bytes(b for i, b in enumerate(rgba) if i % 4 != 3)
    before = targets(w, h, rgb)
    rep["before"] = before
    if want:
        rgb = grade(w, h, rgb, want)
        png_io.write_rgb(png, w, h, rgb)
        rep["after"] = targets(w, h, rgb)
    fmt = lambda t: "lightness {:.2f} / {:.2f} / {:.2f}, colour {:.3f}".format(*t)  # noqa: E731
    log(f"texture {w}x{h}: {fmt(before)}" + (f" -> {fmt(rep['after'])} (wanted {fmt(want)})" if want else ""))
    log(f"wrote {out} and {png.name}")
    return rep


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("src", type=Path, help="the generated mesh (.glb/.gltf), one textured mesh, T-posed")
    ap.add_argument("out", type=Path, help="the rebuilt mesh, a .gltf (its .bin and .png go beside it)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--like", help='a shipped model to match, as the enemy editor shows it: "Characters/Monsters/..."')
    g.add_argument("--grade", help="lightness at 10%%,50%%,90%% and median colourfulness, e.g. 0.05,0.26,0.42,0.106")
    ap.add_argument("--tris", type=int, default=750, help="triangles to keep (shipped median 744)")
    ap.add_argument("--voxel", type=float, default=0.012,
                    help="remesh voxel, in the mesh's units; raise it if the remesh comes out in many pieces")
    ap.add_argument("--size", type=int, default=512, help="baked texture side (gr2_fit scales it to the template's)")
    ap.add_argument("--arm", type=float, default=0.17, help="arms start this share of the width from the middle")
    ap.add_argument("--head", type=float, default=0.82, help="the head starts at this share of the height")
    ap.add_argument("--leg", type=float, default=0.45, help="the legs end at this share of the height")
    ap.add_argument("--game", type=Path, help="the game folder (for --like)")
    ap.add_argument("--blender", help="blender.exe (default: LH_BLENDER or the usual install)")
    a = ap.parse_args(argv)
    want = None
    if a.like:
        want = like(Library(default_vanilla_dat(a.game)), a.like)
    elif a.grade:
        want = tuple(float(x) for x in a.grade.split(","))
        if len(want) != 4:
            ap.error("--grade takes four numbers")
    try:
        run(a.src, a.out, want, ac.blender_path(a.blender), a.voxel, a.tris, a.size, a.arm, a.head, a.leg)
    except (RuntimeError, FileNotFoundError, ValueError) as e:
        print(f"rebake: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
