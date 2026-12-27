"""A creature made from nothing shipped: the serpent's skeleton, mesh, texture and every clip are built here.

    python examples/serpent/build_serpent.py OUT_DIR
    python gr2_rig_writer.py build "Characters/Monsters/Undead/Ghoul Male" "Characters/Monsters/Serpent" \\
        OUT_DIR/serpent.gltf --mod mods/my-mod --texture OUT_DIR/serpent.png

writes OUT_DIR/serpent.gltf (+ .bin) and OUT_DIR/serpent.png. The glTF is in the game's axes (Z up, the creature facing
-Y), as gr2_to_gltf exports and gr2_rig_writer reads. The shipped creature named to gr2_rig_writer is only the
container (file layout, material slot, clip sidecars and their triggers): its skeleton, mesh and motion are all
replaced. Its clip names are what the serpent supplies, so a can written for it (Attack matches Attack01/02) works.

The skeleton: Bip01 at the middle of the body, lying on the ground; a tail of eight bones and a nub behind it; a neck
of five bones rising in front to a raised head (Bip01 Head, with its nub at the snout) and a jaw under it. Every bone
is unrotated at rest, so a clip's rotations are about the world axes as the creature stands: z turns side to side,
x pitches up and down, y rolls.

The clips follow the Ghoul Male's names and its trigger timing (a trigger fires at a percentage of the clip): the
strike lands at 28% of Attack01 and 73% of Attack02, the cast launches at 50% of SpellCast.
"""
from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import png_io  # noqa: E402

GROUND = 14.0                      # the body's centre height lying down: its radius at the middle
SCALE = 0.7                        # the numbers below are at 1; the Ghoul Male stands 107 high, so this rears to 66

# ---------------------------------------------------------------------------
# skeleton
# ---------------------------------------------------------------------------

TAIL = [(0.0, 26.0 * k, GROUND - 1.0 * k) for k in range(1, 9)]          # Tail1..Tail8, straight back, thinning
NECK = [(0.0, -22.0, 16.0), (0.0, -36.0, 30.0), (0.0, -46.0, 46.0), (0.0, -52.0, 62.0), (0.0, -56.0, 76.0)]
HEAD = (0.0, -62.0, 86.0)
BONES = ([("Bip01", None, (0.0, 0.0, GROUND))]
         + [(f"Bip01 Tail{k + 1}", "Bip01" if k == 0 else f"Bip01 Tail{k}", p) for k, p in enumerate(TAIL)]
         + [("Bip01 TailNub", "Bip01 Tail8", (0.0, 230.0, 4.0))]
         + [(f"Bip01 Neck{k + 1}", "Bip01" if k == 0 else f"Bip01 Neck{k}", p) for k, p in enumerate(NECK)]
         + [("Bip01 Head", "Bip01 Neck5", HEAD),
            ("Bip01 HeadNub", "Bip01 Head", (0.0, -98.0, 84.0)),
            ("Bip01 Jaw", "Bip01 Head", (0.0, -64.0, 80.0)),
            ("Bip01 JawNub", "Bip01 Jaw", (0.0, -94.0, 78.0))])
BONES = [(n, par, tuple(SCALE * c for c in p)) for n, par, p in BONES]
NAMES = [b[0] for b in BONES]
POS = {b[0]: b[2] for b in BONES}
PARENT = {b[0]: b[1] for b in BONES}

# the centre line through the body, tail tip to snout, and who owns each stretch of it (a bone owns the way to its child)
LINE = ["Bip01 TailNub"] + [f"Bip01 Tail{k}" for k in range(8, 0, -1)] + ["Bip01"] + \
       [f"Bip01 Neck{k}" for k in range(1, 6)] + ["Bip01 Head", "Bip01 HeadNub"]


def owner(a: str, b: str) -> str:
    """the bone owning the stretch between two neighbours on the line: the one nearer the root"""
    def depth(n):
        d = 0
        while PARENT[n]:
            n, d = PARENT[n], d + 1
        return d
    return a if depth(a) < depth(b) else b


# ---------------------------------------------------------------------------
# mesh
# ---------------------------------------------------------------------------

def radius(s: float) -> float:
    """body radius at s, 0 at the tail tip to 1 at the snout"""
    knots = [(0.0, 1.5), (0.25, 7.0), (0.5, 13.5), (0.6, 13.0), (0.78, 9.0), (0.86, 10.0), (0.92, 11.5), (0.97, 8.0),
             (1.0, 3.0)]
    for (s0, r0), (s1, r1) in zip(knots, knots[1:]):
        if s <= s1:
            t = (s - s0) / (s1 - s0)
            t = t * t * (3 - 2 * t)
            return SCALE * (r0 + (r1 - r0) * t)
    return SCALE * knots[-1][1]


def _catmull(p0, p1, p2, p3, t):
    return tuple(0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t * t
                        + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t ** 3) for k in range(3))


def centre_line(tail_per=2, per=3):
    """points along the line with (segment index, fraction) for skinning: `tail_per` rings a tail bone, `per` the rest,
    so the shipped creatures' few hundred triangles are not overshot"""
    pts = [POS[n] for n in LINE]
    out = []
    root = LINE.index("Bip01")
    for j in range(len(pts) - 1):
        p0, p3 = pts[max(0, j - 1)], pts[min(len(pts) - 1, j + 2)]
        n = tail_per if j < root else per
        for i in range(n):
            f = i / n
            out.append((_catmull(p0, pts[j], pts[j + 1], p3, f), j, f))
    out.append((pts[-1], len(pts) - 2, 1.0))
    return out


def _norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return tuple(x / n for x in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


BODY_V = 0.75          # the body's share of the texture, tail tip at 0
HEAD_V = 0.79          # the head is painted from HEAD_V to HEAD_END
HEAD_END = 0.955
MOUTH_UV = (0.25, 0.983)   # solid patches above the head: the inside of the mouth, and the fangs
FANG_UV = (0.75, 0.983)
UPPER = {6, 7, 8, 0, 1, 2}     # ring columns of the upper head (0 the back); 2 and 6 are the lips
LOWER = {2, 3, 4, 5, 6}        # the jaw's; its lips are copies of 2 and 6 that move with the jaw


def _weights(ww: dict) -> tuple[list, list]:
    items = sorted(ww.items(), key=lambda e: -e[1])[:4]
    tot = sum(v for _, v in items)
    return ([NAMES.index(b) for b, _ in items] + [0] * (4 - len(items)),
            [v / tot for _, v in items] + [0.0] * (4 - len(items)))


def build_mesh(sides=8):
    """The body as rings round the centre line. Behind the head the rings are whole; from the back of the head to
    the snout the skin splits along the mouth line, the upper half moving with the head and the lower with the jaw,
    so the mouth opens. Inside it are a palate and a floor painted as the mouth, and two fangs on the upper jaw, short
    enough to stay inside it when it shuts."""
    assert sides == 8, "the mouth's columns are laid out for eight sides"
    line = centre_line()
    L = [0.0]
    for (a, _, _), (b, _, _) in zip(line, line[1:]):
        L.append(L[-1] + math.dist(a, b))
    total = L[-1]
    head_from = line.index(next(x for x in line if x[1] == LINE.index("Bip01 Head")))
    s_head = L[head_from]
    rings = len(line)
    pos, nrm, uv, joints, weights, idx = [], [], [], [], [], []

    def vert(p, n, t, ww):
        pos.append(tuple(p))
        nrm.append(_norm(n))
        uv.append(t)
        j, w = _weights(ww)
        joints.append(j)
        weights.append(w)
        return len(pos) - 1

    def tri(a, b, c):
        """add a triangle wound to face the way its vertices' normals point"""
        u = [pos[b][k] - pos[a][k] for k in range(3)]
        v = [pos[c][k] - pos[a][k] for k in range(3)]
        fn = _cross(u, v)
        if sum(fn[k] * (nrm[a][k] + nrm[b][k] + nrm[c][k]) for k in range(3)) < 0:
            b, c = c, b
        idx.extend((a, b, c))

    col = []                   # col[ring][k]: the vertex at column k; low[ring][k]: the jaw's lip copy
    low = []
    frame = []                 # (centre, side, up, radius) per ring
    for r_i, ((c, j, f), s) in enumerate(zip(line, L)):
        nxt = line[min(r_i + 1, rings - 1)][0]
        prv = line[max(r_i - 1, 0)][0]
        T = _norm(tuple(nxt[k] - prv[k] for k in range(3)))      # towards the snout
        side = _norm(_cross(T, (0.0, 0.0, 1.0)))                    # creature's left or right; the ring's x
        up = _norm(_cross(side, T))
        r = radius(s / total)
        frame.append((c, side, up, r))
        in_head = r_i >= head_from
        split = r_i > head_from
        own = owner(LINE[j], LINE[j + 1])
        prev_own = owner(LINE[j - 1], LINE[j]) if j > 0 else own
        next_own = owner(LINE[j + 1], LINE[j + 2]) if j + 2 < len(LINE) else own
        w = {own: 1.0}
        if f < 0.3 and prev_own != own:
            b = 0.5 * (0.3 - f) / 0.3
            w = {own: 1 - b, prev_own: b}
        elif f > 0.7 and next_own != own:
            b = 0.5 * (f - 0.7) / 0.3
            w = {own: 1 - b, next_own: b}
        v = BODY_V * s / s_head if not in_head else HEAD_V + (HEAD_END - HEAD_V) * (s - s_head) / (total - s_head)
        row, lrow = [], {}
        for k in range(sides + 1):                                   # a repeated first column closes the seam
            a = 2 * math.pi * k / sides                              # 0 on the back, pi under the belly
            sx, sz = (1.35, 0.75) if in_head else (1.15, 0.9)      # a flattened head; the body a little wide
            d = tuple(side[m] * math.sin(a) * sx + up[m] * math.cos(a) * sz for m in range(3))
            p = tuple(c[m] + d[m] * r for m in range(3))
            if split:
                ww = {"Bip01 Jaw": 1.0} if k % sides in (3, 4, 5) else dict(w)
            else:
                ww = dict(w)
                if in_head and math.cos(a) < 0.2:                   # the back corner of the mouth: blended
                    jw = min(1.0, (0.2 - math.cos(a)) / 0.6)
                    ww = {bn: x * (1 - jw) for bn, x in ww.items()}
                    ww["Bip01 Jaw"] = ww.get("Bip01 Jaw", 0.0) + jw
            row.append(vert(p, d, (k / sides, v), ww))
            if split and k in (2, 6):
                lrow[k] = vert(p, d, (k / sides, v), {"Bip01 Jaw": 1.0})
        col.append(row)
        low.append(lrow)

    def at(r_i, k, quad):
        """column k of ring r_i as the quad starting at column `quad` sees it: the jaw's lip copy on the jaw side"""
        if k in low[r_i] and ((k == 2 and quad == 2) or (k == 6 and quad == 5)):
            return low[r_i][k]
        return col[r_i][k]

    for r_i in range(rings - 1):
        for k in range(sides):
            a0, a1 = at(r_i, k, k), at(r_i, k + 1, k)
            b0, b1 = at(r_i + 1, k, k), at(r_i + 1, k + 1, k)
            tri(a0, b1, b0)
            tri(a0, a1, b1)

    # the tail tip closes to a point; the snout to two, one for each jaw
    c0 = vert(line[0][0], tuple(line[0][0][m] - line[1][0][m] for m in range(3)), (0.5, 0.0),
              dict(zip(*[[NAMES[i] for i in joints[col[0][0]]], weights[col[0][0]]])))
    for k in range(sides):
        tri(col[0][k], col[0][k + 1], c0)
    end, last = line[-1][0], rings - 1
    out = tuple(end[m] - line[-2][0][m] for m in range(3))
    tip_up = vert(end, out, (0.5, HEAD_END), {"Bip01 Head": 1.0})
    tip_lo = vert(end, out, (0.5, HEAD_END), {"Bip01 Jaw": 1.0})
    for k in range(sides):
        if k in (2, 3, 4, 5):
            tri(at(last, k, k), at(last, k + 1, k), tip_lo)
        else:
            tri(col[last][k], col[last][k + 1], tip_up)

    # inside the mouth: a palate along the upper lips and a floor just below the lower ones
    pal, flo = [], []
    for r_i in range(head_from, rings):
        c, side, up, r = frame[r_i]
        down = tuple(-x for x in up)
        lips = [pos[col[r_i][k]] for k in (2, 6)]
        jw = {"Bip01 Jaw": 1.0} if r_i > head_from else dict(zip([NAMES[i] for i in joints[col[r_i][3]]],
                                                                  weights[col[r_i][3]]))
        hw = dict(zip([NAMES[i] for i in joints[col[r_i][2]]], weights[col[r_i][2]]))
        pal.append([vert(lp, down, MOUTH_UV, hw) for lp in lips])
        sunk = [tuple(lp[m] + (c[m] - lp[m]) * 0.1 - up[m] * 0.12 * r for m in range(3)) for lp in lips]   # inside the skin
        flo.append([vert(sp, up, MOUTH_UV, jw) for sp in sunk])
    for q in range(len(pal) - 1):
        for strip in (pal, flo):
            (a0, a1), (b0, b1) = strip[q], strip[q + 1]
            tri(a0, a1, b1)
            tri(a0, b1, b0)

    # two fangs hanging from the upper jaw, inside the closed mouth
    q = head_from + round(0.6 * (rings - 1 - head_from))
    c, side, up, r = frame[q]
    fwd = _norm(_cross(up, side))
    down = tuple(-x for x in up)
    for k in (2, 6):
        lip = pos[col[q][k]]
        base = tuple(lip[m] + (c[m] - lip[m]) * 0.4 + up[m] * 0.04 * r for m in range(3))
        tip = tuple(base[m] - up[m] * 0.58 * r for m in range(3))      # inside the jaw when shut
        ring3 = []
        for i in range(3):
            ang = 2 * math.pi * i / 3
            off = tuple((side[m] * math.cos(ang) + fwd[m] * math.sin(ang)) * 0.14 * r for m in range(3))
            ring3.append(vert(tuple(base[m] + off[m] for m in range(3)), off, FANG_UV, {"Bip01 Head": 1.0}))
        t = vert(tip, down, FANG_UV, {"Bip01 Head": 1.0})
        for i in range(3):
            tri(ring3[i], ring3[(i + 1) % 3], t)
    return pos, nrm, uv, joints, weights, idx


def _hash(x: int, y: int) -> float:
    h = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h & 0xFFFF) / 0xFFFF


def _mix(a, b, t):
    return tuple(a[k] + (b[k] - a[k]) * t for k in range(3))


BASE = (96, 84, 62)         # a dull olive-brown, graded to sit by the Ghoul Male (texture lightness about 0.26)
SADDLE = (50, 40, 32)       # dark brown saddles, big enough to read at game size
RIM = (126, 110, 80)        # a paler rim round each saddle: the light-dark mass the art check asks for
BELLY = (150, 138, 108)
EYE = (214, 168, 44)        # amber; painted, as the shipped creatures' eyes are


def texture(size=256) -> bytes:
    """u runs round the body (0 the back, 0.5 the belly), v along it: the body from the tail tip (0) to BODY_V, the
    head from HEAD_V to the snout (1). Big dark saddles with pale rims down the back, spots on the flanks, a cream
    belly, and on the head a dark cap, a dark stripe back from each amber eye, and a cream chin."""
    rgb = bytearray()
    for y in range(size):
        v = (y + 0.5) / size
        for x in range(size):
            u = (x + 0.5) / size
            back = math.cos(2 * math.pi * u)                  # 1 on the back, -1 under the belly
            col = BASE
            if v < HEAD_V:
                t = min(v / BODY_V, 1.0)                     # tail tip 0 .. head 1
                ph = (t * 11.0) % 1.0 - 0.5                  # eleven saddles
                half = 0.14 + 0.09 * max(back, 0.0)          # wider on the spine: an hourglass
                d = abs(ph)
                if back > -0.35:
                    if d < half:
                        col = SADDLE
                    elif d < half + 0.05:
                        col = RIM
                    elif -0.35 < back < 0.15 and abs(((t * 11.0 + 0.5) % 1.0) - 0.5) < 0.12:
                        col = _mix(SADDLE, BASE, 0.35)       # a flank spot between saddles
                if back < -0.45:
                    col = BELLY if int(t * 66) % 2 else _mix(BELLY, BASE, 0.25)   # belly plates
                elif back < -0.3:
                    col = _mix(col, BELLY, (-0.3 - back) / 0.15)
                if t > 0.93:                                  # the neck runs into the head's cap
                    col = _mix(col, SADDLE, (t - 0.93) / 0.07 * max(back, 0.0))
            elif v > HEAD_END + 0.005:
                col = (78, 22, 24) if u < 0.5 else (226, 214, 184)    # the mouth's inside, and the fangs
            else:
                h = min((v - HEAD_V) / (HEAD_END - HEAD_V), 1.0)  # the back of the head 0 .. the snout 1
                side = abs(math.sin(2 * math.pi * u))
                col = SADDLE if back > 0.55 else BASE
                if 0.15 < back <= 0.55 and h < 0.62:
                    col = _mix(SADDLE, BASE, 0.25)            # the stripe back from the eye
                if back < 0.0:
                    col = BELLY                               # chin and lips
                eu = min(abs(u - 0.16), abs(u - 0.84)) / 0.06
                ev = (h - 0.62) / 0.13
                r = eu * eu + ev * ev
                if r < 1.0:
                    col = (30, 20, 10) if eu < 0.22 and side > 0 else EYE      # a slit pupil
                elif r < 1.5:
                    col = (22, 16, 10)                        # a dark ring makes the eye read
            k = 0.94 + 0.12 * _hash(x, y)                     # a painted grain, not a flat fill
            rgb += bytes(max(0, min(255, int(c * k))) for c in col)
    return bytes(rgb)


# ---------------------------------------------------------------------------
# motion
# ---------------------------------------------------------------------------

def q_axis(axis, deg):
    a = math.radians(deg) / 2
    s = math.sin(a)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(a))


def q_mul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def _env(t, a, b, c, d):
    """0 before a, rising to 1 at b, held to c, falling to 0 at d (smooth)"""
    def sm(x):
        x = min(max(x, 0.0), 1.0)
        return x * x * (3 - 2 * x)
    if t <= b:
        return sm((t - a) / ((b - a) or 1e-9))
    return 1.0 - sm((t - c) / ((d - c) or 1e-9))


COIL = [-30, -22, 34, 28, -10]     # neck pitches drawn back into an S, the head held level
THROW = [24, 20, 10, -12, -18]     # the S straightened and thrown forward
BODY_COIL = [16, -22, 14]          # the front of the body curled sideways (Tail1..3 yaw) while it draws back
# When each strike's blow lands, as a share of the clip. Attack01 lands later than the Ghoul Male's 28% so the reach
# back has time to read; set the built model's timing to match with Strike timing... in the enemy editor (55%), or
# the damage lands before the bite.
HITS = {"Attack01": 0.55, "Attack02": 0.73}


def coil_env(f: float, hit: float) -> float:
    return _env(f, 0.04, hit - 0.14, hit - 0.08, hit - 0.02)


def throw_env(f: float, hit: float) -> float:
    return _env(f, hit - 0.08, hit, hit + 0.06, min(1.0, hit + 0.4))


def gape(f: float, hit: float) -> float:
    """the jaw (a positive pitch opens it: forward and down, as every bone here): opens as it draws back, wide through the throw, snaps shut on the blow, a beat held, then rests"""
    return _env(f, hit - 0.22, hit - 0.1, hit - 0.04, hit)     # shut by the blow, two keys at 30 a second


def strike_neck(f: float, hit: float, low: bool = False) -> list[float]:
    """Pitches for Neck1..5 and the head through a snake's strike, landing at `hit` of the clip: draw back into an S,
    snap it straight in under a tenth of the clip, hold, recoil. The head's pitch cancels the neck's, so it stays
    aimed at the target (a little down for the low strike) instead of nodding into the ground; it tips up a little
    as the jaw gapes, so the open mouth faces the target."""
    coil = coil_env(f, hit)
    throw = throw_env(f, hit)
    k = 1.25 if low else 1.0
    neck = [c * coil + k * th * throw for c, th in zip(COIL, THROW)]
    aim = (12 if low else 4) * throw - 10 * gape(f, hit)                    # down at the target; up to gape
    return neck + [aim - sum(neck)]


def pose(clip: str, t: float, dur: float) -> dict:
    """bone -> (pitch about x, yaw about z, roll about y) in degrees at time t, plus 'drop' for the root's height"""
    p = {n: [0.0, 0.0, 0.0] for n in NAMES}
    drop = 0.0
    w = 2 * math.pi / dur
    tail = [f"Bip01 Tail{k}" for k in range(1, 9)]
    neck = [f"Bip01 Neck{k}" for k in range(1, 6)]
    if clip in ("Idle", "Fidget"):
        for k, n in enumerate(tail):
            p[n][1] = (5 + k) * math.sin(w * t - 0.6 * k)
        for k, n in enumerate(neck):
            p[n][0] = 2.5 * math.sin(w * t)                                  # breathing
        turn = 0.0 if clip == "Idle" else 45.0 * math.sin(w * t)              # the fidget looks about
        for n in neck:
            p[n][1] += turn / 5 + (3 * math.sin(w * t * 2) if clip == "Idle" else 0)
        p["Bip01 Jaw"][0] = 10 * _env(t / dur, 0.4, 0.5, 0.55, 0.65) if clip == "Fidget" else 0.0
    elif clip == "Walk":
        p["Bip01"][1] = 8 * math.sin(w * t)
        for k, n in enumerate(tail):
            p[n][1] = 16 * math.sin(w * t - 0.75 * (k + 1))
        for k, n in enumerate(neck):
            p[n][1] = -7 * math.sin(w * t + 0.5 * k) / (k + 1)               # the head keeps its aim
    elif clip in ("Attack01", "Attack02"):
        f = t / dur
        hit = HITS[clip]
        for n, pitch in zip(neck + ["Bip01 Head"], strike_neck(f, hit, low=clip == "Attack02")):
            p[n][0] = pitch
        if clip == "Attack02":                                               # sways, picking its moment
            sway = 12 * math.sin(2 * math.pi * f / (hit - 0.1) * 1.5) * (1 - _env(f, 0.0, 0.05, hit - 0.2, hit - 0.08))
            for k, n in enumerate(neck):
                p[n][1] = sway * (1 - k / 5)
            p["Bip01 Head"][1] = -sway                                       # the head stays on its target
        p["Bip01 Jaw"][0] = 52 * gape(f, hit)                               # wide, then the bite
        coil, brace = coil_env(f, hit), throw_env(f, hit)
        for k, n in enumerate(tail):
            p[n][1] = (6 + 2 * k) * math.sin(w * t - 0.6 * k) * 0.5 * (1 - max(coil, brace))
            if k < len(BODY_COIL):
                p[n][1] += BODY_COIL[k] * coil * (1 - brace)                 # curled while drawn back, then thrown
    elif clip == "SpellCast":
        f = t / dur
        rear = _env(f, 0.0, 0.35, 0.65, 1.0)                                 # rear up high and hiss
        for n in neck:
            p[n][0] = -10 * rear
        p["Bip01 Head"][0] = 40 * rear                                       # still looking at its target
        p["Bip01 Jaw"][0] = 30 * _env(f, 0.3, 0.45, 0.6, 0.75)
        for k, n in enumerate(tail):
            p[n][1] = (6 + 2 * k) * math.sin(w * t - 0.6 * k) * 0.5
    elif clip == "Hit":
        f = t / dur
        jolt = _env(f, 0.0, 0.12, 0.2, 0.9)
        for n in neck:
            p[n][0] = -12 * jolt
            p[n][1] = 6 * jolt
        p["Bip01 Jaw"][0] = 20 * jolt
        for k, n in enumerate(tail):
            p[n][1] = 14 * jolt * math.sin(0.8 * k + 1)
    elif clip in ("Death", "GetUp"):
        f = t / dur
        g = _env(f, 0.0, 0.85, 1.0, 1.0) if clip == "Death" else 1.0 - _env(f, 0.15, 1.0, 1.0, 1.0)
        for k, n in enumerate(neck):
            p[n][0] = 19 * g                                                 # the head comes down to the ground
            p[n][1] = 8 * g * math.sin(k)
        p["Bip01"][2] = 75 * g                                               # onto its side
        drop = 4 * SCALE * g
        p["Bip01 Jaw"][0] = 25 * g
        for k, n in enumerate(tail):
            p[n][1] = 10 * g * math.sin(0.9 * k)
    return p, drop


CLIPS = {"Idle": 2.0, "Fidget": 2.0, "Walk": 1.2, "Attack01": 1.0, "Attack02": 1.2, "SpellCast": 1.4, "Hit": 0.8,
         "Death": 1.6, "GetUp": 1.6}
FPS = 30


def rotation(pyr):
    pitch, yaw, roll = pyr
    return q_mul(q_mul(q_axis(Z, yaw), q_axis(X, pitch)), q_axis(Y, roll))


# ---------------------------------------------------------------------------
# glTF
# ---------------------------------------------------------------------------

def write(out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    blob = bytearray()
    g = {"asset": {"version": "2.0", "generator": "build_serpent.py"}, "scene": 0, "scenes": [{"nodes": [0]}],
         "nodes": [], "meshes": [], "skins": [], "accessors": [], "bufferViews": [], "buffers": [], "animations": [],
         "materials": [{"name": "serpent"}]}

    def add(values, fmt, typ, comp=5126, minmax=False, target=None):
        while len(blob) % 4:
            blob.append(0)
        off = len(blob)
        for v in values:
            blob.extend(struct.pack("<" + fmt, *(v if isinstance(v, (list, tuple)) else [v])))
        bv = {"buffer": 0, "byteOffset": off, "byteLength": len(blob) - off}
        if target:
            bv["target"] = target
        g["bufferViews"].append(bv)
        a = {"bufferView": len(g["bufferViews"]) - 1, "componentType": comp, "count": len(values), "type": typ}
        if minmax:
            vals = [v if isinstance(v, (list, tuple)) else [v] for v in values]
            a["min"] = [min(v[k] for v in vals) for k in range(len(vals[0]))]
            a["max"] = [max(v[k] for v in vals) for k in range(len(vals[0]))]
        g["accessors"].append(a)
        return len(g["accessors"]) - 1

    # bones: nodes 0..n-1, local translation = head minus parent's head (all unrotated)
    for n, par, p in BONES:
        loc = p if par is None else tuple(p[k] - POS[par][k] for k in range(3))
        g["nodes"].append({"name": n, "translation": list(loc), "children": []})
    for i, (n, par, _) in enumerate(BONES):
        if par:
            g["nodes"][NAMES.index(par)]["children"].append(i)
    ibm = [(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -POS[n][0], -POS[n][1], -POS[n][2], 1) for n in NAMES]
    g["skins"].append({"joints": list(range(len(NAMES))), "inverseBindMatrices": add(ibm, "16f", "MAT4"),
                       "skeleton": 0})
    pos, nrm, uv, jo, we, idx = build_mesh()
    prim = {"attributes": {"POSITION": add(pos, "3f", "VEC3", minmax=True), "NORMAL": add(nrm, "3f", "VEC3"),
                           "TEXCOORD_0": add(uv, "2f", "VEC2"), "JOINTS_0": add(jo, "4H", "VEC4", 5123),
                           "WEIGHTS_0": add(we, "4f", "VEC4")},
            "indices": add(idx, "H", "SCALAR", 5123), "material": 0}
    g["meshes"].append({"name": "serpent", "primitives": [prim]})
    g["nodes"].append({"name": "serpent", "mesh": 0, "skin": 0})
    g["scenes"][0]["nodes"].append(len(g["nodes"]) - 1)

    for clip, dur in CLIPS.items():
        n = round(dur * FPS) + 1
        times = [dur * i / (n - 1) for i in range(n)]
        ti = add(times, "f", "SCALAR", minmax=True)
        an = {"name": clip, "samplers": [], "channels": []}
        frames = [pose(clip, tt, dur) for tt in times]
        for b_i, name in enumerate(NAMES):
            if name.endswith("Nub"):
                continue
            rots = [rotation(fr[0][name]) for fr, _ in zip(frames, times)]
            base = g["nodes"][b_i]["translation"]
            trans = [[base[0], base[1], base[2] - fr[1]] if name == "Bip01" else base for fr in frames]
            for path, vals, typ, fmt in (("rotation", rots, "VEC4", "4f"), ("translation", trans, "VEC3", "3f")):
                an["samplers"].append({"input": ti, "output": add(vals, fmt, typ), "interpolation": "LINEAR"})
                an["channels"].append({"sampler": len(an["samplers"]) - 1, "target": {"node": b_i, "path": path}})
        g["animations"].append(an)

    gl = out_dir / "serpent.gltf"
    g["buffers"].append({"uri": "serpent.bin", "byteLength": len(blob)})
    (out_dir / "serpent.bin").write_bytes(bytes(blob))
    gl.write_text(json.dumps(g))
    png = out_dir / "serpent.png"
    png_io.write_rgb(png, 256, 256, texture())
    return gl, png


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    gl, png = write(out)
    print(f"wrote {gl} and {png}: {len(NAMES)} bones, {len(CLIPS)} clips")
