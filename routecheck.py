"""Route check: can a shipped skeleton animate this mesh, should one be reproportioned, or does it need a new skeleton?

    python routecheck.py check MESH.glb [--top 5] [--json]
    python routecheck.py baseline              # summarise every shipped skeleton (once, ~15 min)

`check` reads a mesh (.glb or .gltf, one mesh, in the game's axes as gr2_fit.py takes it: Z up, front -Y) and
compares it with every distinct shipped skeleton (routecheck_baseline.json). It answers with one of three routes:

  shipped fit     a shipped skeleton's limbs reach every limb of the mesh, at about the same lengths:
                  fit it with gr2_fit.py (Recipe G in docs/adding-a-new-character.md)
  reproportion    the nearest skeleton has the right limbs at the wrong lengths: reproportion.py with the --scale
                  arguments the report prints, then fit the mesh to the result
  new skeleton    the mesh has a limb no close skeleton's bones reach (wings, a tail, a second pair of arms), or its
                  body plan matches nothing shipped: gr2_rig_writer.py (Recipe F), starting from the skeleton named

How it decides (docs/route-check.md says why, and what each number was checked against):
- body plan: the mesh is scaled and placed on each skeleton, its arms posed onto the arm bones, and each vertex given
  to its nearest bone. The share of the mesh on each part (arms, legs, head, tail...) is compared with the share of
  the skeleton's own mesh, plus the share of vertices far from any bone. Lower is better; own skeletons score
  0.00 to 0.16, and a different body plan 0.35 or more;
- limbs: the mesh is filled into a solid of voxels, and its limb tips are the ends of the branches of that solid
  (measured along the inside of the body, so a bent arm is as long as a straight one). Each limb's length runs from
  its tip to where its paths to the other tips part. A limb is reached by a part's bones if its path to the body
  runs along them, inside the body or close to them;
- lengths: each limb's length against the same limb on the skeleton's own mesh, relative to the median of all the
  limbs and the trunk (so the parts that did not change read 1.0), or to height when fewer than three parts can be
  compared. Outside 0.83 to 1.2 is worth reproportioning. Legs under a tunic, coat or skirt are not compared: the
  cloth, not the leg, decides where they part.

It cannot see what a limb is for. A robe, a sleeve, a horn or a held staff can read as a limb that no bones reach
(16 of the 189 shipped models do, against their own skeletons): the report says what the limb runs nearest to, and
the lineup render (artcheck.py) is where to look.
"""
from __future__ import annotations

import argparse
import collections
import heapq
import json
import math
import statistics
import sys
from pathlib import Path

import gr2_fit as fit
from gr2_to_gltf import _group_repeated_records, field, flat
from icontool import Library

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "routecheck_baseline.json"

CELL = 0.02          # voxel size, as a share of the figure's longest side (its height, for anything standing up)
STEP = 0.4           # surface sampling step, in voxels: finer than a voxel so the shell has no holes
SAMPLE = 600         # the body-plan score looks at this many vertices at most
MIN_BRANCH = 0.08    # a tip must stand this far out (heights, along the body) to count as a limb
LIMB = 0.25          # a limb this long or longer that no bones reach is reported as extra; shorter ones are noted
NEAR = 0.08          # a path point this close to a bone (heights) counts for that bone even outside the body
AIM = 45             # failing that, a limb aimed within this many degrees of a free part's far end takes that part
AIM_DEPTH = 0.12     # ... unless it is this many heights behind (or in front of) the trunk and the part ends the other side
SERVE = 0.3          # share of a limb's path that must run along one part's bones for that part to reach it
LONG_CHAIN = 0.2     # a run of unnamed bones (Bone01, Dummy03) this long is a limb of its own (wings, the dragon's tail)
PLAN_FIT, PLAN_NEW = 0.2, 0.35   # body-plan score: at or under PLAN_FIT is the same plan, over PLAN_NEW a different one
PLAN_EXCUSE = 0.6    # ... but up to this, lengths to reproportion can explain the difference (longer arms score far)
LEG_PART = 0.75     # on a two-legged skeleton, legs are compared only if they part at this share of the hip height or
                     # higher: a tunic, coat or skirt (or thighs that touch) joins them lower, and the length is the cloth's
ARM_OFF = 0.15       # ... and arms only if they leave the body within this many heights of the shoulder joint
BAND = (0.83, 1.2)   # a length factor outside this is worth reproportioning
MIN_DIFF = 0.04      # ... and only if it moves the limb at least this much (heights): short heads are noisy


# ---------------------------------------------------------------------------
# bone parts

def part(bone: str) -> str:
    """'L arm', 'R leg', 'head', 'tail', 'ponytail', 'body', or 'extra' for a bone with no Biped name."""
    side = "L " if " L " in bone else "R " if " R " in bone else ""
    for key, g in (("Tail", "tail"), ("Ponytail", "ponytail"), ("Clavicle", "arm"), ("UpperArm", "arm"),
                   ("Forearm", "arm"), ("Hand", "arm"), ("Finger", "arm"), ("Thigh", "leg"), ("Calf", "leg"),
                   ("HorseLink", "leg"), ("Foot", "leg"), ("Toe", "leg"), ("Neck", "head"), ("Head", "head"),
                   ("Pelvis", "body"), ("Spine", "body")):
        if key in bone:
            return side + g
    return "extra"


def limb_parts(skel) -> dict:
    """bone -> the limb it moves ('L arm', 'head', 'extra:Bone01', ...) or None for the trunk. A ponytail moves with
    the head. Unnamed bones join the limb they hang from, unless they run LONG_CHAIN or more: then they are a limb."""
    H = skel.hi[2] - skel.lo[2]
    W, P = skel.world, skel.parent
    kids = collections.defaultdict(list)
    for b, p in P.items():
        if p is not None:
            kids[p].append(b)
    named = lambda b: part(b) != "extra"
    label = lambda g: None if g in ("body", "extra") else g.replace("ponytail", "head")
    out = {}
    for b in W:
        if P.get(b) is None or "Footsteps" in b:
            out[b] = None
        elif named(b):
            out[b] = label(part(b))

    def run(b):                      # longest path down through unnamed bones, starting with b's own segment
        own = math.dist(W[b], W[P[b]])
        return own + max((run(k) for k in kids[b] if not named(k) and "Footsteps" not in k), default=0.0)
    for b in W:
        if b in out:
            continue
        top = b
        while P.get(top) in W and P.get(P[top]) is not None and not named(P[top]):
            top = P[top]
        anc = P.get(top)
        if anc is None:
            out[b] = None
        elif run(top) / H >= LONG_CHAIN:
            out[b] = "extra:" + top
        else:
            out[b] = label(part(anc)) if named(anc) else None
    return out


# ---------------------------------------------------------------------------
# limb tips

def surface_points(pos, idx, step):
    """vertices plus a barycentric grid on every triangle, no two points further apart than `step`."""
    pts = list(pos)
    for t in range(0, len(idx) - 2, 3):
        a, b, c = (pos[i] for i in idx[t:t + 3])
        n = max(1, math.ceil(max(math.dist(a, b), math.dist(b, c), math.dist(a, c)) / step))
        for i in range(n + 1):
            for j in range(n + 1 - i):
                u, v = i / n, j / n
                pts.append(tuple(a[k] + u * (b[k] - a[k]) + v * (c[k] - a[k]) for k in range(3)))
    return pts


N6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
N26 = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
STEPLEN = {d: math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) for d in N26}


def solid(pts, cell):
    """the voxels of a closed body: the sampled surface, grown one voxel to close cracks, filled from outside, and
    shrunk back (never past the surface). Keeps the biggest connected piece."""
    shell = {tuple(math.floor(p[k] / cell) for k in range(3)) for p in pts}
    grown = {(v[0] + d[0], v[1] + d[1], v[2] + d[2]) for v in shell for d in N26} | shell
    lo = [min(v[k] for v in grown) - 1 for k in range(3)]
    hi = [max(v[k] for v in grown) + 1 for k in range(3)]
    outside, stack = {tuple(lo)}, [tuple(lo)]
    while stack:
        x = stack.pop()
        for d in N6:
            y = (x[0] + d[0], x[1] + d[1], x[2] + d[2])
            if y not in outside and y not in grown and all(lo[k] <= y[k] <= hi[k] for k in range(3)):
                outside.add(y)
                stack.append(y)
    inner = {(a, b, c) for a in range(lo[0], hi[0] + 1) for b in range(lo[1], hi[1] + 1)
             for c in range(lo[2], hi[2] + 1) if (a, b, c) not in outside}
    vox = {v for v in inner
           if v in shell or not any((v[0] + d[0], v[1] + d[1], v[2] + d[2]) in outside for d in N26)}
    seen, best = set(), []
    for v in vox:
        if v in seen:
            continue
        piece, stack = [], [v]
        seen.add(v)
        while stack:
            x = stack.pop()
            piece.append(x)
            for d in N26:
                y = (x[0] + d[0], x[1] + d[1], x[2] + d[2])
                if y in vox and y not in seen:
                    seen.add(y)
                    stack.append(y)
        if len(piece) > len(best):
            best = piece
    return set(best)


def _paths(vox, start, stop=None):
    """shortest paths through the voxels from start: (distance in voxels, previous voxel). Stops once all of `stop`
    are reached."""
    dist, prev, heap = {start: 0.0}, {start: None}, [(0.0, start)]
    want = set(stop) if stop else None
    while heap:
        d, x = heapq.heappop(heap)
        if d > dist[x]:
            continue
        if want is not None:
            want.discard(x)
            if not want:
                break
        for dv in N26:
            y = (x[0] + dv[0], x[1] + dv[1], x[2] + dv[2])
            if y in vox:
                nd = d + STEPLEN[dv]
                if nd < dist.get(y, 1e18):
                    dist[y], prev[y] = nd, x
                    heapq.heappush(heap, (nd, y))
    return dist, prev


class Body:
    """a mesh as a solid, with its limb tips. Lengths are in heights of the figure."""

    def __init__(self, pos, idx, extra=(), cell=None):
        lo, hi = [min(p[k] for p in pos) for k in range(3)], [max(p[k] for p in pos) for k in range(3)]
        self.H = H = hi[2] - lo[2]
        if H <= 0:
            raise ValueError("the mesh has no height")
        # sized by the longest side, so a long low animal is not ten times the voxels of a man; a mesh compared with
        # a skeleton takes the voxel size of the skeleton's own mesh (cell), or a wider mesh would measure coarser
        self.cell = cell = cell or CELL * max(hi[k] - lo[k] for k in range(3))
        self.vox = vox = solid(surface_points(pos, idx, STEP * cell) + list(extra), cell)
        centre = [sum(v[k] for v in vox) / len(vox) for k in range(3)]
        core = min(vox, key=lambda v: sum((v[k] - centre[k]) ** 2 for k in range(3)))
        self.core = self.world(core)
        dist, prev = _paths(vox, core)
        tips = self._tips(vox, dist)
        # each tip's limb length: how far it runs before its paths to any two other tips part (the Gromov product);
        # the trunk: the longest path between two tips, less both their limbs
        n = len(tips)
        D = [[0.0] * n for _ in range(n)]
        for a, t in enumerate(tips):
            da, _ = _paths(vox, t, set(tips) - {t})
            for b, u in enumerate(tips):
                D[a][b] = da.get(u, 1e9) * cell / H
        L = []
        for a in range(n):
            g = [(D[a][b] + D[a][c] - D[b][c]) / 2 for b in range(n) for c in range(b + 1, n) if a not in (b, c)]
            L.append(max(0.0, min(g)) if g else (D[a][1 - a] / 2 if n == 2 else 0.0))
        self.trunk = max((D[a][b] - L[a] - L[b] for a in range(n) for b in range(a + 1, n)), default=0.0)
        self.tips = []
        for a, t in enumerate(tips):
            path, x = [], t
            while x is not None and (dist[t] - dist[x]) * cell / H <= L[a]:
                path.append(self.world(x))
                x = prev[x]
            self.tips.append(dict(tip=self.world(t), length=L[a], path=path, ground=self.world(t)[2] - lo[2] < 0.08 * H))
        self.tips.sort(key=lambda e: -e["length"])

    def world(self, v):
        return tuple((v[k] + 0.5) * self.cell for k in range(3))

    def inside(self, p, q) -> bool:
        n = max(1, int(math.dist(p, q) / (0.5 * self.cell)))
        return all(tuple(math.floor((p[k] + (q[k] - p[k]) * i / n) / self.cell) for k in range(3)) in self.vox
                   for i in range(n + 1))

    def _tips(self, vox, dist):
        """branch ends by persistence: sweep from the farthest voxel inwards; where two branches meet, the one whose
        end is nearer the core dies, and is a tip if it lived MIN_BRANCH or longer."""
        order = sorted(dist, key=lambda v: -dist[v])
        parent, peak, tips = {}, {}, []

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a
        for v in order:
            parent[v] = peak[v] = v
            roots = {find(y) for d in N26 for y in [(v[0] + d[0], v[1] + d[1], v[2] + d[2])] if y in parent and y != v}
            if not roots:
                continue
            roots = sorted(roots, key=lambda r: -dist[peak[r]])
            for r in roots[1:]:
                if (dist[peak[r]] - dist[v]) * self.cell / self.H >= MIN_BRANCH:
                    tips.append(peak[r])
                parent[r] = roots[0]
            parent[v] = roots[0]
        tips.append(peak[find(order[-1])])           # the farthest branch of all lives to the core
        return list(dict.fromkeys(tips))


# ---------------------------------------------------------------------------
# skeletons

class Skeleton:
    """what the route check needs of a shipped skeleton; JSON round-trips. Works as gr2_fit's template for warp()."""
    FIELDS = ("refs", "world", "parent", "lo", "hi", "faces_minus_y", "left_sign", "centre", "skinned", "own_parts",
              "own_med", "own_lim", "own_limbs", "own_trunk", "own_missing", "own_cell")

    def __init__(self, **kw):
        for k in self.FIELDS:
            setattr(self, k, kw.get(k))
        self.world = {b: tuple(p) for b, p in self.world.items()}
        self._segs = None

    def bone(self, name):
        return self.world.get(name)

    def segments(self):
        """gr2_fit's bone segments, owned by bones the mesh is skinned to: the Hired Goons and the townspeople carry
        Biped leg bones nothing is skinned to, and their legs on long Dummy chains."""
        if self._segs is None:
            keep = set(self.skinned or ())
            self._segs = [s for s in fit.segments(self) if not keep or s[0] in keep]
        return self._segs

    def to_json(self):
        return {k: getattr(self, k) for k in self.FIELDS}

    @property
    def name(self):
        return self.refs[0]

    @property
    def upright(self):
        h, f = self.bone("Bip01 L Hand"), self.bone("Bip01 L Foot")
        return h is not None and f is not None and (h[2] - f[2]) > 0.3 * (self.hi[2] - self.lo[2])

    @classmethod
    def from_template(cls, tpl, refs):
        pos, idx = mesh_of(tpl)
        mesh = tpl.meshes[tpl.body]
        skinned = sorted(field(r, "BoneName").value
                         for r in _group_repeated_records(field(mesh, "BoneBindings").value, ["BoneName"]))
        return cls.from_mesh(refs, tpl.world, tpl.parent, pos, idx, tpl.faces_minus_y, tpl.left_sign, skinned)

    @classmethod
    def from_mesh(cls, refs, world, parent, pos, idx, faces_minus_y=True, left_sign=1.0, skinned=None):
        """a skeleton and the mesh it carries (in its own frame): what check() compares other meshes with. skinned:
        the bones the mesh is skinned to (None: all of them)."""
        sk = cls(refs=list(refs), world=dict(world), parent=dict(parent), faces_minus_y=faces_minus_y,
                 left_sign=left_sign, skinned=skinned, lo=[min(p[k] for p in pos) for k in range(3)],
                 hi=[max(p[k] for p in pos) for k in range(3)])
        sk.centre = middle(pos)
        shares, med, near = profile(sk, pos)
        sk.own_parts, sk.own_med = shares, med
        per = collections.defaultdict(list)
        for d, b in near:
            per[part(b)].append(d)
        sk.own_lim = {g: sorted(v)[int(0.9 * (len(v) - 1))] for g, v in per.items()}
        body = Body(pos, idx)
        sk.own_cell = body.cell
        lim = limbs(body, sk)
        sk.own_limbs = {k: round(v["length"], 4) for k, v in lim["reached"].items() if not v["merged"]}
        sk.own_missing = sorted(k for k, v in lim["reached"].items() if v["merged"])
        sk.own_trunk = round(body.trunk, 4)
        return sk


def mesh_of(tpl):
    m = tpl.meshes[tpl.body]
    pos = [tuple(flat(field(x, "Position"))) for x in field(field(m, "PrimaryVertexData").value, "Vertices").value]
    idx = [e.value for e in field(field(m, "PrimaryTopology").value, "Indices").value]
    return pos, idx


def nearest_bone(skel, p):
    return min((fit._seg_dist(p, a, c), b, a, c) for b, a, c in skel.segments())


def sample(pos):
    """at most SAMPLE vertices, evenly through the list"""
    step = max(1, math.ceil(len(pos) / SAMPLE))
    return pos[::step]


def profile(skel, pos):
    """(share of vertices per part, median distance to the nearest bone, [(distance, bone)]), on a sample"""
    near = [nearest_bone(skel, p)[:2] for p in sample(pos)]
    count = collections.Counter(part(b) for d, b in near)
    ds = sorted(d for d, b in near)
    return {g: c / len(near) for g, c in count.items()}, ds[len(ds) // 2], near


def place(pos, skel, pose=True):
    """the mesh at the skeleton's height and facing, feet on its ground, centred on its own mesh; arms and legs posed
    onto its limb bones (without reshaping the hands) if it is a two-legged Biped."""
    if not skel.faces_minus_y:
        pos = [(-x, -y, z) for x, y, z in pos]
    lo, hi = [min(p[k] for p in pos) for k in range(3)], [max(p[k] for p in pos) for k in range(3)]
    s = (skel.hi[2] - skel.lo[2]) / (hi[2] - lo[2])
    q = [((x - lo[0]) * s, (y - lo[1]) * s, (z - lo[2]) * s + skel.lo[2]) for x, y, z in pos]
    cx, cy = middle(q)
    q = [(x - cx + skel.centre[0], y - cy + skel.centre[1], z) for x, y, z in q]
    if pose and skel.upright:
        q = fit.warp(q, skel, centre=False)[0]
    return q


def middle(pos):
    """the median x and y: a tail or a wing moves the mean off the body, but hardly moves the median."""
    return [statistics.median(p[k] for p in pos) for k in range(2)]


def plan_score(skel, pos) -> dict:
    """body-plan distance of a mesh (game axes, front -Y, any scale) from a skeleton: lower is closer."""
    placed = place(pos, skel, pose=False)
    best = None
    for q in ([placed, place(pos, skel)] if skel.upright else [placed]):
        shares, med, near = profile(skel, q)
        tv = 0.5 * sum(abs(shares.get(g, 0) - skel.own_parts.get(g, 0)) for g in set(shares) | set(skel.own_parts))
        count, bad = collections.Counter(), collections.Counter()
        for d, b in near:
            g = part(b)
            count[g] += 1
            if d > 2.0 * max(skel.own_lim.get(g, skel.own_med), skel.own_med):
                bad[g] += 1
        far = sum(bad.values()) / len(near)
        worst = max((bad[g] / count[g] for g in bad if count[g] >= 8), default=0.0)
        r = dict(score=round(tv + far + 0.5 * worst, 3), parts=round(tv, 3), far=round(far, 3), posed=q is not placed)
        if best is None or r["score"] < best["score"]:
            best = r
    return best


JOINT = {"arm": "UpperArm", "leg": "Thigh", "head": "Neck", "tail": "Tail"}


def joint_of(skel, label):
    """where a limb meets the trunk on the skeleton: the upper arm, the thigh, the first neck or tail bone."""
    if label.startswith("extra:"):
        return skel.bone(label[6:])
    kind, side = label.split()[-1], (label.split()[0] + " ") if " " in label else ""
    names = sorted(b for b in skel.world if JOINT[kind] in b and (not side or f" {side}" in b))
    return skel.world[names[0]] if names else None


def limb_ends(skel, parts=None) -> dict:
    """each limb's far end on the skeleton (the joint furthest from the trunk among its skinned bones and their tips)"""
    parts = parts or limb_parts(skel)
    keep = set(skel.skinned or skel.world)
    centre = trunk_centre(skel, parts)
    ends = {}
    for b, g in parts.items():
        if g is None or not (b in keep or skel.parent.get(b) in keep):
            continue
        d = math.dist(skel.world[b], centre)
        if g not in ends or d > ends[g][0]:
            ends[g] = (d, skel.world[b])
    return {g: p for g, (d, p) in ends.items()}


def trunk_centre(skel, parts=None):
    parts = parts or limb_parts(skel)
    pts = [p for b, p in skel.world.items() if parts.get(b) is None and skel.parent.get(b) is not None
           and "Footsteps" not in b] or list(skel.world.values())
    return tuple(sum(p[k] for p in pts) / len(pts) for k in range(3))


def _angle(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b)) / ((na * nb) or 1e-9)))))


def limbs(body: Body, skel) -> dict:
    """which part's bones reach each limb of the body (the body already placed on the skeleton).
    A part reaches a limb if the limb's path in to the body runs along its bones (inside the body or close to them);
    failing that, a limb pointing the same way from the trunk as a part's far end (within AIM degrees, both on the
    ground or neither) takes that part if no other limb has. A narrower stance or an A-posed arm puts a limb beside
    its bones; it still points where they do.
    -> {'reached': {part: longest tip}, 'extra': [tips no bones reach, LIMB or longer], 'small': [shorter ones],
        'tips': every tip with 'part' and 'near' set}"""
    parts = limb_parts(skel)
    H = skel.hi[2] - skel.lo[2]
    reached, extra, small = {}, [], []
    for t in body.tips:
        votes, nearby = collections.Counter(), collections.Counter()
        pts = t["path"] or [t["tip"]]
        for p in pts:
            d, b, a, c = nearest_bone(skel, p)
            g = parts.get(b)
            if g is None:
                continue
            nearby[g] += 1
            if d <= NEAR * H or body.inside(p, _closest(p, a, c)):
                votes[g] += 1
        g, n = votes.most_common(1)[0] if votes else (None, 0)
        t["part"] = g if n >= SERVE * len(pts) else None
        t["near"] = nearby.most_common(1)[0][0] if nearby else "the trunk"
    for t in sorted(body.tips, key=lambda e: -e["length"]):
        if t["part"] is not None and (t["part"] not in reached or t["length"] > reached[t["part"]]["length"]):
            reached.setdefault(t["part"], t)
    ends, centre = limb_ends(skel, parts), trunk_centre(skel, parts)
    floor = skel.lo[2] + 0.08 * H
    # best-aimed pairs first, not longest tip first: a tail dragging behind a man is within AIM of a leg's direction,
    # but his own foot points there far more closely, and should have the leg
    pairs = []
    for i, t in enumerate(body.tips):
        if t["part"] is not None or t["length"] < 0.15:
            continue
        aim = [t["tip"][k] - centre[k] for k in range(3)]
        # and on the same side of the trunk front to back: a narrower stance or an A-posed arm moves a limb sideways
        # or down; a tail (or wings) is clearly behind the trunk, where no leg or arm of the skeleton ends
        dt = t["tip"][1] - centre[1]
        pairs += [(_angle(aim, [e[k] - centre[k] for k in range(3)]), -t["length"], i, g) for g, e in ends.items()
                  if g not in reached and (e[2] < floor) == t["ground"]
                  and not (abs(dt) > AIM_DEPTH * H and dt * (e[1] - centre[1]) <= 0)]
    for a, _, i, g in sorted(pairs):
        t = body.tips[i]
        if a > AIM or t["part"] is not None or g in reached:
            continue
        t["part"] = g
        t["aimed"] = True
        reached[g] = t
    for t in body.tips:
        if t["part"] is not None:
            j = joint_of(skel, t["part"])
            root = t["path"][-1] if t["path"] else t["tip"]
            t["root"] = root
            kind = t["part"].split()[-1]
            t["merged"] = False
            if j is not None and skel.upright and kind == "leg":
                t["merged"] = root[2] - skel.lo[2] < LEG_PART * (j[2] - skel.lo[2])
            elif j is not None and skel.upright and kind == "arm":
                t["merged"] = math.dist(t["tip"], j) - math.dist(t["tip"], root) > ARM_OFF * H
        elif t["length"] >= LIMB:
            extra.append(t)
        elif t["length"] >= 0.15:
            small.append(t)
    # one arm's or leg's bones reaching two long limbs: if their paths overlap, the second is something held in that
    # hand (a sword, a staff) and moves with it; if not, it is a second limb that needs bones of its own
    for t in body.tips:
        kind = t["part"].split()[-1] if t["part"] else ""
        if t["part"] is None or reached.get(t["part"]) is t or kind not in ("arm", "leg") or t["length"] < LIMB:
            continue
        if _overlap(t["path"], reached[t["part"]]["path"], body.cell) < 0.3:
            t["shares"] = t["part"]
            t["near"] = t["part"]
            extra.append(t)
    return dict(reached=reached, extra=extra, small=small, tips=body.tips)


def _overlap(a, b, cell):
    """share of path a lying within a voxel or so of path b"""
    if not a:
        return 0.0
    near = {tuple(math.floor(p[k] / cell) + d[k] for k in range(3)) for p in b for d in N26 + [(0, 0, 0)]}
    return sum(1 for p in a if tuple(math.floor(p[k] / cell) for k in range(3)) in near) / len(a)


def _closest(p, a, c):
    d = [c[i] - a[i] for i in range(3)]
    ln = sum(x * x for x in d) or 1e-9
    t = min(max(sum((p[i] - a[i]) * d[i] for i in range(3)) / ln, 0.0), 1.0)
    return tuple(a[i] + t * d[i] for i in range(3))


def factors(mesh_limbs: dict, mesh_trunk: float, own_limbs: dict, own_trunk: float) -> dict:
    """each limb's length against the skeleton's own mesh, over the median of all the ratios (limbs and trunk),
    so unchanged parts read 1.0. -> {part or 'trunk': (factor, flagged)}"""
    ratio = {g: mesh_limbs[g] / own_limbs[g] for g in mesh_limbs if own_limbs.get(g)}
    if own_trunk and mesh_trunk:
        ratio["trunk"] = mesh_trunk / own_trunk
    if not ratio:
        return {}
    # the median makes posture cancel out (a hunched body is short for its lengths), but it needs parts to vote:
    # with only a pair of arms comparable it would call longer arms normal. Then height is the reference: the mesh
    # is scaled to the skeleton's height, so a length ratio means something on its own.
    ref = statistics.median(ratio.values()) if len(ratio) >= 3 else 1.0
    out = {}
    for g, r in ratio.items():
        f = r / ref
        own = own_trunk if g == "trunk" else own_limbs[g]
        # a head is never flagged: it is short and measures roughly (x0.35 to x3.7 on good matches), and
        # reproportion.py cannot change its size anyway, only the neck's length
        out[g] = (round(f, 2), g != "head" and not BAND[0] <= f <= BAND[1] and abs(own * f - own) >= MIN_DIFF)
    return out


SCALE_BONES = {   # reproportion.py scales a bone's offset from its parent, so a limb's length is its children's
    "arm": ("Forearm", "Hand"), "leg": ("Calf", "Foot"), "tail": ("Tail*",), "trunk": ("Spine?*", "Neck"),
}


def scale_args(fs: dict, skel) -> list[str]:
    """--scale arguments for reproportion.py from the flagged factors. Both sides alike -> one '?' glob; one side
    flagged and its mirror not compared at all (merged, or its tip missed) -> both sides too, as bodies are symmetric
    and a lopsided skeleton is never what was meant."""
    out, done = [], set()
    flagged = {g: f for g, (f, bad) in fs.items() if bad}
    for g, f in sorted(flagged.items()):
        if g in done or g.startswith("extra:"):
            continue
        kind = g.split()[-1]
        side = g.split()[0] if " " in g else ""
        other = {"L": "R", "R": "L"}.get(side)
        mirror = f"{other} {kind}" if other else None
        if mirror and mirror in flagged and abs(flagged[mirror] - f) <= 0.1:
            side, f = "?", round((f + flagged[mirror]) / 2, 2)
            done.add(mirror)
        elif mirror and mirror not in fs:
            side = "?"
        for b in SCALE_BONES.get(kind, ()):
            glob = f"Bip01 {side} {b}" if side else f"Bip01 {b}"
            out.append(f'--scale "{glob}={f}"')
    return out


# ---------------------------------------------------------------------------
# baseline and check

def load_baseline(path=BASELINE) -> list[Skeleton]:
    if not Path(path).exists():
        raise SystemExit(f"no {Path(path).name}: run `python routecheck.py baseline` first")
    return [Skeleton(**s) for s in json.loads(Path(path).read_text())["skeletons"]]


def build_baseline(lib: Library, log=print) -> dict:
    import enemyedit_core as ec
    refs = ec.creature_models(lib)
    groups, models = {}, {}
    for ref in refs:
        try:
            info = ec.model_info(lib, ref)
            if not info.exists or not info.mesh:
                continue
            tpl = fit.Template(lib.read("Resources/" + info.mesh + ".MODEL.GR2"))
        except Exception as e:                               # a few shipped models have no skinned mesh
            log(f"  skipped {ref}: {str(e)[:80]}")
            continue
        H = tpl.hi[2] - tpl.lo[2]
        key = repr(sorted((n, tuple(round(c / H * 50) for c in p)) for n, p in tpl.world.items()))
        groups.setdefault(key, []).append(ref)
        models.setdefault(key, info.mesh)
        del tpl                                              # one parsed model at a time: 107 at once ran out of memory
    out = []
    for i, (key, rs) in enumerate(groups.items()):
        log(f"  [{i + 1}/{len(groups)}] {rs[0]} ({len(rs)} model{'s' if len(rs) > 1 else ''})")
        tpl = fit.Template(lib.read("Resources/" + models[key] + ".MODEL.GR2"))
        out.append(Skeleton.from_template(tpl, rs).to_json())
        del tpl
    return {"about": "routecheck.py baseline: one entry per distinct shipped skeleton (bone positions to 2% of "
                     "height); refs are the models that use it", "skeletons": out}


def check(pos, idx, skels: list[Skeleton], top=8, log=lambda s: None, prefer=None) -> dict:
    """prefer(skeleton) -> bool, optional: among skeletons the route allows, those it accepts come first (the enemy
    editor prefers skeletons some enemy wears, so a creature can wear the result)."""
    first = (lambda c: not prefer(c["skeleton"])) if prefer else (lambda c: False)
    ranked = sorted(((plan_score(sk, pos), sk) for sk in skels), key=lambda r: r[0]["score"])
    cands = []
    for score, sk in ranked[:top]:
        log(f"  limbs on {sk.name} (body plan {score['score']:.2f})")
        # the mesh as it stands, not posed: posing is a blend that shortens a lifted arm (the skeleton's own lengths
        # were measured unposed too), and on a skeleton shaped unlike the mesh it merges limbs
        body = Body(place(pos, sk, pose=False), idx, cell=sk.own_cell)
        lim = limbs(body, sk)
        merged = any(t["merged"] for t in lim["reached"].values()) or bool(sk.own_missing)
        fs = factors({g: t["length"] for g, t in lim["reached"].items() if not t["merged"]},
                     0.0 if merged else body.trunk, sk.own_limbs, sk.own_trunk)   # a skirt moves the trunk too
        missing = sorted(g for g, L in sk.own_limbs.items() if L >= LIMB and g not in lim["reached"])
        cands.append(dict(skeleton=sk, plan=score, limbs=lim, factors=fs, missing=missing,
                          flagged=[g for g, (f, bad) in fs.items() if bad]))
    # a fit reaches every limb; its body plan must match too, unless lengths to reproportion explain the difference
    # (arms longer than the skeleton's put vertices past its hands, which the body-plan score counts as far)
    fits = [c for c in cands if not c["limbs"]["extra"]
            and (c["plan"]["score"] <= PLAN_NEW or (c["flagged"] and c["plan"]["score"] <= PLAN_EXCUSE))]
    if fits:
        best = min(fits, key=lambda c: (first(c), len(c["flagged"]), c["plan"]["score"]))
        route = "reproportion" if best["flagged"] else "shipped fit"
    else:
        # start the new skeleton from the one needing least change: fewest limbs to add bones for plus limbs of its own
        # the mesh leaves idle, then the closest body plan. A long tail scores a man's body plan far, but the man's
        # skeleton plus a tail is still a better start than a wolf's with arms added and its legs unused
        best = min(cands, key=lambda c: (first(c), len(c["limbs"]["extra"]) + len(c["missing"]), c["plan"]["score"]))
        route = "new skeleton"
    sk = best["skeleton"]
    return dict(route=route, best=best, candidates=cands, scale=scale_args(best["factors"], sk) if route == "reproportion" else [])


def _dir(t, body_core, H):
    d = [(t["tip"][k] - body_core[k]) / H for k in range(3)]
    words = []
    if abs(d[0]) > 0.15: words.append("left" if d[0] > 0 else "right")
    if abs(d[1]) > 0.15: words.append("behind" if d[1] > 0 else "in front")
    if abs(d[2]) > 0.15: words.append("up" if d[2] > 0 else "down")
    return " and ".join(words) or "out"


def report(res: dict, mesh_name: str) -> str:
    best, sk = res["best"], res["best"]["skeleton"]
    others = f" (and {len(sk.refs) - 1} other model{'s' if len(sk.refs) > 2 else ''} on the same skeleton)" if len(sk.refs) > 1 else ""
    lines = [f"Route check: {mesh_name}", "", f"ROUTE: {res['route']}", f"Nearest skeleton: {sk.name}{others}", ""]
    if res["route"] == "shipped fit":
        lines += [f"Fit it to {sk.name}'s skeleton with gr2_fit.py (Recipe G in docs/adding-a-new-character.md)."]
        if not best["factors"]:
            lines += ["No lengths could be compared on this skeleton (its own mesh's limbs are under cloth or against",
                      "its body): the bones reach every limb, but check the proportions in the lineup."]
    elif res["route"] == "reproportion":
        lines += [f"Reproportion {sk.name}, then fit the mesh to the new model (docs/route-check.md):",
                  f'    python reproportion.py "{sk.name}" "Characters/.../NEW NAME" {" ".join(res["scale"])} --mod mods/...']
        big = [g for g, (f, bad) in best["factors"].items() if bad and not 0.5 <= f <= 2.0]
        if big:
            lines += [f"A large change ({', '.join(big)}): a short part such as a head measures roughly. Check the lineup",
                      "before trusting it."]
    else:
        if best["limbs"]["extra"]:
            lines += [f"The mesh has {len(best['limbs']['extra'])} limb(s) that no bones of any close skeleton reach. "
                      f"Build a new skeleton with gr2_rig_writer.py (Recipe F), starting from {sk.name}'s."]
        else:
            lines += [f"Its body plan matches no shipped skeleton (nearest {sk.name}, {best['plan']['score']:.2f}; the same "
                      f"plan scores {PLAN_FIT} or less). Build a new skeleton with gr2_rig_writer.py (Recipe F)."]
    lines += ["", "Limbs on that skeleton:"]
    for g, t in sorted(best["limbs"]["reached"].items()):
        f = best["factors"].get(g)
        if f is None and (t["merged"] or g in (sk.own_missing or [])):
            whose = "on this mesh" if t["merged"] else f"on {sk.name.split('/')[-1]}"
            why = "a tunic, coat or skirt joins the legs, or the thighs touch" if "leg" in g else "the arm is held against the body"
            where = (f"; its legs part at {(t['root'][2] - sk.lo[2]) / (sk.hi[2] - sk.lo[2]):.2f} of its height"
                     if "leg" in g and t["merged"] else "")
            lines.append(f"    {g:12s} length {t['length']:.2f}   not compared: {whose}, {why}{where}")
            continue
        lines.append(f"    {g:12s} length {t['length']:.2f}" + (f"   x{f[0]:.2f} of the skeleton's own" + ("   <- reproportion" if f[1] else "") if f else ""))
    if "trunk" in best["factors"]:
        f = best["factors"]["trunk"]
        lines.append(f"    {'trunk':12s}                x{f[0]:.2f}" + ("   <- reproportion" if f[1] else ""))
    for t in best["limbs"]["extra"]:
        if t.get("shares"):
            lines.append(f"    SECOND LIMB  length {t['length']:.2f}, on the {t['shares']} bones beside the first: it would "
                         f"move with that limb, not on its own")
        else:
            lines.append(f"    NO BONES     length {t['length']:.2f}, nearest the {t['near']} bones: an extra limb (wing, "
                         f"tail, arm), or a robe, sleeve, horn or held item")
    for t in best["limbs"]["small"]:
        lines.append(f"    small part   length {t['length']:.2f}, nearest the {t['near']} bones: rides along rigidly")
    for g in best["missing"]:
        lines.append(f"    no tip for the skeleton's {g}: limbs together, under a robe, or not there")
    lines += ["", "Closest skeletons (body plan: lower is closer; extra = limbs no bones reach; lengths = parts to reproportion):"]
    for c in res["candidates"]:
        lines.append(f"    {c['plan']['score']:.2f}  extra {len(c['limbs']['extra'])}  lengths {', '.join(c['flagged']) or '-':24s} {c['skeleton'].name}")
    lines += ["", "This checks the shape only. Whether it looks like it belongs is the lineup's question (artcheck.py)."]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="which route suits a mesh")
    c.add_argument("mesh", type=Path)
    c.add_argument("--top", type=int, default=8, help="how many of the closest skeletons get the limb check")
    c.add_argument("--json", action="store_true")
    c.add_argument("--baseline", type=Path, default=BASELINE)
    b = sub.add_parser("baseline", help="summarise every shipped skeleton into routecheck_baseline.json")
    b.add_argument("--dat")
    a = ap.parse_args(argv)
    if a.cmd == "baseline":
        from canedit_core import default_vanilla_dat
        lib = Library(Path(a.dat) if a.dat else default_vanilla_dat())
        BASELINE.write_text(json.dumps(build_baseline(lib)))
        print(f"wrote {BASELINE.name}")
        return 0
    mesh = fit.read_mesh(a.mesh)
    res = check(mesh["pos"], mesh["idx"], load_baseline(a.baseline), a.top, log=lambda s: print(s, file=sys.stderr))
    if a.json:
        best = res["best"]
        print(json.dumps(dict(route=res["route"], skeleton=best["skeleton"].name, scale=res["scale"],
                              plan=best["plan"], factors=best["factors"], missing=best["missing"],
                              extra=[dict(length=round(t["length"], 3), near=t["near"]) for t in best["limbs"]["extra"]],
                              candidates=[dict(skeleton=c["skeleton"].name, plan=c["plan"]["score"],
                                               extra=len(c["limbs"]["extra"]), flagged=c["flagged"])
                                          for c in res["candidates"]]), indent=1))
    else:
        print(report(res, a.mesh.name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
