"""Tests for gr2_anim_writer.py and the curve evaluation it shares with gr2_to_gltf.py.

    python -m unittest tests.test_gr2_anim_writer -v

The round-trip tests need the game's `data.dat.vanilla.bak` and skip without it. Writes only to a temporary folder.

In-game check, 2026-12-22: Spinbear, the Bear Cub under its own manifest with a new Idle authored in glTF (root lifted
30 units and turning a full circle, head nodding), written by this tool. Fang turned in place between screenshots. An
earlier version, whose root and head curves stopped at 3 s of a 4 s clip, crashed the game; curves now always span the
whole clip, and the vanilla Idle passed through the writer unchanged rendered normally.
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

import gr2_anim_writer as aw  # noqa: E402
import gr2_format as gf  # noqa: E402
import gr2_to_gltf as g2g  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gltf_to_gr2 import read_gltf_or_glb  # noqa: E402
from gr2_to_gltf import field, ref_floats, _group_repeated_records  # noqa: E402

DAT = default_vanilla_dat()
BEAR = "Resources/Models3D/Enemies/Animals/Bear Cub/"


class CurveTest(unittest.TestCase):
    """Values measured from granny2.dll's GrannySampleBSpline (2026-12-22): knots 0..5, x-controls 10,20,30,50,80,90."""
    K = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]
    C = [x for v in (10, 20, 30, 50, 80, 90) for x in (float(v), 0.0, 0.0)]

    def at(self, degree, t):
        return aw.sample_curve(degree, self.K, self.C, 3, t)[0]

    def test_degree_0_holds_the_span_end(self):
        self.assertEqual(self.at(0, 1.5), 30.0)

    def test_degree_1_is_linear_through_the_keys(self):
        self.assertAlmostEqual(self.at(1, 2.5), 40.0)
        self.assertAlmostEqual(self.at(1, 3.0), 50.0)

    def test_degree_2_matches_the_dll(self):
        for t, want in ((1.5, 20.0), (2.0, 25.0), (2.25, 27.8125), (2.5, 31.25), (2.75, 35.3125), (3.0, 40.0)):
            self.assertAlmostEqual(self.at(2, t), want, places=3, msg=t)


def curves(raw):
    an = field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Animations").value[0]
    tg = field(an, "TrackGroups").value[0]
    out = {}
    for t in _group_repeated_records(field(tg, "TransformTracks").value, ["Name"]):
        for c, dim in (("PositionCurve", 3), ("OrientationCurve", 4)):
            cv = field(t, c).value
            out[(field(t, "Name").value, c)] = (field(cv, "Degree").value, ref_floats(field(cv, "Knots")),
                                                ref_floats(field(cv, "Controls")), dim)
    return field(an, "Duration").value, out


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class WriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            for f in ("Bear.MODEL.GR2", "Walk.ANIMATION.GR2"):
                (cls.dir / f).write_bytes(z.read(BEAR + f))
        cls.gltf = cls.dir / "walk.gltf"
        g2g.export_model(str(cls.dir / "Bear.MODEL.GR2"), str(cls.gltf), [str(cls.dir / "Walk.ANIMATION.GR2")])
        cls.template = (cls.dir / "Walk.ANIMATION.GR2").read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def write(self, gltf_json=None):
        gl, b = read_gltf_or_glb(self.gltf)
        return aw.write_clip(self.template, gltf_json or gl, b)

    def test_round_trip_matches_the_original_motion(self):
        out, rep = self.write()
        dur, a = curves(self.template)
        dur2, b = curves(out)
        self.assertAlmostEqual(dur, dur2, places=4)
        worst = {3: 0.0, 4: 0.0}
        for key, (deg, kn, ct, dim) in a.items():
            if not kn:
                continue
            d2, k2, c2, _ = b[key]
            for i in range(121):
                t = dur * i / 120
                p, q = aw.sample_curve(deg, kn, ct, dim, t), aw.sample_curve(d2, k2, c2, dim, t)
                if dim == 4 and sum(x * y for x, y in zip(p, q)) < 0:
                    q = [-x for x in q]
                worst[dim] = max(worst[dim], max(abs(x - y) for x, y in zip(p, q)))
        self.assertLess(worst[3], 0.15)       # units, on a bear 130 tall
        self.assertLess(worst[4], 0.01)       # quaternion component, under a degree

    def test_every_moving_curve_spans_the_clip(self):
        j = json.loads(self.gltf.read_text())
        anim = j["animations"][0]
        ch = anim["channels"][0]                       # cut one channel short: it must still reach the clip's end
        s = anim["samplers"][ch["sampler"]]
        acc = j["accessors"][s["input"]]
        acc_out = j["accessors"][s["output"]]
        acc["count"] = acc_out["count"] = max(2, acc["count"] // 2)
        acc.pop("max", None)
        acc.pop("min", None)
        out, rep = self.write(j)
        dur, cs = curves(out)
        for key, (deg, kn, ct, dim) in cs.items():
            if len(kn) > 1:
                self.assertAlmostEqual(kn[0], 0.0, places=5, msg=key)
                self.assertAlmostEqual(kn[-1], dur, places=5, msg=key)

    def test_bad_keys_are_refused(self):
        with self.assertRaisesRegex(ValueError, "do not increase"):
            aw._check_keys("b", "translation", [0.0, 0.5, 0.5], [[0, 0, 0]] * 3)
        with self.assertRaisesRegex(ValueError, "unit quaternion"):
            aw._check_keys("b", "rotation", [0.0, 1.0], [[0, 0, 0, 1], [137.9, 84.8, -26.2, 1.0]])
        j = json.loads(self.gltf.read_text())
        j["buffers"].append({"uri": "x.bin", "byteLength": 4})
        with self.assertRaisesRegex(ValueError, "more than one buffer"):
            self.write(j)


if __name__ == "__main__":
    unittest.main()
