"""Tests for the enemy editor's model import (enemyedit_import.py and its wizard).

    python -m unittest tests.test_enemyedit_import -v

Needs the game's `data.dat.vanilla.bak` and skips without it; the wizard test also needs PySide6. Writes only to
temporary folders. Two meshes, both made here: the Thug Boss's own body (a plain mesh, which must route as a fit on
a man's skeleton) and the serpent example (a rigged, animated glTF).

In-game check, 2026-12-26: the generated grave ghoul imported by this code went onto the Lava Troll; a new enemy made
from the Lava Troll wearing it was summoned and killed the player with the troll's fire attacks.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import enemyedit_core as core  # noqa: E402
import enemyedit_import as imp  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402

DAT = default_vanilla_dat()
spec = importlib.util.spec_from_file_location("build_serpent", ROOT / "examples" / "serpent" / "build_serpent.py")
serpent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serpent)


def new_mod(d: Path) -> Path:
    mod = d / "mod"
    (mod / "files").mkdir(parents=True)
    (mod / "mod.json").write_text(json.dumps({"id": "t", "files": []}, indent=2))
    return mod


def listed_matches_disk(mod: Path) -> bool:
    listed = sorted(json.loads((mod / "mod.json").read_text())["files"])
    disk = sorted(p.relative_to(mod / "files").as_posix() for p in (mod / "files").rglob("*") if p.is_file())
    return listed == disk


def entries(lib):
    import re
    out = []
    for n in core.creature_cans(lib):
        m = re.search(rb"\n\t\tModel=([^\r\n]+)", lib.read(n))
        out.append({"rel": n, "model": m.group(1).decode().strip() if m else ""})
    return out


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class ImportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_gr2_fit import THUG_GR2, body, write_gltf
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        with zipfile.ZipFile(DAT) as z:
            verts, uvs, idx = body(z.read(THUG_GR2))
        cls.thug = d / "thug.gltf"                 # as glTF stores it: y up
        write_gltf(cls.thug, [(x, z, -y) for (x, y, z), _ in verts], uvs, idx)
        cls.serpent, _ = serpent.write(d / "serpent")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_plain_mesh_fits_and_registers(self):
        with tempfile.TemporaryDirectory() as t:
            mod = new_mod(Path(t))
            lib = Library(DAT, mod)
            plan = imp.analyse(lib, self.thug)
            self.assertEqual(plan.route, "fit", plan.report)
            self.assertIn("fits the skeleton of", plan.words())
            imp.build(plan, "Thug Again", mod, DAT, size=0.9)
            self.assertEqual(plan.new_ref, "Characters/Monsters/Imported/Thug Again")
            lib = Library(DAT, mod)
            self.assertIn(plan.new_ref, core.creature_models(lib))
            self.assertTrue(listed_matches_disk(mod))
            wear = imp.compatible(lib, plan.new_ref, entries(lib), plan.template)
            self.assertTrue(wear)
            c = core.Creature.from_library(lib, wear[0])
            self.assertEqual(c.model.lower(), plan.template.lower())     # those wearing the template come first
            with self.assertRaisesRegex(imp.ImportError_, "already a model"):
                imp.build(plan, "Thug Again", mod, DAT)

    def test_a_plain_mesh_can_be_built_on_a_shooter(self):
        """The archers are offered whatever the mesh's shape, each with a creature to copy that fights the player.
        In game 2026-12-27, the generated ghoul built on Thug03Bow and made from Theif3 Bow's kind shot the player
        with arrows; made from a sewer thief, it stood still."""
        with tempfile.TemporaryDirectory() as t:
            mod = new_mod(Path(t))
            lib = Library(DAT, mod)
            plan = imp.analyse(lib, self.thug)
            bow = "Characters/Monsters/Thugs/Thug03Bow"
            self.assertIn(bow, plan.templates)
            sh = plan.shooters[bow]
            self.assertEqual((sh.bone, sh.can.rsplit("/", 1)[1]), ("Bip01 R Hand", "Theif3 Bow.can"))
            self.assertFalse([s for s in plan.shooters.values() if "Sewer Theif" in s.can])
            self.assertFalse([m for m in plan.shooters if "Dragon" in m])          # not Biped: the fit can't
            self.assertIn("Characters/Monsters/Lava Troll", plan.shooters)        # throws from a foot, and is Biped
            imp.build(plan, "Thug Archer", mod, DAT, template=bow)
            lib = Library(DAT, mod)
            ents = entries(lib)
            wear = imp.compatible(lib, plan.new_ref, ents, bow, prefer=sh.can)
            self.assertEqual(wear[0], sh.can)
            c = core.Creature.from_library(lib, wear[0])
            self.assertEqual((c.missing_bones(plan.new_ref), c.missing_sequences(plan.new_ref)), ([], []))
            self.assertIn("Bip01 R Hand", c.bones_used())
            first = [r for r in wear if core.Creature.from_library(lib, r).model.lower() == bow.lower()]
            for group in (first, [r for r in wear if r not in first]):           # fighters lead in each group
                fights = [imp.fights_player(lib, r) for r in group]
                self.assertEqual(fights, sorted(fights, reverse=True), group)
            self.assertTrue(listed_matches_disk(mod))

    def test_a_rigged_model_is_built_as_it_is(self):
        with tempfile.TemporaryDirectory() as t:
            mod = new_mod(Path(t))
            lib = Library(DAT, mod)
            plan = imp.analyse(lib, self.serpent)
            self.assertEqual(plan.route, "rigged")
            self.assertIn("Characters/Monsters/Undead/Ghoul Male", plan.templates)
            for ref in plan.templates:               # one mesh each, every clip among the serpent's animations
                info = core.model_info(lib, ref)
                self.assertEqual(imp.mesh_count(lib, info), 1, ref)
                self.assertLessEqual({c.lower() for c in info.clip_names}, {a.lower() for a in serpent.CLIPS})
            imp.build(plan, "Serpent", mod, DAT, template="Characters/Monsters/Undead/Ghoul Male")
            lib = Library(DAT, mod)
            bones = core.model_bones(lib, core.model_info(lib, plan.new_ref))
            self.assertEqual(bones, set(serpent.NAMES))
            self.assertTrue(listed_matches_disk(mod))

    def texture_of(self, mod: Path, ref: str) -> bytes:
        """The decoded body texture of a built model, as RGBA."""
        import gr2_texture_writer as tw
        lib = Library(DAT, mod)
        info = core.model_info(lib, ref)
        import gr2_fit as fit
        raw = lib.read("Resources/" + info.mesh + ".MODEL.GR2")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.gr2"
            p.write_bytes(raw)
            return tw.read_back(p, fit.Template(raw).texture_index())[2]

    def test_texture_choices_on_a_rigged_model(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            mod = new_mod(t)
            png = self.serpent.with_name("serpent.png")
            g = json.loads(self.serpent.read_text())      # the same file with its texture embedded, as Blender writes
            g.update(images=[{"uri": "serpent.png"}], textures=[{"source": 0}])
            g["materials"][0]["pbrMetallicRoughness"] = {"baseColorTexture": {"index": 0}}
            own = self.serpent.with_name("serpent_textured.gltf")
            own.write_text(json.dumps(g))
            lib = Library(DAT, mod)
            plain, textured = imp.analyse(lib, self.serpent), imp.analyse(lib, own)
            self.assertIsNone(plain.texture)
            self.assertEqual(textured.texture, "png")
            GM = "Characters/Monsters/Undead/Ghoul Male"
            imp.build(textured, "Own Texture", mod, DAT, template=GM)                 # "model" is the default
            imp.build(textured, "Kept Texture", mod, DAT, template=GM, texture="template")
            imp.build(plain, "Chosen Texture", mod, DAT, template=GM, texture=png)
            ghoul = self.texture_of(mod, GM)
            mine = self.texture_of(mod, imp.ROOT + "/Own Texture")
            self.assertTrue(mine != ghoul)
            self.assertTrue(self.texture_of(mod, imp.ROOT + "/Kept Texture") == ghoul)
            self.assertTrue(self.texture_of(mod, imp.ROOT + "/Chosen Texture") == mine)
            with self.assertRaisesRegex(imp.ImportError_, "not a PNG"):
                imp.build(plain, "Bad Texture", mod, DAT, template=GM, texture=own)

    def test_a_fit_can_keep_the_template_texture(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            mod = new_mod(t)
            png = t / "red.png"
            import png_io
            png_io.write_rgb(png, 64, 64, bytes([200, 30, 30]) * 64 * 64)
            plan = imp.analyse(Library(DAT, mod), self.thug)
            imp.build(plan, "Red Thug", mod, DAT, texture=png)
            imp.build(plan, "Same Thug", mod, DAT, texture="template")
            tpl = self.texture_of(mod, plan.template)
            self.assertTrue(self.texture_of(mod, imp.ROOT + "/Same Thug") == tpl)
            red = self.texture_of(mod, imp.ROOT + "/Red Thug")
            self.assertTrue(red != tpl)
            self.assertGreater(red[0], 150)                 # the first pixel is red, near enough after encoding

    def test_refusals(self):
        lib = Library(DAT)
        with self.assertRaisesRegex(imp.ImportError_, "glb or .gltf"):
            imp.analyse(lib, Path("thing.obj"))
        with self.assertRaisesRegex(imp.ImportError_, "letters, numbers"):
            imp.new_ref_for("bad/name")


try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(DAT.is_file() and HAVE_QT, "needs data.dat.vanilla.bak and PySide6")
class WizardTest(unittest.TestCase):
    def test_wizard_builds_and_makes_an_enemy(self):
        import enemyedit
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            mod = new_mod(t)
            gl, _ = serpent.write(t / "src")
            win = enemyedit.EnemyWindow(DAT, mod)
            dlg = enemyedit.ImportWizard(win, DAT, mod, win.entries)
            dlg.file.setText(str(gl))
            dlg.name.setText("Wizard Serpent")

            def wait():
                while dlg.worker is not None and dlg.worker.isRunning():
                    app.processEvents()
                    dlg.worker.wait(50)
                app.processEvents()
            dlg._analyse()
            wait()
            self.assertEqual(dlg.pages.currentIndex(), 1, dlg.busy.text())
            self.assertIn("own skeleton", dlg.words.text())
            self.assertFalse(dlg.size.isEnabled())
            # the serpent file embeds no texture: keep the template's, or choose a PNG
            self.assertEqual([dlg.texture.itemData(i) for i in range(dlg.texture.count())], ["template", "png"])
            self.assertEqual(dlg._texture_choice(), "template")
            dlg.template.setCurrentIndex(dlg.template.findData("Characters/Monsters/Undead/Ghoul Male"))
            dlg._build()
            wait()
            self.assertEqual(dlg.pages.currentIndex(), 2)
            self.assertEqual(dlg.new_ref, "Characters/Monsters/Imported/Wizard Serpent")
            self.assertGreater(dlg.wearers.count(), 0)
            dlg._make()
            self.assertTrue(dlg.base_rel)
            win.set_mod(mod)
            self.assertIn(dlg.new_ref, win.models)
            base = core.Creature.from_library(win.lib, dlg.base_rel)
            new = base.clone("Wizard Serpent", "Wizard Serpent")
            new.set_model(dlg.new_ref)                # what import_model does after the wizard
            self.assertEqual(new.model, dlg.new_ref)
            self.assertEqual(new.problems(), [])
            win.close()


    def test_wizard_refuses_a_rig_lying_down(self):
        import enemyedit
        from unittest import mock
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            mod = new_mod(t)
            gl, _ = serpent.write(t / "src")
            g = json.loads(gl.read_text())
            for a in g["accessors"]:                 # as if exported with +Y Up ticked
                if a["type"] == "VEC3" and "min" in a:
                    lo, hi = a["min"], a["max"]
                    a["min"], a["max"] = [lo[0], lo[2], -hi[1]], [hi[0], hi[2], -lo[1]]
            gl.write_text(json.dumps(g))
            win = enemyedit.EnemyWindow(DAT, mod)
            dlg = enemyedit.ImportWizard(win, DAT, mod, win.entries)
            dlg.file.setText(str(gl))
            dlg.name.setText("Lying Serpent")
            shown = []
            with mock.patch.object(enemyedit.QMessageBox, "warning", lambda *a: shown.append(a[2])):
                for step in (dlg._analyse, dlg._build):
                    step()
                    while dlg.worker is not None and dlg.worker.isRunning():
                        app.processEvents()
                        dlg.worker.wait(50)
                    app.processEvents()
            self.assertTrue(any("lying down" in m for m in shown), shown)
            self.assertIsNone(dlg.new_ref)
            self.assertFalse((mod / "files" / "Cache").exists())     # nothing written
            win.close()


@unittest.skipUnless(DAT.is_file() and HAVE_QT, "needs data.dat.vanilla.bak and PySide6")
class KitDialogTest(unittest.TestCase):
    def test_sheet_then_kit(self):
        import blender_kit as kit
        import enemyedit
        from unittest import mock
        from PySide6.QtCore import QSettings
        app = QApplication.instance() or QApplication([])
        try:
            blender = kit.find_blender()
        except FileNotFoundError:
            blender = None
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            settings = QSettings(str(t / "s.ini"), QSettings.IniFormat)
            dlg = enemyedit.KitDialog(None, DAT, None, "Characters/Monsters/Undead/Ghoul Male", settings)

            def wait():
                while dlg.worker is not None and dlg.worker.isRunning():
                    app.processEvents()
                    dlg.worker.wait(50)
                app.processEvents()
            wait()
            self.assertIn("STRIKE at frame 4 (28%)", dlg.sheet.toPlainText())
            if blender is None:
                self.skipTest("no Blender to make the kit with")
            dlg.blender.setText(str(blender))
            out = t / "Ghoul kit.blend"
            with mock.patch.object(enemyedit.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), "")):
                dlg._make()
                wait()
            self.assertTrue(out.is_file())
            self.assertEqual(dlg.out, out)
            self.assertTrue(dlg.open_button.isVisibleTo(dlg))
            self.assertEqual(settings.value("blender"), str(blender))


@unittest.skipUnless(DAT.is_file() and HAVE_QT, "needs data.dat.vanilla.bak and PySide6")
class ArtStepTest(unittest.TestCase):
    """The wizard's last page runs the art check and says what stands out; these parts need no Blender."""

    REPORT = """# Art check: Test Snake

lineup.png, left to right: Test Snake, Ghoul Male, Wolf Gray.

## Outside the shipped range

- triangles: 2328, above 95% of shipped models (dense)
- on screen: light-dark spread: 0.09, below 95% of shipped models (murky)

## At the edge

6 measures sit in the outer 15% of shipped models on one side; 20% of shipped models have that many or more (median 3). Any one shipped model can be extreme.
"""

    def test_summary_and_verdict(self):
        import artcheck
        import enemyedit
        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "report.md").write_text(self.REPORT, encoding="utf-8")
            s = artcheck.summary(t)
            self.assertEqual((s["edges"], s["share"], s["median"]), (6, 0.2, 3))
            self.assertEqual(s["peers"], ["Ghoul Male", "Wolf Gray"])
            self.assertEqual(len(s["outside"]), 2)
            mod = new_mod(t / "m")
            win = enemyedit.EnemyWindow(DAT, mod)
            dlg = enemyedit.ImportWizard(win, DAT, mod, win.entries)
            dlg.new_ref = "Characters/Monsters/Imported/Test Snake"
            dlg._art_done(s)
            self.assertIn("murky", dlg.art_words.text())
            self.assertNotIn("out of place", dlg.art_words.text())          # 20% of shipped models have as many
            s["share"] = 0.04
            dlg._art_done(s)
            self.assertIn("It may look out of place", dlg.art_words.text())

            from unittest import mock
            with mock.patch.object(dlg, "_blender", lambda: None):
                dlg._art_check()
            self.assertIn("without Blender", dlg.art_words.text())
            self.assertIsNone(dlg.worker)                                      # nothing was started

            dlg.pages.setCurrentIndex(2)                                       # no creature can wear it
            dlg.wearers.clear()
            dlg._finished(s, lambda r: None)
            self.assertFalse(dlg.make_button.isEnabled())
            win.close()

@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class WindingTest(unittest.TestCase):
    """A model wound inside out draws dark and hollow in the game; every shipped body mesh has 98% or more of its
    triangles facing out. The first serpents had 0.7% and passed every check until the art check was run."""

    def serpent_wound(self, d: Path, turned: float) -> Path:
        """the serpent with `turned` of its triangles wound the other way"""
        from unittest import mock
        real = serpent.build_mesh

        def flipped(*a, **k):
            pos, nrm, uv, jo, we, idx = real(*a, **k)
            n = int(len(idx) // 3 * turned)
            for t in range(n):
                idx[3 * t + 1], idx[3 * t + 2] = idx[3 * t + 2], idx[3 * t + 1]
            return pos, nrm, uv, jo, we, idx
        with mock.patch.object(serpent, "build_mesh", flipped):
            return serpent.write(d)[0]

    def test_inside_out_is_refused_and_mixed_is_warned(self):
        import blender_kit as kit
        import gr2_fit as fit
        GM = "Characters/Monsters/Undead/Ghoul Male"
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            lib = Library(DAT)
            good = serpent.write(t / "good")[0]
            self.assertGreater(fit.facing(fit.read_mesh(good, "z")), 0.98)
            self.assertEqual(imp.analyse(lib, good).warning, "")
            self.assertEqual(kit.check(good, GM), [])

            out = self.serpent_wound(t / "out", 1.0)
            with self.assertRaisesRegex(imp.ImportError_, "inside out.*Recalculate Outside"):
                imp.analyse(lib, out)
            self.assertTrue(any(p.startswith("It is inside out") for p in kit.check(out, GM)))

            mixed = self.serpent_wound(t / "mixed", 0.2)
            plan = imp.analyse(lib, mixed)
            self.assertIn("faces point inward", plan.warning)
            self.assertIn("To fix first", plan.words())
            self.assertTrue(any(p.startswith("Part of it is turned") for p in kit.check(mixed, GM)))

    def test_without_normals_the_volume_decides(self):
        import gr2_fit as fit
        # a cube, wound counter-clockwise seen from outside, then reversed
        pos = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
        quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        idx = [i for a, b, c, d in quads for i in (a, b, c, a, c, d)]
        self.assertEqual(fit.facing({"pos": pos, "idx": idx, "nrm": None, "normals": False}), 1.0)
        rev = [i for t in range(0, len(idx), 3) for i in (idx[t], idx[t + 2], idx[t + 1])]
        self.assertEqual(fit.facing({"pos": pos, "idx": rev, "nrm": None, "normals": False}), 0.0)

@unittest.skipUnless(DAT.is_file() and HAVE_QT, "needs data.dat.vanilla.bak and PySide6")
class StrikeTimingTest(unittest.TestCase):
    """Strike timing on the Model card: only a model with animations of its own, and only the trigger moved."""

    def test_move_a_strike(self):
        import enemyedit
        app = QApplication.instance() or QApplication([])
        GM = "Characters/Monsters/Undead/Ghoul Male"
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            mod = new_mod(t)
            serpent_gltf, _ = serpent.write(t / "serpent")
            plan = imp.analyse(Library(DAT, mod), serpent_gltf)
            imp.build(plan, "Timed Serpent", mod, DAT, template=GM)
            lib = Library(DAT, mod)
            info = core.model_info(lib, plan.new_ref)
            self.assertTrue(core.owns_clips(lib, info))
            self.assertFalse(core.owns_clips(lib, core.model_info(lib, GM)))    # the shipped Ghoul's own clips
            strike = next(x for x in core.clip_triggers(lib, info) if x.clip_name == "Attack01" and x.label == "STRIKE")
            self.assertEqual((strike.percent, strike.interrupt), (28.0, 60.0))
            side = "Resources/" + strike.clip + ".ANIMATION.TXT"
            before = lib.read(side)

            dlg = enemyedit.StrikeDialog(None, lib, mod, info)
            row = next(r for r in dlg.rows if r[0].clip_name == "Attack01" and r[0].label == "STRIKE")
            self.assertEqual(row[2].text(), "frame 8 of 30")             # its own 1.0 s Attack01
            row[1].setValue(45)
            self.assertEqual(row[2].text(), "frame 14 of 30")
            self.assertEqual(row[3].text(), "")
            row[1].setValue(70)
            self.assertIn("after 60%", row[3].text())
            row[1].setValue(45)
            dlg.save()
            self.assertEqual(len(dlg.written), 1)                                # only the clip that changed

            after = Library(DAT, mod).read(side)
            self.assertEqual(after, before.replace(b"Trigger Time Percentage=28", b"Trigger Time Percentage=45"))
            self.assertEqual(after.count(b"\r\n"), before.count(b"\r\n"))
            moved = next(x for x in core.clip_triggers(Library(DAT, mod), info)
                         if x.clip_name == "Attack01" and x.label == "STRIKE")
            self.assertEqual(moved.percent, 45.0)

            with self.assertRaisesRegex(core.ItemError, "between 0% and 100%"):
                core.set_trigger_time(lib, mod, strike.clip, strike.index, 100)
            gm = core.model_info(lib, GM)
            with self.assertRaisesRegex(core.ItemError, "shipped animation"):
                core.set_trigger_time(lib, mod, gm.clips[0], 0, 40)

if __name__ == "__main__":
    unittest.main()
