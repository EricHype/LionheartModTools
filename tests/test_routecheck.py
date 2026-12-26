"""Tests for routecheck.py: which route suits a new mesh (shipped fit, reproportion, or a new skeleton).

    python -m unittest tests.test_routecheck -v

Most tests build a stick figure: a two-legged Biped skeleton and a mesh of tubes along its bones, then change the
mesh (longer arms, a tail, a second pair of arms) and check the route. The last ones need the game's
`data.dat.vanilla.bak` and skip without it: the Thug Boss's own body must fit the Thug Boss, and the same body with
arms half as long again must ask for the arms to be reproportioned.

Validated against the game data 2026-12-25 (docs/route-check.md): 184 of the 189 shipped models give a shipped fit
with every shipped skeleton to choose from (the other 5 have antlers, horns, a staff, a trailing robe or a part the tool
cannot place);
a tail, a second pair of arms and the dragon give a new skeleton; the generated grave ghoul fits shipped humanoids.
"""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import routecheck as rc  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402

DAT = default_vanilla_dat()


def tube(a, b, r, n=10, rings=None):
    """a capped tube from a to b: (vertices, triangle indices from 0)."""
    ax = [b[k] - a[k] for k in range(3)]
    L = math.sqrt(sum(x * x for x in ax))
    ax = [x / L for x in ax]
    up = (0, 0, 1) if abs(ax[2]) < 0.9 else (1, 0, 0)
    u = [up[1] * ax[2] - up[2] * ax[1], up[2] * ax[0] - up[0] * ax[2], up[0] * ax[1] - up[1] * ax[0]]
    nu = math.sqrt(sum(x * x for x in u))
    u = [x / nu for x in u]
    v = [ax[1] * u[2] - ax[2] * u[1], ax[2] * u[0] - ax[0] * u[2], ax[0] * u[1] - ax[1] * u[0]]
    rings = rings or max(2, int(L / (2 * r)) + 1)
    verts, tris = [], []
    for i in range(rings):
        c = [a[k] + (b[k] - a[k]) * i / (rings - 1) for k in range(3)]
        for j in range(n):
            t = 2 * math.pi * j / n
            verts.append(tuple(c[k] + r * (math.cos(t) * u[k] + math.sin(t) * v[k]) for k in range(3)))
    for i in range(rings - 1):
        for j in range(n):
            a0, a1 = i * n + j, i * n + (j + 1) % n
            tris += [a0, a1, a1 + n, a0, a1 + n, a0 + n]
    for end, ring in ((a, 0), (b, rings - 1)):
        verts.append(tuple(end))
        c = len(verts) - 1
        for j in range(n):
            tris += [c, ring * n + j, ring * n + (j + 1) % n]
    return verts, tris


def join(*parts):
    pos, idx = [], []
    for verts, tris in parts:
        idx += [len(pos) + i for i in tris]
        pos += verts
    return pos, idx


# a two-legged Biped 2 units tall, facing -Y, left at +X, arms out level (a T-pose)
BONES = {
    "Bip01": (None, (0, 0, 1.0)), "Bip01 Pelvis": ("Bip01", (0, 0, 1.0)), "Bip01 Spine": ("Bip01 Pelvis", (0, 0, 1.1)),
    "Bip01 Spine1": ("Bip01 Spine", (0, 0, 1.3)), "Bip01 Neck": ("Bip01 Spine1", (0, 0, 1.6)),
    "Bip01 Head": ("Bip01 Neck", (0, 0, 1.7)), "Bip01 HeadNub": ("Bip01 Head", (0, 0, 2.0)),
}
for s, x in (("L", 1), ("R", -1)):
    BONES.update({
        f"Bip01 {s} Clavicle": ("Bip01 Neck", (0.05 * x, 0, 1.58)), f"Bip01 {s} UpperArm": (f"Bip01 {s} Clavicle", (0.2 * x, 0, 1.55)),
        f"Bip01 {s} Forearm": (f"Bip01 {s} UpperArm", (0.5 * x, 0, 1.55)), f"Bip01 {s} Hand": (f"Bip01 {s} Forearm", (0.8 * x, 0, 1.55)),
        f"Bip01 {s} Finger0Nub": (f"Bip01 {s} Hand", (0.95 * x, 0, 1.55)),
        f"Bip01 {s} Thigh": ("Bip01 Spine", (0.16 * x, 0, 0.95)), f"Bip01 {s} Calf": (f"Bip01 {s} Thigh", (0.16 * x, 0, 0.5)),
        f"Bip01 {s} Foot": (f"Bip01 {s} Calf", (0.16 * x, 0, 0.08)), f"Bip01 {s} Toe0": (f"Bip01 {s} Foot", (0.16 * x, -0.1, 0.02)),
        f"Bip01 {s} Toe0Nub": (f"Bip01 {s} Toe0", (0.16 * x, -0.2, 0.02)),
    })
WORLD = {b: p for b, (par, p) in BONES.items()}
PARENT = {b: par for b, (par, p) in BONES.items()}


def figure(arm_reach=0.97, extra=()):
    parts = [tube((0, 0, 0.9), (0, 0, 1.65), 0.18), tube((0, 0, 1.65), (0, 0, 2.0), 0.1)]
    for x in (1, -1):
        parts += [tube((0.15 * x, 0, 1.55), (arm_reach * x, 0, 1.55), 0.05),
                  tube((0.16 * x, 0, 0.0), (0.16 * x, 0, 0.95), 0.07)]
    return join(*(parts + list(extra)))


class Parts(unittest.TestCase):
    def test_biped_names(self):
        self.assertEqual(rc.part("Bip01 L Forearm"), "L arm")
        self.assertEqual(rc.part("Bip01 R HorseLink"), "R leg")
        self.assertEqual(rc.part("Bip01 Ponytail1"), "ponytail")
        self.assertEqual(rc.part("Bip01 Spine2"), "body")
        self.assertEqual(rc.part("Dummy03"), "extra")

    def test_unnamed_bones_join_their_limb_unless_long(self):
        world = dict(WORLD, **{"Dummy01": (0.9, 0, 1.55), "Bone01": (0, 0.1, 1.3), "Bone02": (0, 0.6, 1.0)})
        parent = dict(PARENT, **{"Dummy01": "Bip01 L Hand", "Bone01": "Bip01 Spine1", "Bone02": "Bone01"})
        sk = rc.Skeleton(refs=["t"], world=world, parent=parent, lo=[-1, -1, 0], hi=[1, 1, 2])
        parts = rc.limb_parts(sk)
        self.assertEqual(parts["Dummy01"], "L arm")          # a short helper on the hand moves with the arm
        self.assertEqual(parts["Bone01"], "extra:Bone01")    # 0.6 units of chain off the spine is a limb (a tail)
        self.assertEqual(parts["Bip01 Head"], "head")
        self.assertIsNone(parts["Bip01 Spine1"])


class Tips(unittest.TestCase):
    def test_the_figure_has_five_limbs(self):
        body = rc.Body(*figure())
        long = [t for t in body.tips if t["length"] >= 0.15]
        self.assertEqual(len(long), 5)
        self.assertEqual(sum(t["ground"] for t in long), 2)
        arms = sorted(t["length"] for t in long if abs(t["tip"][0]) > 0.5)
        self.assertEqual(len(arms), 2)
        self.assertAlmostEqual(arms[0], arms[1], delta=0.02)
        self.assertAlmostEqual(arms[0], (0.97 - 0.18) / 2, delta=0.06)  # tip to where it leaves the torso, in heights

    def test_lengths_follow_the_body_not_the_pose(self):
        straight = rc.Body(*figure()).tips
        bent = rc.Body(*join(*[tube((0, 0, 0.9), (0, 0, 1.65), 0.18), tube((0, 0, 1.65), (0, 0, 2.0), 0.1),
                               tube((0.15, 0, 1.55), (0.55, 0, 1.55), 0.05), tube((0.55, 0, 1.55), (0.55, -0.42, 1.55), 0.05),
                               tube((-0.15, 0, 1.55), (-0.97, 0, 1.55), 0.05),
                               tube((0.16, 0, 0.0), (0.16, 0, 0.95), 0.07), tube((-0.16, 0, 0.0), (-0.16, 0, 0.95), 0.07)])).tips
        arm = lambda tips, x: max(t["length"] for t in tips if t["tip"][0] * x > 0.3 and t["tip"][2] > 1.3)
        self.assertAlmostEqual(arm(bent, 1), arm(straight, 1), delta=0.04)   # bent at the elbow, same arm


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pos, idx = figure()
        cls.sk = rc.Skeleton.from_mesh(["Characters/Test/Figure"], WORLD, PARENT, pos, idx)

    def test_own_mesh_is_a_shipped_fit(self):
        res = rc.check(*figure(), [self.sk], top=1)
        self.assertEqual(res["route"], "shipped fit")
        self.assertTrue(all(abs(f - 1) < 0.01 for f, bad in res["best"]["factors"].values()))

    def test_longer_arms_ask_for_reproportion(self):
        res = rc.check(*figure(arm_reach=0.2 + 0.77 * 1.5), [self.sk], top=1)
        self.assertEqual(res["route"], "reproportion")
        self.assertEqual(sorted(res["best"]["flagged"]), ["L arm", "R arm"])
        f = res["best"]["factors"]["L arm"][0]
        self.assertTrue(1.3 < f < 1.6, f)
        self.assertIn(f'--scale "Bip01 ? Forearm=', " ".join(res["scale"]))

    def test_a_tail_needs_a_new_skeleton(self):
        res = rc.check(*figure(extra=[tube((0, 0.15, 1.0), (0, 0.9, 0.7), 0.05)]), [self.sk], top=1)
        self.assertEqual(res["route"], "new skeleton")
        self.assertEqual(len(res["best"]["limbs"]["extra"]), 1)

    def test_a_second_pair_of_arms_needs_a_new_skeleton(self):
        lower = [tube((0.15 * x, 0, 1.2), (0.9 * x, 0, 1.2), 0.05) for x in (1, -1)]
        res = rc.check(*figure(extra=lower), [self.sk], top=1)
        self.assertEqual(res["route"], "new skeleton")
        self.assertEqual(len(res["best"]["limbs"]["extra"]), 2)

    def test_report_names_the_route_and_the_skeleton(self):
        text = rc.report(rc.check(*figure(), [self.sk], top=1), "figure.glb")
        self.assertIn("ROUTE: shipped fit", text)
        self.assertIn("Characters/Test/Figure", text)

    def test_skeleton_round_trips_through_json(self):
        import json
        back = rc.Skeleton(**json.loads(json.dumps(self.sk.to_json())))
        self.assertEqual(rc.check(*figure(), [back], top=1)["route"], "shipped fit")


class Factors(unittest.TestCase):
    def test_median_makes_the_unchanged_parts_one(self):
        fs = rc.factors({"L arm": 0.6, "R arm": 0.6, "head": 0.1, "L leg": 0.4}, 0.5,
                        {"L arm": 0.4, "R arm": 0.4, "head": 0.1, "L leg": 0.4}, 0.5)
        self.assertEqual(fs["head"], (1.0, False))
        self.assertEqual(fs["L arm"], (1.5, True))

    def test_few_parts_use_height(self):
        fs = rc.factors({"L arm": 0.6, "R arm": 0.6}, 0.0, {"L arm": 0.4, "R arm": 0.4}, 0.5)
        self.assertEqual(fs["L arm"], (1.5, True))

    def test_a_short_part_needs_a_real_difference(self):
        fs = rc.factors({"tail": 0.06, "L arm": 0.4, "R arm": 0.4}, 0.5, {"tail": 0.08, "L arm": 0.4, "R arm": 0.4}, 0.5)
        self.assertFalse(fs["tail"][1])                       # x0.75, but only 0.02 heights

    def test_an_uncompared_mirror_scales_both_sides(self):
        self.assertEqual(rc.scale_args({"L arm": (1.5, True)}, None),
                         ['--scale "Bip01 ? Forearm=1.5"', '--scale "Bip01 ? Hand=1.5"'])
        self.assertEqual(rc.scale_args({"L arm": (1.5, True), "R arm": (1.0, False)}, None),
                         ['--scale "Bip01 L Forearm=1.5"', '--scale "Bip01 L Hand=1.5"'])

    def test_a_head_is_shown_but_never_flagged(self):
        fs = rc.factors({"head": 0.3, "L arm": 0.4, "R arm": 0.4}, 0.5, {"head": 0.1, "L arm": 0.4, "R arm": 0.4}, 0.5)
        self.assertEqual(fs["head"], (3.0, False))

    def test_scale_arguments(self):
        sk = rc.Skeleton(refs=["t"], world=WORLD, parent=PARENT, lo=[-1, -1, 0], hi=[1, 1, 2])
        self.assertEqual(rc.scale_args({"L arm": (1.5, True), "R arm": (1.46, True), "head": (1.0, False)}, sk),
                         ['--scale "Bip01 ? Forearm=1.48"', '--scale "Bip01 ? Hand=1.48"'])
        self.assertEqual(rc.scale_args({"L leg": (1.3, True), "R leg": (1.0, False)}, sk),
                         ['--scale "Bip01 L Calf=1.3"', '--scale "Bip01 L Foot=1.3"'])


@unittest.skipUnless(DAT and Path(DAT).exists(), "needs data.dat.vanilla.bak")
class ShippedThug(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import enemyedit_core as ec
        import gr2_fit as fit
        from icontool import Library
        lib = Library(DAT)
        ref = "Characters/Monsters/Thugs/Thug Boss"
        tpl = fit.Template(lib.read("Resources/" + ec.model_info(lib, ref).mesh + ".MODEL.GR2"))
        cls.sk = rc.Skeleton.from_template(tpl, [ref])
        cls.pos, cls.idx = rc.mesh_of(tpl)
        cls.tpl = tpl

    def test_own_body_fits(self):
        res = rc.check(self.pos, self.idx, [self.sk], top=1)
        self.assertEqual(res["route"], "shipped fit")
        self.assertEqual(res["best"]["limbs"]["extra"], [])

    def test_tunic_legs_are_not_compared(self):
        self.assertEqual(self.sk.own_missing, ["L leg", "R leg"])    # the tunic joins the thighs at 0.24 of his height

    def test_longer_arms(self):
        H = self.tpl.hi[2] - self.tpl.lo[2]
        px = sum(p[0] for p in self.pos) / len(self.pos)
        sh = abs(self.tpl.bone("Bip01 L UpperArm")[0] - px)
        hip = self.tpl.bone("Bip01 L Thigh")[2]
        arms = [(px + math.copysign(sh + (abs(x - px) - sh) * 1.5, x - px), y, z)
                if abs(x - px) > sh and z > hip + 0.15 * H else (x, y, z) for x, y, z in self.pos]
        res = rc.check(arms, self.idx, [self.sk], top=1)
        self.assertEqual(res["route"], "reproportion")
        self.assertTrue(1.35 < res["best"]["factors"]["L arm"][0] < 1.6)


if __name__ == "__main__":
    unittest.main()
