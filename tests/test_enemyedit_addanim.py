"""Tests for adding an animation to a model (enemyedit_addanim.py) and the Model card's "Add an animation...".

    python -m unittest tests.test_enemyedit_addanim -v

Needs the game's `data.dat.vanilla.bak`; the window test also needs PySide6. The animation added is the wolf's own
bite exported to glTF and renamed Attack02. Writes only to temporary folders.

In game 2026-12-27: a wolf given an Attack02 this way (its bite with a full turn added, clucking) spun and clucked on
some bites and bit normally on others, from the one `Attack` its can calls; the user watched it.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import enemyedit_addanim as aa  # noqa: E402
import enemyedit_core as core  # noqa: E402
import enemyedit_modelsound as ms  # noqa: E402
import model_manifest as mm  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402
from itemedit_core import ItemError  # noqa: E402

DAT = default_vanilla_dat()
WOLF_MODEL = "Characters/Monsters/Wolf Gray"
WOLF = "Resources/Monster Cans/Animals/Wolf Gray.can"
BASE = "Resources/Models3D/Enemies/Wolves/"


def bite_gltf(d: Path, name="Attack02") -> Path:
    import gr2_to_gltf as g2g
    with zipfile.ZipFile(DAT) as z:
        (d / "w.MODEL.GR2").write_bytes(z.read(BASE + "Gray Wolf/GrayWolf.MODEL.GR2"))
        (d / "Attack01.ANIMATION.GR2").write_bytes(z.read(BASE + "Shared Animations/2/Attack01.ANIMATION.GR2"))
    out = d / "wolf.gltf"
    g2g.export_model(str(d / "w.MODEL.GR2"), str(out), [str(d / "Attack01.ANIMATION.GR2")])
    g = json.loads(out.read_text())
    g["animations"][0]["name"] = name
    out.write_text(json.dumps(g))
    return out


def new_mod(d: Path) -> Path:
    mod = d / "mod"
    (mod / "files").mkdir(parents=True)
    (mod / "mod.json").write_text(json.dumps({"id": "m", "files": []}, indent=2))
    return mod


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class AddAnimationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.gltf = bite_gltf(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.mt = tempfile.TemporaryDirectory()
        self.mod = new_mod(Path(self.mt.name))
        self.lib = Library(DAT, self.mod)

    def tearDown(self):
        self.mt.cleanup()

    def test_every_shipped_clip_list_is_found(self):
        """All 190 shipped models with animations list them as one run behind a count."""
        n = 0
        for ref in core.creature_models(self.lib):
            info = core.model_info(self.lib, ref)
            if not info.clips:
                continue
            data = self.lib.read(ms.manifest_rel(ref))
            count_at, end = aa._clip_run(data, info.clips)
            self.assertEqual(struct.unpack_from("<I", data, count_at)[0], len(info.clips), ref)
            n += 1
        self.assertEqual(n, 190)

    def test_names(self):
        names = aa.clip_names(self.lib, WOLF_MODEL)
        self.assertEqual(aa.similar_clip(names, "Attack02"), "Attack01")
        self.assertEqual(aa.similar_clip(names, "Cast"), "Idle")
        self.assertEqual(aa.joins(names, "Attack02"), ["Attack"])
        self.assertEqual(aa.joins(names, "Cast"), [])
        self.assertEqual(aa.joins(names, "Cast02"), [])

    def test_refused_on_a_shipped_model(self):
        with self.assertRaisesRegex(ItemError, "Give it its own animations first"):
            aa.add_animation(self.lib, self.mod, WOLF_MODEL, "Attack02", self.gltf)

    def test_add_an_attack(self):
        _, ref = ms.own_animations(self.lib, self.mod, WOLF_MODEL, "Two Bites")
        before = self.lib.read(ms.manifest_rel(ref))
        aa.add_animation(self.lib, self.mod, ref, "Attack02", self.gltf)
        info = core.model_info(self.lib, ref)
        self.assertEqual(info.clip_names[-1], "Attack02")
        self.assertEqual(len(info.clips), 12)
        self.assertTrue(ms.owns_model(self.lib, ref))
        after = self.lib.read(ms.manifest_rel(ref))
        self.assertEqual(len(mm.strings(after)), len(mm.strings(before)) + 1)
        self.assertEqual(mm.describe(after)["plugins"], mm.describe(before)["plugins"])
        self.assertEqual(mm.describe(after)["footprint"], mm.describe(before)["footprint"])
        side = self.lib.read("Resources/Models3D/Own/Two Bites/Attack02.ANIMATION.TXT").decode("latin-1")
        self.assertIn("\tShort Name=Attack02\r\n", side)
        trig = [(t.clip_name, t.label, t.percent) for t in core.clip_triggers(self.lib, info)]
        self.assertEqual([x[1:] for x in trig if x[0] == "Attack02"], [x[1:] for x in trig if x[0] == "Attack01"])
        c = core.Creature.from_library(self.lib, WOLF)
        self.assertEqual(c.missing_sequences(ref), [])          # its "Attack" finds Attack01 and Attack02
        listed = sorted(json.loads((self.mod / "mod.json").read_text())["files"])
        disk = sorted(p.relative_to(self.mod / "files").as_posix() for p in (self.mod / "files").rglob("*")
                      if p.is_file())
        self.assertEqual(listed, disk)
        # and it reads back as a clip of the length the glTF gave
        self.assertAlmostEqual(core.clip_seconds(self.lib, info.clips[-1]),
                               core.clip_seconds(self.lib, info.clips[0]), places=3)
        with self.assertRaisesRegex(ItemError, "already has an animation called Attack02"):
            aa.add_animation(self.lib, self.mod, ref, "attack02", self.gltf)
        with self.assertRaisesRegex(ItemError, "letters and numbers"):
            aa.add_animation(self.lib, self.mod, ref, "2nd bite", self.gltf)
        with self.assertRaisesRegex(ItemError, "no animation called Nope"):
            aa.add_animation(self.lib, self.mod, ref, "Attack03", self.gltf, animation="Nope")
        aa.add_animation(self.lib, self.mod, ref, "Attack03", self.gltf, like="Howl")   # a second add works too
        self.assertEqual(core.model_info(self.lib, ref).clip_names[-2:], ["Attack02", "Attack03"])
        self.assertIn("\tShort Name=Attack03\r\n",
                      self.lib.read("Resources/Models3D/Own/Two Bites/Attack03.ANIMATION.TXT").decode("latin-1"))


try:
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT and DAT.is_file(), "needs PySide6 and the vanilla archive")
class AddAnimationWindowTest(unittest.TestCase):
    def test_add_from_the_model_card(self):
        app = QApplication.instance() or QApplication([])  # noqa: F841
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            QSettings.setDefaultFormat(QSettings.IniFormat)
            QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(t))
            os.environ["LOCALAPPDATA"] = str(t)
            import enemyedit
            import itemedit_core as icore
            mod = icore.create_mod(t, "Anim Test")
            gltf = bite_gltf(t)
            saved = QInputDialog.getText, QMessageBox.question, QMessageBox.warning
            warned = []
            QInputDialog.getText = staticmethod(lambda *a, **k: ("Two Bites", True))
            QMessageBox.question = staticmethod(
                lambda *a, **k: QMessageBox.Save if "puts your version" in str(a[2]) else QMessageBox.Yes)
            QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[2]))
            try:
                w = enemyedit.EnemyWindow(DAT, mod)
                w.open_rel(WOLF)
                add = next(b for b in w.cards_area.widget().findChildren(QPushButton)
                           if b.text() == "Add an animation...")
                self.assertFalse(add.isEnabled())
                w.own_model_sounds()
                add = next(b for b in w.cards_area.widget().findChildren(QPushButton)
                           if b.text() == "Add an animation...")
                self.assertTrue(add.isEnabled())
                dlg = enemyedit.AddAnimationDialog(w, w.lib, w.mod, w.creature.model)
                dlg.set_file(gltf)
                self.assertEqual((dlg.anim.currentText(), dlg.name.text(), dlg.like.currentText()),
                                 ("Attack02", "Attack02", "Attack01"))
                self.assertIn("Creatures that call Attack will play it too", dlg.words.text())
                dlg._add()
                self.assertEqual(warned, [])
                self.assertEqual(len(dlg.written), 3)
                self.assertIn("Attack02", core.model_info(w.lib, w.creature.model).clip_names)
                w.creature = None
                w.close()
            finally:
                QInputDialog.getText, QMessageBox.question, QMessageBox.warning = saved


if __name__ == "__main__":
    unittest.main()
