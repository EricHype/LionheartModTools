"""Tests for blender_kit.py (the Blender starter file and the check for what comes back).

    python -m unittest tests.test_blender_kit -v

Needs the game's `data.dat.vanilla.bak` and skips without it; the round trip also needs Blender (LH_BLENDER or the
default install path) and skips without it. Writes only to temporary folders.

Round trip measured 2026-12-26: the Ghoul Male's kit exported from Blender 5.2 and built by gr2_rig_writer moves
every joint within 2% of its height of the shipped motion (Attack02 worst, 1.95 units of 107), from resampling the
clips at 30 frames a second.

In-game check, 2026-12-26: the serpent's kit, animated by examples/serpent/animate_kit.py, exported and imported, was
summoned as a copy of the Ghoul Male and hit the player for 4 and 10.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import blender_kit as kit  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402

DAT = default_vanilla_dat()
GHOUL = "Characters/Monsters/Undead/Ghoul Male"
spec = importlib.util.spec_from_file_location("build_serpent", ROOT / "examples" / "serpent" / "build_serpent.py")
serpent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serpent)
try:
    BLENDER = kit.find_blender()
except FileNotFoundError:
    BLENDER = None

EXPORT = """import sys, bpy
bpy.ops.export_scene.gltf(filepath=sys.argv[sys.argv.index("--") + 1], export_format="GLTF_SEPARATE",
                          export_yup=False, export_animation_mode="ACTIONS")
"""


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class SheetTest(unittest.TestCase):
    def test_ghoul_clips_and_triggers(self):
        clips = {c.name: c for c in kit.clip_sheet(GHOUL)}
        self.assertEqual(len(clips), 9)
        a = clips["Attack01"]
        self.assertEqual(a.frames, 15)
        self.assertIn((28.0, "STRIKE"), a.triggers)
        self.assertEqual(a.frame_of(28.0), 4)
        self.assertIn((50.0, "LAUNCH"), clips["SpellCast"].triggers)
        self.assertIn((68.0, "sound"), clips["Death"].triggers)
        self.assertTrue(clips["Idle"].loops)
        self.assertFalse(clips["Fidget"].loops)
        self.assertIn("STRIKE at frame 4 (28%)", kit.sheet_text(GHOUL, list(clips.values()), []))

    def test_launch_bones_come_from_the_creatures_wearing_it(self):
        self.assertEqual(kit.launch_bones(GHOUL), [])
        # every creature that names a bone names one its own model has (enemyedit_core's check)
        import enemyedit_core as core
        from icontool import Library
        lib = Library(DAT)
        for ref in ("Characters/Monsters/Skeletons/Skeleton Archer",):
            if core.model_info(lib, ref).exists:
                have = core.model_bones(lib, core.model_info(lib, ref))
                self.assertTrue(set(kit.launch_bones(ref)) <= have)


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class CheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.gl, _ = serpent.write(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def edited(self, change) -> Path:
        g = json.loads(self.gl.read_text())
        change(g)
        p = self.gl.with_name("edited.gltf")
        p.write_text(json.dumps(g))
        return p

    def test_the_serpent_passes(self):
        """its clips are longer than the Ghoul's, which is fine: triggers fire by percentage"""
        self.assertEqual(kit.check(self.gl, GHOUL), [])

    def test_a_missing_clip(self):
        p = self.edited(lambda g: g["animations"].pop())
        self.assertTrue(any("No animation called GetUp" in x for x in kit.check(p, GHOUL)))

    def test_the_root_must_be_bip01(self):
        p = self.edited(lambda g: g["nodes"][0].update(name="Root"))
        self.assertTrue(any("root bone must be called Bip01" in x for x in kit.check(p, GHOUL)))

    def test_lying_down(self):
        """exported with +Y Up ticked: the game's Z becomes glTF's Y"""
        def turn(g):
            for a in g["accessors"]:
                if a["type"] == "VEC3" and "min" in a:
                    lo, hi = a["min"], a["max"]
                    a["min"], a["max"] = [lo[0], lo[2], -hi[1]], [hi[0], hi[2], -lo[1]]
        self.assertTrue(any("lying down" in x for x in kit.check(self.edited(turn), GHOUL)))


@unittest.skipUnless(DAT.is_file() and BLENDER, "needs data.dat.vanilla.bak and Blender")
class RoundTripTest(unittest.TestCase):
    def test_kit_exports_and_builds(self):
        import gr2_rig_writer as rw
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            blend = kit.make(GHOUL, t / "kit.blend", log=lambda s: None)
            (t / "export.py").write_text(EXPORT)
            subprocess.run([str(BLENDER), "-b", str(blend), "-P", str(t / "export.py"), "--", str(t / "back.gltf")],
                           capture_output=True, check=True)
            g = json.loads((t / "back.gltf").read_text())
            self.assertEqual(sorted(a["name"] for a in g["animations"]), sorted(c.name for c in kit.clip_sheet(GHOUL)))
            pos = g["accessors"][g["meshes"][0]["primitives"][0]["attributes"]["POSITION"]]
            self.assertAlmostEqual(pos["max"][2], 107.0, delta=0.5)          # standing, in game units
            self.assertEqual(kit.check(t / "back.gltf", GHOUL), [])
            mod = t / "mod"
            (mod / "files").mkdir(parents=True)
            (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}))
            log = rw.build(GHOUL, "Characters/Monsters/Kit Ghoul", t / "back.gltf", mod)
            self.assertTrue(any(line.startswith("model: 50 bones") for line in log), log[:3])


if __name__ == "__main__":
    unittest.main()
