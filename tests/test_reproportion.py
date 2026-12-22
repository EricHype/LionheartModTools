"""Tests for reproportion.py: a creature with new proportions, its clips changed to match.

    python -m unittest tests.test_reproportion -v

Needs the game's `data.dat.vanilla.bak`; the tests skip without it. Writes only to a temporary folder.

In-game check, 2026-12-22: Longbear, the Bear Cub with lower legs x1.8 behind and x1.5 in front, under its own manifest
and clips. Fang, pointed at it, stood visibly taller on long legs with the paws on the floor, and walked without
tearing.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import gr2_format as gf  # noqa: E402
import model_manifest as mm  # noqa: E402
import reproportion as rp  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gr2_to_gltf import field, flat, ref_floats, _group_repeated_records  # noqa: E402
from test_gr2_mesh_writer import mesh_arrays  # noqa: E402

DAT = default_vanilla_dat()
BEAR = "Characters/Monsters/Animals/Bear Cub"
BEAR_DIR = "Resources/Models3D/Enemies/Animals/Bear Cub/"
LEGS = [("Bip01 ? Calf", 1.8), ("Bip01 ? Foot", 1.8), ("Bip01 ? Forearm", 1.5), ("Bip01 ? Hand", 1.5)]


def rest(raw):
    m = field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Models").value[0]
    return {field(b, "Name").value: field(b, "Transform").value["translation"] for b in rp._bones(m)}


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class ReproportionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cls.z = zipfile.ZipFile(DAT)
        cls.model = cls.z.read(BEAR_DIR + "Bear.MODEL.GR2")
        cls.log = rp.build(BEAR, "Characters/Monsters/Animals/Longbear", LEGS, cls.dir / "mod")
        cls.out = cls.dir / "mod/files/Resources/Models3D/Reproportioned/Longbear"

    @classmethod
    def tearDownClass(cls):
        cls.z.close()
        cls.tmp.cleanup()

    def test_no_factors_changes_nothing(self):
        new, rep = rp.reproportion_model(self.model, {})
        (self.dir / "a.gr2").write_bytes(self.model)
        (self.dir / "b.gr2").write_bytes(new)
        a, b = mesh_arrays(self.dir / "a.gr2"), mesh_arrays(self.dir / "b.gr2")
        for m in a:
            self.assertEqual([v[0] for v in a[m]["verts"]], [v[0] for v in b[m]["verts"]])
        self.assertAlmostEqual(rep["ground"], 0.0, places=6)

    def test_lengths_scaled(self):
        old, new = rest(self.model), rest((self.out / "Bear.MODEL.GR2").read_bytes())
        for bone, k in (("Bip01 L Calf", 1.8), ("Bip01 R Hand", 1.5), ("Bip01 Spine1", 1.0)):
            for p, q in zip(old[bone], new[bone]):
                self.assertAlmostEqual(q, p * k, places=3, msg=bone)

    def test_clips_agree_with_the_skeleton(self):
        """A constant position track equal to a bone's rest length before must equal the new rest length after."""
        new_rest = rest((self.out / "Bear.MODEL.GR2").read_bytes())
        old_rest = rest(self.model)
        checked = 0
        for clip in ("Idle", "Walk", "Death", "Attack"):
            for raw, rest_ in ((self.z.read(BEAR_DIR + clip + ".ANIMATION.GR2"), old_rest),
                               ((self.out / (clip + ".ANIMATION.GR2")).read_bytes(), new_rest)):
                tg = field(field(gf.GrannyFile.load_from_bytes(raw).root_elements, "Animations").value[0],
                           "TrackGroups").value[0]
                for t in _group_repeated_records(field(tg, "TransformTracks").value, ["Name"]):
                    n = field(t, "Name").value
                    if n not in ("Bip01 L Calf", "Bip01 R Forearm"):
                        continue
                    c = ref_floats(field(field(t, "PositionCurve").value, "Controls"))
                    if len(c) == 3:
                        for p, q in zip(c, rest_[n]):
                            self.assertAlmostEqual(p, q, places=2, msg=(clip, n))
                        checked += 1
        self.assertGreater(checked, 0)

    def test_feet_stay_on_the_floor(self):
        for clip in ("Idle", "Walk", "Attack"):
            before = rp.posed_min_z(self.model, self.z.read(BEAR_DIR + clip + ".ANIMATION.GR2"))
            after = rp.posed_min_z((self.out / "Bear.MODEL.GR2").read_bytes(),
                                   (self.out / (clip + ".ANIMATION.GR2")).read_bytes())
            self.assertAlmostEqual(before, after, delta=1.0, msg=clip)

    def test_manifest_names_the_new_files(self):
        info = mm.describe((self.dir / "mod/files/Cache/Models/Characters/Monsters/Animals/Longbear.mdl16").read_bytes())
        self.assertEqual(info["model"], "Models3D/Reproportioned/Longbear/Bear")
        self.assertTrue(all(a.startswith("Models3D/Reproportioned/Longbear/") for a in info["animations"]))
        for a in info["animations"]:
            self.assertTrue((self.out / (a.rsplit("/", 1)[1] + ".ANIMATION.GR2")).is_file(), a)

    def test_root_and_unknown_bones_are_refused(self):
        with self.assertRaisesRegex(ValueError, "root"):
            rp.reproportion_model(self.model, {"Bip01": 2.0})
        with self.assertRaisesRegex(ValueError, "no bone matches"):
            rp.factors_for(["Bip01"], [("Bip01 Tail*", 1.2)])


if __name__ == "__main__":
    unittest.main()
