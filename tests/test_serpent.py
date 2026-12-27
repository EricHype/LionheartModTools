"""The serpent example: a creature with nothing shipped in it but the container.

    python -m unittest tests.test_serpent -v

Needs the game's `data.dat.vanilla.bak` and skips without it. Writes only to a temporary folder.

In-game check, 2026-12-25: built onto the Ghoul Male as the test mod's Grave Ghoul and summoned from Raymundo's test
menu, it came out beside the player, turned to face them and killed them in three strikes (13, 9, 11) with the can's
`Sequence Name=Attack`; its tail took a different curve from frame to frame.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import gr2_format as gf  # noqa: E402
import gr2_rig_writer as rw  # noqa: E402
import gr2_texture_writer as tw  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from gr2_to_gltf import field, _group_repeated_records  # noqa: E402

DAT = default_vanilla_dat()
spec = importlib.util.spec_from_file_location("build_serpent", ROOT / "examples" / "serpent" / "build_serpent.py")
serpent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serpent)


class ShapeTest(unittest.TestCase):
    def test_skin_weights_sum_to_one_and_name_real_bones(self):
        pos, _, _, joints, weights, idx = serpent.build_mesh()
        self.assertEqual(len(pos), len(joints))
        for j, w in zip(joints, weights):
            self.assertAlmostEqual(sum(w), 1.0, places=5)
            self.assertTrue(all(0 <= k < len(serpent.NAMES) for k in j))
        self.assertEqual(max(idx), len(pos) - 1)

    def test_it_lies_on_the_ground_and_faces_minus_y(self):
        pos = serpent.build_mesh()[0]
        self.assertGreater(min(p[2] for p in pos), -0.5)              # nothing below the floor
        self.assertLess(min(p[2] for p in pos), 2.0)                  # and the belly touches it
        head = serpent.POS["Bip01 HeadNub"]
        self.assertLess(head[1], 0)                                   # the snout is the front: -Y, as the game faces
        self.assertLess(max(p[2] for p in pos), 107 * 0.75)          # lower than the Ghoul Male it is built on

    def test_the_strike_gapes_then_bites_on_the_trigger(self):
        """the jaw opens (a positive pitch, down) while the neck draws back, is widest through the throw, and is shut
        when the blow lands at HITS; the neck is thrown furthest forward there"""
        for clip in ("Attack01", "Attack02"):
            dur, hit = serpent.CLIPS[clip], serpent.HITS[clip]
            jaw = [serpent.pose(clip, dur * f / 100, dur)[0]["Bip01 Jaw"][0] for f in range(101)]
            neck = [sum(serpent.pose(clip, dur * f / 100, dur)[0][n][0] for n in serpent.NECKS[:2])
                    for f in range(101)]                                  # the first skeleton's Neck1
            h = round(hit * 100)
            self.assertGreater(max(jaw), 45, clip)                        # wide, and downward
            self.assertIn(jaw.index(max(jaw)), range(h - 12, h - 3), clip)
            self.assertLess(jaw[h], 1, clip)                              # shut on the blow
            self.assertLess(min(neck[:h - 8]), -25, clip)                 # drawn back into the S first
            self.assertIn(neck.index(max(neck)), range(h - 1, h + 8), clip)

    def test_the_mouth_opens_and_the_fangs_stay_inside(self):
        """the head's skin splits along the mouth: the lips are doubled, one copy on the jaw; the mouth's inside
        and two fangs are painted from their own patches"""
        pos, nrm, uv, joints, weights, idx = serpent.build_mesh()
        jaw = serpent.NAMES.index("Bip01 Jaw")
        mouth = [i for i, t in enumerate(uv) if t == serpent.MOUTH_UV]
        fangs = [i for i, t in enumerate(uv) if t == serpent.FANG_UV]
        self.assertEqual(len(fangs), 8)                                     # two cones of four
        self.assertTrue(mouth)
        self.assertTrue(all(joints[i][0] == jaw for i in mouth if nrm[i][2] > 0))      # the floor moves with the jaw
        self.assertTrue(all(jaw not in joints[i][:1] for i in fangs))                 # the fangs with the head
        tips = [fangs[3], fangs[7]]
        y = pos[tips[0]][1]
        lowest = min(p[2] for i, p in enumerate(pos) if abs(p[1] - y) < 3 and serpent.HEAD_V <= uv[i][1] <= serpent.HEAD_END)
        self.assertTrue(all(pos[t][2] > lowest for t in tips))              # inside the shut jaw

    def test_looping_clips_end_where_they_start(self):
        for clip in ("Idle", "Fidget", "Walk"):
            dur = serpent.CLIPS[clip]
            a, b = serpent.pose(clip, 0.0, dur)[0], serpent.pose(clip, dur, dur)[0]
            for n in serpent.NAMES:
                for k in range(3):
                    self.assertAlmostEqual(a[n][k], b[n][k], places=4, msg=f"{clip} {n}")


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class BuildTest(unittest.TestCase):
    def test_build_onto_the_ghoul_with_its_own_texture(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            gl, png = serpent.write(t / "src")
            mod = t / "mod"
            mod.mkdir()
            (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}, indent=2))
            log = rw.build("Characters/Monsters/Undead/Ghoul Male", "Characters/Monsters/Serpent", gl, mod,
                           "Models3D/New/Serpent", str(DAT), texture=png)
            self.assertTrue(any("texture" in line and "256x256" in line for line in log), log)
            model = next(mod.rglob("*.MODEL.GR2")).read_bytes()
            doc = gf.GrannyFile.load_from_bytes(model)
            m = field(doc.root_elements, "Models").value[0]
            names = [field(r, "Name").value
                     for r in _group_repeated_records(field(field(m, "Skeleton").value, "Bones").value, rw.BONE_FIELDS)]
            self.assertEqual(sorted(names), sorted(serpent.NAMES))      # none of the ghoul's bones survive
            tex = tw.textures(rw.Gr2Doc(model))
            self.assertEqual({field(x, "Width").value for x in tex[:1]}, {256})
            anims = sorted(p.name for p in mod.rglob("*.ANIMATION.GR2"))
            self.assertEqual(len(anims), len(serpent.CLIPS))
            listed = json.loads((mod / "mod.json").read_text())["files"]
            on_disk = sorted(str(p.relative_to(mod / "files")).replace("\\", "/") for p in (mod / "files").rglob("*")
                             if p.is_file())
            self.assertEqual(sorted(listed), on_disk)


if __name__ == "__main__":
    unittest.main()
