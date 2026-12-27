"""Tests for a model's own sounds (enemyedit_modelsound.py) and the Sounds card's "From its model" rows.

    python -m unittest tests.test_enemyedit_modelsound -v

Needs the game's `data.dat.vanilla.bak`; the window test also needs PySide6. Writes only to temporary folders.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import enemyedit_core as core  # noqa: E402
import enemyedit_modelsound as ms  # noqa: E402
import model_manifest as mm  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402
from itemedit_core import ItemError  # noqa: E402

DAT = default_vanilla_dat()
WOLF_MODEL = "Characters/Monsters/Wolf Gray"
WOLF = "Resources/Monster Cans/Animals/Wolf Gray.can"
CLUCK = "Enemies/Animals/Beatrice Chicken Cluck 20.ogg"
SCREAM = "Enemies/People/Named Characters/ISABELLA_death_1.ogg"


def new_mod(d: Path) -> Path:
    mod = d / "mod"
    (mod / "files").mkdir(parents=True)
    (mod / "mod.json").write_text(json.dumps({"id": "m", "files": []}, indent=2))
    return mod


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class ModelSoundTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mod = new_mod(Path(self.tmp.name))
        self.lib = Library(DAT, self.mod)

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_wolf_models_sounds(self):
        """What the first listen heard (2026-12-27): the bite, fidgets, howl and death are all the model's."""
        got = [(s.when, s.file.rsplit("/", 1)[1], s.choices) for s in ms.model_sounds(self.lib, WOLF_MODEL)]
        self.assertEqual(got, [
            ("Attack01", "Wolf Attack.ogg", 3), ("Attack01", "Wolf Attack2.ogg", 3), ("Attack01", "Wolf Attack3.ogg", 3),
            ("Fidget01", "wolf_fid1.ogg", 1), ("Fidget02", "wolf_fid2.ogg", 1), ("Fidget03", "wolf_fid3.ogg", 1),
            ("Howl", "wolf_howl.ogg", 1), ("When it dies", "Wolf Death.ogg", 1), ("Activate", "wolf_activate.ogg", 1)])
        self.assertEqual(ms.model_sounds(self.lib, WOLF_MODEL)[0].words(), "Attack01 at 1%, one of 3")
        self.assertFalse(ms.owns_model(self.lib, WOLF_MODEL))

    def test_every_shipped_model_reads(self):
        n, with_sounds = 0, 0
        for ref in core.creature_models(self.lib):
            n += 1
            ss = ms.model_sounds(self.lib, ref)
            with_sounds += bool(ss)
            for s in ss:
                self.assertTrue(self.lib.exists("Sounds/" + s.file) or s.file.lower().endswith(".wav"), (ref, s.file))
        self.assertEqual((n, with_sounds), (211, 187))

    def test_a_shipped_model_is_refused_until_it_has_its_own(self):
        bite = ms.model_sounds(self.lib, WOLF_MODEL)[0]
        with self.assertRaisesRegex(ItemError, "shipped animation"):
            ms.set_model_sound(self.lib, self.mod, bite, CLUCK)
        death = next(s for s in ms.model_sounds(self.lib, WOLF_MODEL) if s.when == "When it dies")
        with self.assertRaisesRegex(ItemError, "shipped model"):
            ms.set_model_sound(self.lib, self.mod, death, SCREAM, WOLF_MODEL)
        self.assertEqual(json.loads((self.mod / "mod.json").read_text())["files"], [])

    def test_own_animations_then_change(self):
        written, ref = ms.own_animations(self.lib, self.mod, WOLF_MODEL, "Sound Wolf")
        self.assertEqual(ref, "Characters/Monsters/Own/Sound Wolf")
        self.assertTrue(ms.owns_model(self.lib, ref))
        a, b = (mm.describe(self.lib.read(ms.manifest_rel(r))) for r in (WOLF_MODEL, ref))
        self.assertEqual((b["model"], len(b["animations"])), (a["model"], len(a["animations"])))
        self.assertTrue(all(x.startswith("Models3D/Own/Sound Wolf/") for x in b["animations"]))
        self.assertEqual(b["self"], "Models/Characters/Monsters/Own/-Sound Wolf")
        old, new = core.model_info(self.lib, WOLF_MODEL), core.model_info(self.lib, ref)
        for x, y in zip(old.clips, new.clips):                  # clips copied byte for byte
            self.assertEqual(self.lib.read(f"Resources/{x}.ANIMATION.GR2"), self.lib.read(f"Resources/{y}.ANIMATION.GR2"))
        listed = sorted(json.loads((self.mod / "mod.json").read_text())["files"])
        disk = sorted(p.relative_to(self.mod / "files").as_posix() for p in (self.mod / "files").rglob("*") if p.is_file())
        self.assertEqual(listed, disk)
        self.assertEqual(len(written), len(disk))

        snds = ms.model_sounds(self.lib, ref)
        ms.set_model_sound(self.lib, self.mod, snds[1], CLUCK)                       # the second bite of three
        ms.set_model_sound(self.lib, self.mod, next(s for s in snds if s.when == "When it dies"), SCREAM, ref)
        after = ms.model_sounds(self.lib, ref)
        self.assertEqual([s.file for s in after if s.when == "Attack01"],
                         ["Enemies/Animals/Wolf Attack.ogg", CLUCK, "Enemies/Animals/Wolf Attack3.ogg"])
        self.assertEqual([s.file for s in after if s.when == "When it dies"], [SCREAM])
        side = self.lib.read("Resources/Models3D/Own/Sound Wolf/Attack01.ANIMATION.TXT")
        self.assertEqual(side.count(b"\n"), side.count(b"\r\n"))                    # line endings kept
        man = self.lib.read(ms.manifest_rel(ref))
        self.assertEqual(len(mm.strings(man)), len(mm.strings(self.lib.read(ms.manifest_rel(WOLF_MODEL)))))
        self.assertEqual(mm.describe(man)["plugins"], a["plugins"])
        with self.assertRaisesRegex(ItemError, "changed since"):                     # a stale row is refused
            ms.set_model_sound(self.lib, self.mod, snds[1], "Enemies/Animals/Wolf Pain.ogg")
        with self.assertRaisesRegex(ItemError, "no sound file"):
            ms.set_model_sound(self.lib, self.mod, after[0], "Nope/none.ogg")
        with self.assertRaisesRegex(ItemError, "already has its own"):
            ms.own_animations(self.lib, self.mod, ref, "Again")
        with self.assertRaisesRegex(ItemError, "already a model called"):
            ms.own_animations(self.lib, self.mod, "Characters/Monsters/Wolf Black", "Sound Wolf")

    def test_a_fitted_model_keeps_its_path(self):
        """A model in the mod that still moves with shipped clips (as a fitted import does) gets the clips copied
        and its own manifest rewritten in place."""
        ref = "Characters/Monsters/Imported/Fitted Wolf"
        data, _ = mm.clone(self.lib.read(ms.manifest_rel(WOLF_MODEL)), ref)
        p = self.mod / "files" / ms.manifest_rel(ref)
        p.parent.mkdir(parents=True)
        p.write_bytes(data)
        self.lib = Library(DAT, self.mod)
        self.assertFalse(ms.owns_model(self.lib, ref))
        _, got = ms.own_animations(self.lib, self.mod, ref, "Fitted Wolf")
        self.assertEqual(got, ref)
        self.assertTrue(ms.owns_model(self.lib, ref))


try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT and DAT.is_file(), "needs PySide6 and the vanilla archive")
class ModelSoundWindowTest(unittest.TestCase):
    def test_give_it_its_own_then_change(self):
        app = QApplication.instance() or QApplication([])  # noqa: F841
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            QSettings.setDefaultFormat(QSettings.IniFormat)
            QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(t))
            os.environ["LOCALAPPDATA"] = str(t)
            import enemyedit
            import itemedit_core as icore
            mod = icore.create_mod(t, "Model Sound Test")
            saved = QInputDialog.getText, QMessageBox.question, QMessageBox.warning
            warned = []
            QInputDialog.getText = staticmethod(lambda *a, **k: ("Sound Wolf", True))
            QMessageBox.question = staticmethod(
                lambda *a, **k: QMessageBox.Save if "puts your version" in str(a[2]) else QMessageBox.Yes)
            QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
            try:
                w = enemyedit.EnemyWindow(DAT, mod)
                w.play_sound = lambda f: None
                w.open_rel(WOLF)
                labels = [b.text() for b in w.cards_area.widget().findChildren(QPushButton)]
                self.assertIn("Give it its own animations...", labels)
                w.own_model_sounds()
                self.assertEqual(warned, [])
                self.assertEqual(w.creature.model, "Characters/Monsters/Own/Sound Wolf")
                labels = [b.text() for b in w.cards_area.widget().findChildren(QPushButton)]
                self.assertNotIn("Give it its own animations...", labels)
                bite = enemyedit.modelsound.model_sounds(w.lib, w.creature.model)[0]
                w._pick_sound_file = lambda title: CLUCK
                w.change_model_sound(bite)
                self.assertEqual(warned, [])
                self.assertEqual(enemyedit.modelsound.model_sounds(w.lib, w.creature.model)[0].file, CLUCK)
                self.assertNotEqual(bite.file, CLUCK)
                self.assertTrue(w.save())
                files = json.loads((mod / "mod.json").read_text())["files"]
                self.assertIn(WOLF, files)
                self.assertIn("Cache/Models/Characters/Monsters/Own/Sound Wolf.mdl16", files)
                self.assertEqual(core.Creature.from_library(Library(DAT, mod), WOLF).model,
                                 "Characters/Monsters/Own/Sound Wolf")
                w.creature = None
                w.close()
            finally:
                QInputDialog.getText, QMessageBox.question, QMessageBox.warning = saved


if __name__ == "__main__":
    unittest.main()
