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
        ge.build(THUG, "Characters/Monsters/Thugs/Tailed Thug", self.tailed, mod, up="z")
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


if __name__ == "__main__":
    unittest.main()
