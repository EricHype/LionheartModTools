"""gr2_extend.py: bone chains for limbs a skeleton does not reach, and the creature built on them.

The test mesh is the Thug Boss's own body with a tail added: a tapered tube out of the back of the hips, curving down.
Its own skeleton reaches every limb but the tail.

In-game check, 2026-12-25: the generated grave ghoul with such a tail, built by `build` on the Hired Goon Sword, was
summoned from Raymundo's test menu and walked, swung and killed the player in four hits (once its can asked for the
Goon's `AttackOneHanded` clips: a can must name clips its creature has, or every swing draws GRANNY MODEL).
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gr2_extend as ge  # noqa: E402
import gr2_fit as fit  # noqa: E402
import model_manifest as mm  # noqa: E402
from test_gr2_fit import DAT, THUG, THUG_GR2, body, write_gltf  # noqa: E402


def with_tail(raw):
    """The Thug Boss body plus a 6-ring tube from the back of the hips, out behind (+y) and down. -> pos, uvs, idx,
    the tip, and how many tail vertices were added (they are last)."""
    verts, uvs, idx = body(raw)
    pos = [p for p, _ in verts]
    tpl = fit.Template(raw)
    H = tpl.hi[2] - tpl.lo[2]
    pel = tpl.bone("Bip01 Pelvis")
    back = max(p[1] for p in pos if abs(p[2] - pel[2]) < 0.05 * H and abs(p[0] - pel[0]) < 0.1 * H)
    L, R = 0.5 * H, 0.045 * H
    base = len(pos)
    centres = []
    for k in range(6):
        t = k / 5
        a = math.radians(20 + 45 * t)
        centres.append((pel[0], back - 0.02 * H + L * t * math.cos(a), pel[2] - L * t * math.sin(a) * 0.8))
    for k, c in enumerate(centres):
        r = R * (1 - 0.8 * k / 5)
        for j in range(6):
            a = 2 * math.pi * j / 6
            pos.append((c[0] + r * math.cos(a), c[1], c[2] + r * math.sin(a)))
            uvs.append(uvs[0])
    tip = (centres[-1][0], centres[-1][1] + 0.05 * H, centres[-1][2] - 0.02 * H)
    pos.append(tip)
    uvs.append(uvs[0])
    idx = list(idx)
    for k in range(5):
        for j in range(6):
            a0, a1 = base + k * 6 + j, base + k * 6 + (j + 1) % 6
            idx += [a0, a1 + 6, a0 + 6, a0, a1, a1 + 6]
    for j in range(6):
        idx += [base + 30 + j, base + 30 + (j + 1) % 6, base + 36]
    return pos, uvs, idx, tip, 37


@unittest.skipUnless(DAT and Path(DAT).exists(), "needs data.dat.vanilla.bak")
class ExtendTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            cls.raw = z.read(THUG_GR2)
        cls.tpl = fit.Template(cls.raw)
        cls.H = cls.tpl.hi[2] - cls.tpl.lo[2]
        pos, uvs, idx, cls.tip, cls.n_tail = with_tail(cls.raw)
        cls.tailed = cls.dir / "tailed.gltf"
        write_gltf(cls.tailed, pos, uvs, idx)
        verts, uvs0, idx0 = body(cls.raw)
        cls.plain = cls.dir / "plain.gltf"
        write_gltf(cls.plain, [p for p, _ in verts], uvs0, idx0)

    def chains(self, mesh):
        m = ge.placed_mesh(self.tpl, mesh, up="z")
        return ge.find_chains(self.tpl, m["pos"], m["idx"])

    def test_its_own_body_needs_no_chain(self):
        self.assertEqual(self.chains(self.plain), [])

    def test_the_tail_gets_one_centre_chain(self):
        chains = self.chains(self.tailed)
        self.assertEqual(len(chains), 1)
        ch = chains[0]
        self.assertEqual(ch["names"], ["Bip01 Tail", "Bip01 Tail1", "Bip01 Tail2", "Bip01 Tail3", "Bip01 TailNub"])
        self.assertIsNone(fit._side(ch["parent"]))                  # a centre bone, not a thigh
        self.assertEqual(len(ch["points"]), 5)
        # the nub ends near the tail's tip (placement moves the mesh by a few units, so compare in heights)
        m = ge.placed_mesh(self.tpl, self.tailed, up="z")
        self.assertLess(math.dist(ch["points"][-1], m["pos"][-1]) / self.H, 0.1)

    def test_build_writes_a_rig_and_skins_the_tail_to_it(self):
        mod = self.dir / "mod"
        (mod / "files").mkdir(parents=True)
        (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}, indent=2))
        log = ge.build(THUG, "Characters/Monsters/Thugs/Tailed Thug", self.tailed, mod, up="z")
        clips = [line for line in log if line.startswith("clip ")]
        self.assertTrue(clips)
        for line in clips:                    # every clip moves the tail; only the nub, a marker, is held at rest
            held = line.split("held at rest: ")[1].split(", ") if "held at rest: " in line else []
            self.assertEqual([b for b in held if "Tail" in b], ["Bip01 TailNub"], line)
        files = mod / "files"
        rig = mm.describe((files / "Cache/Models/Characters/Monsters/Thugs/Tailed Thug Rig.mdl16").read_bytes())
        new = mm.describe((files / "Cache/Models/Characters/Monsters/Thugs/Tailed Thug.mdl16").read_bytes())
        self.assertEqual(new["animations"], rig["animations"])        # the fitted creature plays the rig's clips
        self.assertTrue(all(a.startswith("Models3D/Rigged/Tailed Thug Rig/") for a in rig["animations"]))
        model = fit.Template((files / f"Resources/{new['model']}.MODEL.GR2").read_bytes())
        self.assertIn("Bip01 TailNub", model.names)
        w = fit.template_weights(model)
        tail = w[-self.n_tail:]
        on_tail = sum(1 for _, ws in tail if "Tail" in max(ws, key=ws.get))
        self.assertGreaterEqual(on_tail, self.n_tail - 3)
        self.assertEqual(sum(1 for _, ws in w[:-self.n_tail] if "Tail" in max(ws, key=ws.get)), 0)
        listed = json.loads((mod / "mod.json").read_text())["files"]
        on_disk = sorted(p.relative_to(files).as_posix() for p in files.rglob("*") if p.is_file())
        self.assertEqual(sorted(listed), on_disk)


@unittest.skipUnless(DAT and Path(DAT).exists(), "needs data.dat.vanilla.bak")
class MotionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            raw = z.read(THUG_GR2)
        cls.tpl = fit.Template(raw)
        pos, uvs, idx, _, _ = with_tail(raw)
        mesh = cls.dir / "tailed.gltf"
        write_gltf(mesh, pos, uvs, idx)
        m = ge.placed_mesh(cls.tpl, mesh, up="z")
        cls.chains = ge.find_chains(cls.tpl, m["pos"], m["idx"])

    def rig(self, motion):
        from gltf_to_gr2 import read_accessor, read_gltf_or_glb
        out = ge.write_rig(THUG, self.chains, self.dir / f"rig{motion}.gltf", motion=motion)
        g, b = read_gltf_or_glb(out)
        node = [n.get("name") for n in g["nodes"]].index("Bip01 Tail2")
        self.rest = g["nodes"][node]["rotation"]
        tracks = {}
        for an in g["animations"]:
            for c in an["channels"]:
                if c["target"]["node"] == node and c["target"]["path"] == "rotation":
                    tracks[an["name"]] = read_accessor(g, b, an["samplers"][c["sampler"]]["output"])
        return tracks

    def test_every_clip_sways_the_tail_and_loops(self):
        tracks = self.rig(1.0)
        self.assertEqual(sorted(tracks), sorted(a.rsplit("/", 1)[1] for a in mm.describe(
            fit.template_files(THUG)[0])["animations"]))
        for name, q in tracks.items():
            spread = max(max(abs(a[k] - q[0][k]) for k in range(4)) for a in q)
            self.assertGreater(spread, 0.02, name)                          # it moves
            if not name.lower().startswith("death"):
                self.assertLess(max(abs(q[0][k] - q[-1][k]) for k in range(4)), 1e-4, name)   # and loops

    def test_the_death_dies_away_to_rest(self):
        q = self.rig(1.0)["Death"]
        self.assertLess(max(abs(q[-1][k] - self.rest[k]) for k in range(4)), 1e-4)    # it ends at rest
        self.assertGreater(max(abs(q[0][k] - self.rest[k]) for k in range(4)), 0.02)  # Tail2 lags, so it starts off it

    def test_still_adds_no_channels(self):
        self.assertEqual(self.rig(0.0), {})

    def test_a_tail_sways_about_the_vertical_and_a_wing_beats_across(self):
        self.assertEqual(ge.axis_for({"names": ["Bip01 Tail"], "points": [(0, 0, 0), (0, 10, -10)]}), (0.0, 0.0, 1.0))
        ax = ge.axis_for({"names": ["Bip01 L Extra"], "points": [(0, 0, 50), (30, 0, 60)]})
        self.assertAlmostEqual(abs(ax[1]), 1.0)                 # a wing out along x beats about the front-back axis


if __name__ == "__main__":
    unittest.main()
