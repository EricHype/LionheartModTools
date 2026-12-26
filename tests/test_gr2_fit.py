"""Tests for gr2_fit.py: an unrigged mesh fitted onto a shipped creature's skeleton.

    python -m unittest tests.test_gr2_fit -v

Needs the game's `data.dat.vanilla.bak`; the tests skip without it. Writes only to a temporary folder.

The main check fits the Thug Boss's own body, stripped of its bones, back onto the Thug Boss: it must land where it
was and be skinned mostly to the bones its artist used.

In-game check, 2026-12-22: a grave ghoul from TRELLIS (Y-up, no normals), decimated to 1,100 triangles and fitted to
the Thug Boss (arms raised 6.9, legs moved out about 4), rendered and walked the Barcelona Gate District on the Thug
Boss's clips. That model came from this module's procedure before it was a module; the module's output agrees with it
to 1.24 units per vertex and on 1,346 of 1,358 vertices' main bone. Then `build`'s own output (a Y-up Blender export,
the creature cloned by enemyedit_core and summoned from Raymundo's test menu) rendered and walked in game.
"""
from __future__ import annotations

import json
import math
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gr2_fit as fit  # noqa: E402
import gr2_format as gf  # noqa: E402
import model_manifest as mm  # noqa: E402
import reproportion as rp  # noqa: E402
import png_io  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gr2_to_gltf import _group_repeated_records, field, flat  # noqa: E402

DAT = default_vanilla_dat()
THUG = "Characters/Monsters/Thugs/Thug Boss"
THUG_GR2 = "Resources/Models3D/Enemies/Barcelona/Thugs/Models/Thug Boss/Thug Boss.MODEL.GR2"
GHOUL_GR2 = "Resources/Models3D/Enemies/Ghoul Male/GoulMale.MODEL.gr2"


def body(raw: bytes, name="Sizeman"):
    """[(position, main bone name)], uvs, indices of one mesh."""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d, "m.gr2")
        p.write_bytes(raw)
        g = gf.GrannyFile.load_from_file(str(p))
    for m in field(g.root_elements, "Meshes").value:
        if field(m, "Name").value != name:
            continue
        names = [field(r, "BoneName").value for r in
                 _group_repeated_records(field(m, "BoneBindings").value, ["BoneName", "OBBMin", "OBBMax", "TriangleIndices"])]
        verts, uvs = [], []
        for v in field(field(m, "PrimaryVertexData").value, "Vertices").value:
            ws, bi = flat(field(v, "BoneWeights")), flat(field(v, "BoneIndices"))
            verts.append((tuple(flat(field(v, "Position"))), names[int(bi[max(range(4), key=lambda k: ws[k])])]))
            uvs.append(tuple(flat(field(v, "TextureCoordinates0"))))
        idx = [e.value for e in field(field(m, "PrimaryTopology").value, "Indices").value]
        return verts, uvs, idx
    raise KeyError(name)


def write_gltf(path: Path, pos, uvs, idx):
    """A bare glTF: one mesh, positions, UVs and indices, no normals, no skin, no image."""
    b = b"".join(struct.pack("<3f", *p) for p in pos)
    ub = b"".join(struct.pack("<2f", *u) for u in uvs)
    ib = b"".join(struct.pack("<I", i) for i in idx)
    data = b + ub + ib
    lo = [min(p[k] for p in pos) for k in range(3)]
    hi = [max(p[k] for p in pos) for k in range(3)]
    j = {"asset": {"version": "2.0"},
         "buffers": [{"byteLength": len(data), "uri": path.stem + ".bin"}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(b)},
                         {"buffer": 0, "byteOffset": len(b), "byteLength": len(ub)},
                         {"buffer": 0, "byteOffset": len(b) + len(ub), "byteLength": len(ib)}],
         "accessors": [{"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": lo, "max": hi},
                       {"bufferView": 1, "componentType": 5126, "count": len(uvs), "type": "VEC2"},
                       {"bufferView": 2, "componentType": 5125, "count": len(idx), "type": "SCALAR"}],
         "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2}]}],
         "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
    path.with_suffix(".bin").write_bytes(data)
    path.write_text(json.dumps(j))


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class FitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            cls.raw = z.read(THUG_GR2)
        cls.verts, cls.uvs, cls.idx = body(cls.raw)
        cls.zup = cls.dir / "zup.gltf"
        write_gltf(cls.zup, [p for p, _ in cls.verts], cls.uvs, cls.idx)
        cls.yup = cls.dir / "yup.gltf"         # the same mesh as glTF stores it: game (x, y, z) -> glTF (x, z, -y)
        write_gltf(cls.yup, [(x, z, -y) for (x, y, z), _ in cls.verts], cls.uvs, cls.idx)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_thug_fits_back_onto_itself(self):
        out, log = fit.fit(self.raw, self.zup, up="z", warp_limbs=False)
        new, _, idx = body(out)
        self.assertEqual(idx, self.idx)
        shift = [q[k] - p[k] for k in range(3) for (p, _), (q, _) in [(self.verts[0], new[0])]]
        for (p, _), (q, _) in zip(self.verts, new):  # one rigid shift: centred on the pelvis, not on its own box
            self.assertLess(max(abs(q[k] - p[k] - shift[k]) for k in range(3)), 1e-3)
        self.assertLess(max(abs(c) for c in shift), 1.0, shift)
        same = sum(a == b for (_, a), (_, b) in zip(self.verts, new))
        self.assertGreater(same / len(new), 0.75, f"{same} of {len(new)} on the artist's main bone")   # 483 of 599

    def test_y_up_input_lands_the_same(self):
        a, _ = fit.fit(self.raw, self.zup, up="z", warp_limbs=False)
        b, _ = fit.fit(self.raw, self.yup, up="y", warp_limbs=False)
        for (p, bp), (q, bq) in zip(body(a)[0], body(b)[0]):
            self.assertLess(max(abs(x - y) for x, y in zip(p, q)), 1e-3)
            self.assertEqual(bp, bq)

    def test_turn(self):
        turned = self.dir / "turned.gltf"      # facing backwards, then turned round by --turn
        write_gltf(turned, [(-x, -y, z) for (x, y, z), _ in self.verts], self.uvs, self.idx)
        a, _ = fit.fit(self.raw, self.zup, up="z", warp_limbs=False)
        b, _ = fit.fit(self.raw, turned, up="z", turn=180, warp_limbs=False)
        for (p, _), (q, _) in zip(body(a)[0], body(b)[0]):
            self.assertLess(max(abs(x - y) for x, y in zip(p, q)), 1e-3)

    def test_warp_leaves_a_fitting_body_nearly_alone(self):
        """The Thug's own limbs already sit on its bones, so the warp has little to do."""
        out, log = fit.fit(self.raw, self.zup, up="z")
        self.assertTrue(any(l.startswith("arms moved") for l in log), log)
        worst = max(max(abs(a - b) for a, b in zip(p, q)) for (p, _), (q, _) in zip(self.verts, body(out)[0]))
        self.assertLess(worst, 6.0)

    def test_template_weights_on_itself_are_the_artists(self):
        """Copying the template's own weights onto its own mesh gives back the artist's main bones."""
        out, log = fit.fit(self.raw, self.zup, up="z", warp_limbs=False, weights="template", smooth_passes=0)
        self.assertIn("weights copied from the template's own mesh", log)
        new = body(out)[0]
        same = sum(a == b for (_, a), (_, b) in zip(self.verts, new))
        self.assertGreater(same / len(new), 0.95, f"{same} of {len(new)} on the artist's main bone")

    def test_arms_bent_forward_are_centred_on_the_bones(self):
        """The Thug's own arms with forearms and hands pushed 6 units forward (as a generated arm reaching ahead)
        come back onto the arm line, and the upper arms by the shoulder are left alone."""
        tpl = fit.Template(self.raw)
        px = tpl.bone("Bip01 Pelvis")[0]
        shoulder = abs(tpl.bone("Bip01 L UpperArm")[0] - px)
        reach = abs(tpl.bone("Bip01 L Hand")[0] - px) - shoulder
        waist = tpl.bone("Bip01 Pelvis")[2] + 5
        pos = [p for p, _ in self.verts]
        far = [i for i, p in enumerate(pos) if abs(p[0] - px) - shoulder > 0.6 * reach and p[2] > waist]
        near = [i for i, p in enumerate(pos) if 0 < abs(p[0] - px) - shoulder < 0.05 * reach and p[2] > waist]
        self.assertTrue(far and near)
        bent = [(x, y - 6.0, z) if i in far else (x, y, z) for i, (x, y, z) in enumerate(pos)]
        out, worst = fit._centre_arms(bent, tpl, px, shoulder, waist, a_posed=False)
        mean_y = lambda ps, ix: sum(ps[i][1] for i in ix) / len(ix)  # noqa: E731
        self.assertLess(abs(mean_y(out, far) - mean_y(pos, far)), 1.5)
        self.assertGreater(worst, 4.0)
        self.assertEqual([out[i] for i in near], [bent[i] for i in near])

    def test_smoothing_spreads_a_hard_boundary(self):
        """A strip whose left half is all bone A and right half all bone B: smoothing grades the seam over a few
        edges, leaves the far ends alone, and keeps every vertex's weights summing to 1."""
        pos = [(x, y, 0.0) for x in range(10) for y in (0, 1)]
        idx = []
        for x in range(9):
            a, b, c, d = 2 * x, 2 * x + 1, 2 * x + 2, 2 * x + 3
            idx += [a, b, c, b, d, c]
        vw = [(["A"], [1.0]) if p[0] < 5 else (["B"], [1.0]) for p in pos]
        self.assertEqual(fit.smooth_weights(pos, vw, idx, 0), vw)
        out = fit.smooth_weights(pos, vw, idx, 4)
        a = [dict(zip(*out[2 * x])).get("A", 0.0) for x in range(10)]
        self.assertEqual(a[0], 1.0)
        self.assertEqual(a[9], 0.0)
        self.assertTrue(all(a[i] >= a[i + 1] for i in range(9)), a)
        self.assertTrue(0.6 < a[4] < 0.9 and 0.1 < a[5] < 0.5, a)
        for bones, ws in out:
            self.assertAlmostEqual(sum(ws), 1.0)

    def test_cloth_between_the_legs_goes_partly_to_the_pelvis(self):
        """On the Ghoul Male's skeleton: a vertex midway between the thighs, in front, takes pelvis weight; one on a
        thigh, one below the knees and a hand beside the thigh keep theirs."""
        with zipfile.ZipFile(DAT) as z:
            tpl = fit.Template(z.read(GHOUL_GR2))
        pel, lt, lc = (tpl.bone(n) for n in ("Bip01 Pelvis", "Bip01 L Thigh", "Bip01 L Calf"))
        mid_z = (pel[2] + lc[2]) / 2
        cloth = (pel[0], pel[1] - 6.0, mid_z)
        thigh = ((lt[0] + lc[0]) / 2, (lt[1] + lc[1]) / 2, (lt[2] + lc[2]) / 2)
        shin = (lc[0], lc[1], lc[2] - 5.0)
        hand = (lt[0] + 12.0, lt[1], mid_z)
        legs = (["Bip01 L Thigh", "Bip01 R Thigh"], [0.5, 0.5])
        vw = [legs, (["Bip01 L Thigh"], [1.0]), (["Bip01 L Calf"], [1.0]), (["Bip01 L Hand"], [1.0])]
        out, n = fit.between_legs([cloth, thigh, shin, hand], vw, tpl)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(dict(zip(*out[0]))["Bip01 Pelvis"], 0.5, delta=0.05)
        self.assertEqual(out[1:], vw[1:])

    def test_height(self):
        out, log = fit.fit(self.raw, self.zup, up="z", warp_limbs=False, height=60.0)
        zs = [p[2] for p, _ in body(out)[0]]
        self.assertAlmostEqual(max(zs) - min(zs), 60.0, places=3)

    def test_a_posed_template_swings_the_arms_down(self):
        """The Ghoul Male stands with its arms angled down; the T-posed Thug's hands must come down to its hands."""
        with zipfile.ZipFile(DAT) as z:
            ghoul = z.read(GHOUL_GR2)
        tpl = fit.Template(ghoul)
        out, log = fit.fit(ghoul, self.zup, up="z", weights="template")
        self.assertTrue(any(l.startswith("arms swung") for l in log), log)
        hand = tpl.bone("Bip01 L Hand")
        px = tpl.bone("Bip01 Pelvis")[0]
        tips = [p for p, _ in body(out, "ghoul_male")[0] if abs(p[0] - px) > abs(hand[0] - px)]
        self.assertTrue(tips)
        self.assertLess(max(p[2] for p in tips), tpl.bone("Bip01 L UpperArm")[2])   # every arm-tip below the shoulder

    def test_build_lays_out_a_creature(self):
        mod = self.dir / "mod"
        (mod / "files").mkdir(parents=True)
        (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}, indent=2))
        fit.build(THUG, "Characters/Monsters/Undead/Grave Ghoul", self.zup, mod, up="z")
        self.assertEqual(sorted(json.loads((mod / "mod.json").read_text())["files"]),
                         ["Cache/Models/Characters/Monsters/Undead/Grave Ghoul.mdl16",
                          "Resources/Models3D/Fitted/Grave Ghoul/Thug Boss.MODEL.GR2",
                          "Resources/Models3D/Fitted/Grave Ghoul/Thug Boss.MODEL.TXT"])
        folder = mod / "files/Resources/Models3D/Fitted/Grave Ghoul"
        self.assertTrue((folder / "Thug Boss.MODEL.GR2").is_file())
        with zipfile.ZipFile(DAT) as z:
            side = z.read(THUG_GR2.replace(".MODEL.GR2", ".MODEL.TXT"))
        self.assertEqual((folder / "Thug Boss.MODEL.TXT").read_bytes(), side)
        info_raw = (mod / "files/Cache/Models/Characters/Monsters/Undead/Grave Ghoul.mdl16").read_bytes()
        info = mm.describe(info_raw)
        self.assertEqual(info["model"], "Models3D/Fitted/Grave Ghoul/Thug Boss")
        self.assertEqual([v for s, v, _ in mm.slots(info_raw) if s == "Body" and v], ["Thug Boss"])

    def test_build_onto_a_creature_in_the_mod(self):
        """A template the mod itself holds (as reproportion.py writes one) is read from the mod, not the archive."""
        mod = self.dir / "mod2"
        (mod / "files").mkdir(parents=True)
        (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}, indent=2))
        rp.build(THUG, "Characters/Monsters/Thugs/Long Thug", [("Bip01 ? Forearm", 1.5)], mod)
        fit.build("Characters/Monsters/Thugs/Long Thug", "Characters/Monsters/Thugs/Long Thug Fitted", self.zup, mod,
                  up="z")
        def forearm(raw):
            w = fit.Template(raw).world
            return math.dist(w["Bip01 L UpperArm"], w["Bip01 L Forearm"])
        with zipfile.ZipFile(DAT) as z:
            plain = forearm(z.read(THUG_GR2))
        built = forearm((mod / "files/Resources/Models3D/Fitted/Long Thug Fitted/Thug Boss.MODEL.GR2").read_bytes())
        self.assertAlmostEqual(built / plain, 1.5, places=2)
        info = mm.describe((mod / "files/Cache/Models/Characters/Monsters/Thugs/Long Thug Fitted.mdl16").read_bytes())
        self.assertTrue(all(a.startswith("Models3D/Reproportioned/Long Thug/") for a in info["animations"]))

    def test_two_meshes_are_refused(self):
        j = json.loads(self.zup.read_text())
        j["meshes"].append(j["meshes"][0])
        two = self.dir / "zup2.gltf"           # same folder, so the buffer "zup.bin" still resolves
        two.write_text(json.dumps(j))
        with self.assertRaisesRegex(ValueError, "join them"):
            fit.fit(self.raw, two, up="z")


class ImageTest(unittest.TestCase):
    def test_resize_averages(self):
        px = bytes([0, 0, 0, 255, 100, 100, 100, 255] * 2 + [200, 0, 0, 255] * 4)   # 4 wide, 2 high
        out = fit.resize_rgba(4, 2, px, 2, 1)
        self.assertEqual(out, bytes([125, 25, 25, 255] * 2))     # black, grey, red, red

    def test_png_padded_after_iend_reads(self):
        """Blender pads a .glb's embedded PNG to 4 bytes with spaces after IEND."""
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "a.png")
            png_io.write_rgba(p, 2, 2, bytes([10, 20, 30, 255] * 4))
            p.write_bytes(p.read_bytes() + b"   ")
            self.assertEqual(png_io.read_rgba(p), (2, 2, bytearray([10, 20, 30, 255] * 4)))


if __name__ == "__main__":
    unittest.main()
