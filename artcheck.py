"""Art-director check: does a creature model look like it belongs in Lionheart, and if not, what to change.

    python artcheck.py check "Characters/Monsters/Undead/Grave Ghoul" --mod mods/my-mod [--peers "Ghoul Male,Zombie"]
    python artcheck.py baseline                  # measure every shipped creature and NPC model (once, ~40 min)

`check` measures the model, compares each number with every shipped creature and NPC model (artcheck_baseline.json),
renders it beside its peers from the game's camera at the size it is on screen, and writes artcheck_out/<name>/:
report.md (the numbers, what is outside the shipped range, and the review questions) and lineup.png (top: game size,
each game pixel drawn 3x3; bottom: 4x detail). Peers are the shipped models named by --peers (any part of the model
path), else the four nearest by the measures.

The measures (docs/art-check.md says why each one):
- texture: size, and of its opaque pixels the median lightness, the spread from 10th to 90th percentile, the median
  colourfulness, and the share with a clear hue;
- UV layout of the body mesh: how many islands, and what share of the texture area lies in islands of 2% or more.
  Shipped art is painted in big pieces; a generated mesh's texture comes in hundreds of crumbs;
- triangles, and height on screen in game pixels (Render Scaling applied);
- the render at game size: lightness spread, colourfulness, and "big shapes": how much of the light-and-dark
  variation is still there after a blur of a twelfth of the figure's height. Painted art keeps its big light and
  dark masses; noise averages away.

Numbers find "outside the range"; they cannot say "belongs". The lineup is for that judgement, which is the user's;
report.md lists the questions and the change that answers each "no".

Rendering needs Blender (5.x): --blender, or LH_BLENDER, or the default install path. Scale: a human (the Thug Boss,
71.2 units with Render Scaling) is 65 game pixels tall, measured in game 2026-12-22 on Raymundo; the camera is 30
degrees above the ground (assumed from the floor tiles' 2:1 diamonds).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import enemyedit_core as ec
import enemyedit_preview as pv
import gr2_fit
import gr2_mesh_writer as mw
import gr2_texture_writer as tw
import png_io
from gr2_to_gltf import _group_repeated_records, field, flat
from icontool import Library

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "artcheck_baseline.json"
OUT = HERE / "artcheck_out"
DEFAULT_GAME = Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Lionheart - Legacy of the Crusader")
DEFAULT_BLENDER = Path(r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe")
PX_PER_UNIT = 65 / 71.2          # game pixels per model unit: the Thug Boss is 65 px tall on screen
SUPER = 4                        # renders are made this many times game size, then averaged down
ELEVATION, AZIMUTH = 30, 30
FLOOR = (74, 64, 56)             # a Gate District paving colour, behind the lineup
BIG_ISLAND = 0.02                # an island of 2% of the UV area or more counts as a big piece

MEASURES = [  # key, label, what a low value means, what a high value means
    ("tex_size", "texture size (longer side)", "", ""),
    ("tex_light", "texture lightness (median)", "dark", "light"),
    ("tex_spread", "texture light-dark spread", "flat", "harsh"),
    ("tex_colour", "texture colourfulness", "grey", "saturated"),
    ("tex_hued", "texture share with a clear hue", "grey", "tinted"),
    ("islands", "UV islands on the body", "few big pieces", "many pieces"),
    ("big_share", "texture area in big pieces", "crumbs", "big pieces"),
    ("tris", "triangles", "simple", "dense"),
    ("height_px", "height on screen (game px)", "small", "tall"),
    ("fig_light", "on screen: lightness (median)", "dark", "light"),
    ("fig_spread", "on screen: light-dark spread", "murky", "contrasty"),
    ("fig_colour", "on screen: colourfulness", "grey", "saturated"),
    ("big_shapes", "on screen: big shapes kept", "noise", "big masses"),
]


# ---------------------------------------------------------------------------
# pixels
# ---------------------------------------------------------------------------

def lightness(r, g, b):
    return (max(r, g, b) + min(r, g, b)) / 510


def colourfulness(r, g, b):
    return (max(r, g, b) - min(r, g, b)) / 255


def hue(r, g, b):
    mx, mn = max(r, g, b), min(r, g, b)
    if mx == mn:
        return 0.0
    d = mx - mn
    h = ((g - b) / d) % 6 if mx == r else (b - r) / d + 2 if mx == g else (r - g) / d + 4
    return h / 6


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * (len(xs) - 1) + 0.5))] if xs else 0.0


def texture_stats(w, h, px):
    bpp = len(px) // (w * h)
    step = max(1, (w * h) // 6000)
    light, colour, hued = [], [], 0
    for i in range(0, w * h, step):
        r, g, b = px[i * bpp:i * bpp + 3]
        if bpp == 4 and px[i * bpp + 3] < 128:
            continue
        light.append(lightness(r, g, b))
        c = colourfulness(r, g, b)
        colour.append(c)
        hued += c > 0.08
    if not light:
        return None
    return {"tex_size": max(w, h), "tex_light": pct(light, .5), "tex_spread": pct(light, .9) - pct(light, .1),
            "tex_colour": pct(colour, .5), "tex_hued": hued / len(light)}


def shrink(w, h, rgba, f):
    """Area-average an RGBA image by an integer factor, alpha-weighted so transparent edges do not darken it."""
    nw, nh = w // f, h // f
    out = bytearray(nw * nh * 4)
    for ty in range(nh):
        for tx in range(nw):
            acc = [0, 0, 0, 0]
            for y in range(ty * f, ty * f + f):
                for x in range(tx * f, tx * f + f):
                    i = (y * w + x) * 4
                    a = rgba[i + 3]
                    acc[0] += rgba[i] * a
                    acc[1] += rgba[i + 1] * a
                    acc[2] += rgba[i + 2] * a
                    acc[3] += a
            o = (ty * nw + tx) * 4
            if acc[3]:
                out[o:o + 4] = bytes((round(acc[0] / acc[3]), round(acc[1] / acc[3]), round(acc[2] / acc[3]),
                                      round(acc[3] / (f * f))))
    return nw, nh, bytes(out)


def figure_stats(w, h, rgba):
    """Measures of a game-size render: its height, and its lightness, spread, colour and big shapes."""
    rows = [y for y in range(h) if any(rgba[(y * w + x) * 4 + 3] >= 128 for x in range(w))]
    if not rows:
        return {}
    lum = [[None] * w for _ in range(h)]
    light, colour = [], []
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 4
            if rgba[i + 3] >= 128:
                r, g, b = rgba[i:i + 3]
                lum[y][x] = lightness(r, g, b)
                light.append(lum[y][x])
                colour.append(colourfulness(r, g, b))
    height = rows[-1] - rows[0] + 1
    rad = max(1, round(height / 12))
    mean = sum(light) / len(light)
    var = sum((v - mean) ** 2 for v in light) / len(light)
    blurred = []
    for y in range(h):
        for x in range(w):
            if lum[y][x] is None:
                continue
            vals = [lum[yy][xx] for yy in range(max(0, y - rad), min(h, y + rad + 1))
                    for xx in range(max(0, x - rad), min(w, x + rad + 1)) if lum[yy][xx] is not None]
            blurred.append(sum(vals) / len(vals))
    bm = sum(blurred) / len(blurred)
    bvar = sum((v - bm) ** 2 for v in blurred) / len(blurred)
    return {"height_px": height, "fig_light": pct(light, .5), "fig_spread": pct(light, .9) - pct(light, .1),
            "fig_colour": pct(colour, .5), "big_shapes": bvar / var if var else 0.0}


# ---------------------------------------------------------------------------
# the model file
# ---------------------------------------------------------------------------

def uv_islands(mesh):
    """Islands of the mesh's UV layout: triangles joined through shared vertices (the exporter splits vertices at
    UV seams, so index-connected is UV-connected). Returns (count, share of UV area in islands of BIG_ISLAND+)."""
    verts = field(field(mesh, "PrimaryVertexData").value, "Vertices").value
    uv = [flat(field(v, "TextureCoordinates0")) for v in verts]
    idx = [e.value for e in field(field(mesh, "PrimaryTopology").value, "Indices").value]
    parent = list(range(len(uv)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for t in range(0, len(idx) - 2, 3):
        a, b, c = (find(i) for i in idx[t:t + 3])
        parent[b] = a
        parent[find(c)] = a
    area = {}
    for t in range(0, len(idx) - 2, 3):
        (x0, y0), (x1, y1), (x2, y2) = (uv[i][:2] for i in idx[t:t + 3])
        r = find(idx[t])
        area[r] = area.get(r, 0.0) + abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)) / 2
    total = sum(area.values()) or 1.0
    return len(area), sum(a for a in area.values() if a >= BIG_ISLAND * total) / total


def model_measures(lib: Library, ref: str) -> dict:
    info = ec.model_info(lib, ref)
    if not info.exists or not info.mesh:
        raise FileNotFoundError(f"no model {ref}")
    raw = lib.read("Resources/" + info.mesh + ".MODEL.GR2")
    tpl = gr2_fit.Template(raw)
    out = {"mesh": info.mesh, "scaling": float(info.scaling or 1)}
    tris = 0
    for m in tpl.meshes.values():
        tris += len(field(field(m, "PrimaryTopology").value, "Indices").value) // 3
    out["tris"] = tris
    out["islands"], out["big_share"] = uv_islands(tpl.meshes[tpl.body])
    k = tpl.texture_index()
    if k is not None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.gr2"
            p.write_bytes(raw)
            w, h, px, _ = tw.read_back(p, k)
        out.update(texture_stats(w, h, px) or {})
    return out


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def blender_path(arg: str | None) -> Path:
    p = Path(arg or os.environ.get("LH_BLENDER") or DEFAULT_BLENDER)
    if not p.is_file():
        raise FileNotFoundError(f"Blender not found at {p}; pass --blender or set LH_BLENDER")
    return p


def render(lib: Library, refs: list[str], folder: Path, blender: Path, log=print) -> dict:
    """Render each model at SUPER x game size into folder; returns {ref: (w, h, rgba) at game size}."""
    cache = pv.ModelCache(lib)
    jobs, names = [], {}
    for n, ref in enumerate(refs):
        log(f"  exporting {ref}")
        out = folder / f"r{n:03d}.png"
        jobs.append({"gltf": str(cache.build(ref)), "out": str(out),
                     "scaling": float(ec.model_info(lib, ref).scaling or 1)})
        names[str(out)] = ref
    spec = folder / "jobs.json"
    spec.write_text(json.dumps({"px_per_unit": PX_PER_UNIT, "supersample": SUPER, "elevation": ELEVATION,
                                "azimuth": AZIMUTH, "jobs": jobs}))
    log(f"  rendering {len(jobs)} in Blender")
    r = subprocess.run([str(blender), "-b", "--factory-startup", "-P", str(HERE / "artcheck_render.py"), "--",
                        str(spec)], capture_output=True, text=True)
    got = {}
    for line in r.stdout.splitlines():
        if line.startswith("ARTCHECK-OK "):
            o = json.loads(line[len("ARTCHECK-OK "):])["out"]
            w, h, rgba = png_io.read_rgba(o)
            got[names[o]] = shrink(w, h, bytes(rgba), SUPER) + ((w, h, bytes(rgba)),)
        elif line.startswith("ARTCHECK-FAIL"):
            log("  " + line)
    if not got:
        raise RuntimeError("Blender rendered nothing:\n" + r.stdout[-1500:] + r.stderr[-1500:])
    return got


# ---------------------------------------------------------------------------
# baseline and comparison
# ---------------------------------------------------------------------------

def baseline_refs(lib: Library) -> list[str]:
    return [r for r in ec.creature_models(lib) if r.startswith(("Characters/Monsters/", "Characters/NPC/"))]


def measure_all(lib: Library, refs: list[str], blender: Path, log=print) -> tuple[dict, dict]:
    rows = {}
    for ref in refs:
        try:
            rows[ref] = model_measures(lib, ref)
        except Exception as e:                     # a few shipped models have no mesh or an unreadable texture
            log(f"  skipped {ref}: {str(e)[:80]}")
    with tempfile.TemporaryDirectory() as d:
        pics = render(lib, list(rows), Path(d), blender, log)
    for ref, (w, h, rgba, _big) in pics.items():
        rows[ref].update(figure_stats(w, h, rgba))
    return rows, pics


def ranges(base: dict) -> dict:
    out = {}
    for key, *_ in MEASURES:
        vals = [r[key] for r in base.values() if key in r]
        if vals:
            out[key] = (pct(vals, .05), pct(vals, .5), pct(vals, .95))
    return out


EDGE = 0.15


def edges(base: dict, row: dict) -> list[tuple[str, str, str]]:
    """The measures on which `row` is in the outer EDGE of shipped models: [(key, label, low or high word)]."""
    out = []
    for key, label, low, high in MEASURES:
        if not low or key not in row:
            continue
        vals = sorted(r[key] for r in base.values() if key in r)
        if row[key] < pct(vals, EDGE):
            out.append((key, label, low))
        elif row[key] > pct(vals, 1 - EDGE):
            out.append((key, label, high))
    return out


def nearest(base: dict, mine: dict, n: int) -> list[str]:
    rg = ranges(base)
    keys = [k for k in rg if k in mine and rg[k][2] > rg[k][0]]

    def dist(r):
        return sum(((r[k] - mine[k]) / (rg[k][2] - rg[k][0])) ** 2 for k in keys if k in r)
    return sorted(base, key=dist)[:n]


def fmt(key, v):
    if v is None:
        return "-"
    if key in ("tex_size", "islands", "tris", "height_px"):
        return f"{v:.0f}"
    return f"{v:.2f}"


# ---------------------------------------------------------------------------
# the lineup picture
# ---------------------------------------------------------------------------

def lineup(pics: list[tuple], gap: int = 6) -> tuple[int, int, bytes]:
    """Top row: each figure at game size, every pixel drawn 3x3. Bottom row: the 4x renders. Feet on one line."""
    small = [(w * 3, h * 3, _nearest3(w, h, rgba)) for w, h, rgba, _ in pics]
    big = [b for *_, b in pics]
    width = max(sum(w for w, _, _ in small), sum(w for w, _, _ in big)) + gap * (len(pics) + 1)
    top = max(h for _, h, _ in small) + 2 * gap
    height = top + max(h for _, h, _ in big) + gap
    canvas = bytearray(bytes(FLOOR) * (width * height))

    def paste(x0, y0, w, h, rgba):
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 4
                a = rgba[i + 3] / 255
                if a:
                    o = (y0 + y) * width + x0 + x
                    for c in range(3):
                        canvas[o * 3 + c] = round(rgba[i + c] * a + canvas[o * 3 + c] * (1 - a))
    for row, base in ((small, top - gap), (big, height - gap)):
        x = gap
        for w, h, rgba in row:
            paste(x, base - h, w, h, rgba)
            x += w + gap
    return width, height, bytes(canvas)


def _nearest3(w, h, rgba):
    out = bytearray()
    for y in range(h):
        row = bytearray()
        for x in range(w):
            row += rgba[(y * w + x) * 4:(y * w + x) * 4 + 4] * 3
        out += row * 3
    return bytes(out)


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

QUESTIONS = """\
## Review (the art director's questions)

Look at lineup.png: the top row is what the player sees, the bottom row is the detail. Each "no" has a change.

1. At game size, can you tell what it is and which way it faces? No: change the silhouette (pose, proportions
   with reproportion.py, a bigger weapon or crest), not the texture.
2. Does it break into three or four big light and dark masses (head, torso, limbs, weapon), like its peers? No: the
   texture is noise at this size. Re-bake it into a few big UV islands and simplify it (docs/art-check.md).
3. Is its light and colour in the family of its peers? No: match its palette to a peer (lighter, warmer, more
   colour), or regenerate the source image with the peers' look in the prompt.
4. Does it look painted like its peers, not scanned or photographic? No: regenerate in a painted style, or paint
   over the re-baked texture.
5. Is its size right for what it is, next to its peers? No: Render Scaling in its MODEL.TXT.
6. Is it different enough from its peers to be worth adding? No: change the silhouette first, colour second.
"""


def check(lib: Library, ref: str, peers: list[str], blender: Path, log=print, fill: int = 0) -> Path:
    """Measure and render `ref` beside `peers` (names matched against the shipped models); with none, or with
    `fill`, the shipped models nearest on the measures make up the lineup to four."""
    base = json.loads(BASELINE.read_text())["models"] if BASELINE.is_file() else {}
    if not base:
        log("no artcheck_baseline.json: run `python artcheck.py baseline` first for the shipped ranges")
    mine = model_measures(lib, ref)
    shipped = baseline_refs(lib) if not base else list(base)
    chosen = []
    for p in peers:
        hits = ([r for r in shipped if r.lower() == p.lower()]          # a full path names one model exactly
                or [r for r in shipped if p.lower() in r.lower() and r != ref])
        if not hits:
            raise ValueError(f"no shipped model matches {p!r}")
        chosen += [h for h in hits[:1] if h not in chosen]
    name = ref.rsplit("/", 1)[-1]
    folder = OUT / name
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        pics = render(lib, [ref] + chosen, Path(d), blender, log)
    mine.update(figure_stats(*pics[ref][:3]))
    if (not chosen or fill) and base:
        extra = [r for r in nearest(base, mine, 4 + len(chosen)) if r not in chosen][:fill or 4]
        chosen += extra
        with tempfile.TemporaryDirectory() as d:
            pics.update(render(lib, extra, Path(d), blender, log))
    order = [ref] + [c for c in chosen if c in pics]
    w, h, rgb = lineup([pics[r] for r in order])
    png_io.write_rgb(folder / "lineup.png", w, h, rgb)

    rg = ranges(base) if base else {}
    peer_rows = {c: (base.get(c) or {**model_measures(lib, c), **figure_stats(*pics[c][:3])}) for c in order[1:]}
    lines = [f"# Art check: {name}", "", f"Model `{ref}` (mesh `{mine['mesh']}`, Render Scaling {mine['scaling']}).",
             "", "lineup.png, left to right: " + ", ".join(r.rsplit("/", 1)[-1] for r in order) + ".", ""]
    head = "| Measure | " + name + " | shipped 5% / median / 95% | " + " | ".join(
        c.rsplit("/", 1)[-1] for c in order[1:]) + " |"
    lines += [head, "|" + "---|" * (3 + len(order) - 1)]
    flags = []
    for key, label, low, high in MEASURES:
        v = mine.get(key)
        r = rg.get(key)
        mark = ""
        if v is not None and r and low:
            if v < r[0]:
                mark = " **low**"
                flags.append(f"- {label}: {fmt(key, v)}, below 95% of shipped models ({low})")
            elif v > r[2]:
                mark = " **high**"
                flags.append(f"- {label}: {fmt(key, v)}, above 95% of shipped models ({high})")
        rtxt = " / ".join(fmt(key, x) for x in r) if r else "-"
        lines.append(f"| {label} | {fmt(key, v)}{mark} | {rtxt} | " +
                     " | ".join(fmt(key, peer_rows[c].get(key)) for c in order[1:]) + " |")
    lines += ["", "## Outside the shipped range", ""] + (flags or ["- nothing: every measure is inside the range "
                                                                   "of 90% of shipped models"])
    if base:
        mine_edges = edges(base, mine)
        counts = [len(edges(base, r)) for r in base.values()]
        share = sum(c >= len(mine_edges) for c in counts) / len(counts)
        lines += ["", "## At the edge", "",
                  f"{len(mine_edges)} measures sit in the outer 15% of shipped models on one side; "
                  f"{share:.0%} of shipped models have that many or more (median {pct(counts, .5):.0f}). "
                  "Any one shipped model can be extreme on a measure or two; a new one that is at the edge on many at "
                  "once is what looks out of place.", ""]
        lines += [f"- {label}: {fmt(key, mine[key])} ({side})" for key, label, side in mine_edges]
    lines += ["", QUESTIONS]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log(f"wrote {folder / 'report.md'} and lineup.png")
    return folder


def summary(folder: Path) -> dict:
    """What a report found, for a dialog: {'edges', 'share', 'median', 'outside': [lines], 'peers': [names],
    'lineup', 'report'}. edges is None when there was no baseline to compare with."""
    text = (Path(folder) / "report.md").read_text(encoding="utf-8")
    out = {"edges": None, "share": None, "median": None, "outside": [], "peers": [],
           "lineup": Path(folder) / "lineup.png", "report": Path(folder) / "report.md"}
    m = re.search(r"(\d+) measures sit in the outer 15%.*?; (\d+)% of shipped models have that many or more "
                  r"\(median (\d+)\)", text)
    if m:
        out["edges"], out["share"], out["median"] = int(m.group(1)), int(m.group(2)) / 100, int(m.group(3))
    sect = text.split("## Outside the shipped range", 1)[-1].split("\n## ", 1)[0]
    out["outside"] = [ln[2:] for ln in sect.splitlines() if ln.startswith("- ") and not ln.startswith("- nothing")]
    m = re.search(r"lineup\.png, left to right: (.+)\.", text)
    if m:
        out["peers"] = m.group(1).split(", ")[1:]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "baseline"):
        s = sub.add_parser(name)
        s.add_argument("--game", type=Path, default=DEFAULT_GAME)
        s.add_argument("--blender")
        if name == "check":
            s.add_argument("model", help='a model path, as the enemy editor shows it: "Characters/Monsters/..."')
            s.add_argument("--mod", type=Path)
            s.add_argument("--peers", default="", help="comma-separated parts of shipped model paths")
    a = ap.parse_args(argv)
    vanilla = a.game / "data.dat.vanilla.bak"
    blender = blender_path(a.blender)
    if a.cmd == "baseline":
        lib = Library(vanilla)
        rows, _ = measure_all(lib, baseline_refs(lib), blender)
        BASELINE.write_text(json.dumps({"about": "artcheck.py baseline: every shipped Characters/Monsters and "
                                        "Characters/NPC model", "px_per_unit": PX_PER_UNIT, "models": rows},
                                       indent=1, sort_keys=True))
        print(f"wrote {BASELINE} ({len(rows)} models)")
        return 0
    lib = Library(vanilla, a.mod)
    check(lib, a.model, [p.strip() for p in a.peers.split(",") if p.strip()], blender)
    return 0


if __name__ == "__main__":
    sys.exit(main())
