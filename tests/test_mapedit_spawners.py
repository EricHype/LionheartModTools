"""Spawners in the map editor: read, edit and create them (mapedit_spawners.py, mapedit_spawner_ui.py).

Needs the game's data.dat.vanilla.bak; the dialog and window tests also need PySide6. Writes only to temporary
folders.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402
from mapedit_core import MapDocument  # noqa: E402
import mapedit_spawners as ms  # noqa: E402

DAT = default_vanilla_dat()
CROSSROADS = "Levels/Wilderness Maps/Crossroads.zax"
try:
    from PySide6.QtWidgets import QApplication, QDialog
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(DAT.is_file(), "needs the vanilla archive")
class SpawnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = Library(DAT, None)
        cls.tmp = Path(tempfile.mkdtemp())
        cls.raw = cls.lib.read(CROSSROADS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def doc(self):
        p = self.tmp / "Crossroads.zax"
        p.write_bytes(self.raw)
        return MapDocument(p)

    def wasp(self, doc):
        return next(e for e in doc.entities() if e.name == "Wasp Generator")

    def test_reads_the_wasp_tiers(self):
        sp = ms.read(self.wasp(self.doc()).node)
        self.assertEqual([(t.strength, t.qmin, t.qmax) for t in sp.tiers], [(2, 1, 1), (10, 2, 3), (25, 3, 4)])
        self.assertEqual(sp.tiers[1].creatures, [("Monster Cans/Animals/Wasp Tough", 1)])
        self.assertEqual(sp.radius, 220)
        self.assertIn("Up to strength 10: 2-3 of Wasp Tough", ms.summary(sp))

    def test_read_and_write_leave_the_map_byte_identical(self):
        doc = self.doc()
        for e in doc.entities():
            if ms.is_spawner(e.node):
                ms.write(e.node, ms.read(e.node))
        self.assertEqual(doc.to_bytes(), self.raw)

    def test_an_edit_changes_only_the_tiers_and_spread(self):
        doc = self.doc()
        e = self.wasp(doc)
        after = e.node.get("Activity").items()[0].get("After Action").to_text()
        sp = ms.read(e.node)
        sp.tiers[0].creatures = [("Monster Cans/Undead/Ghoul Male", 2), ("Monster Cans/Animals/Wasp", 1)]
        sp.tiers[2].qmax = 6
        sp.radius = 300
        ms.write(e.node, sp)
        again = ms.read(e.node)
        self.assertEqual(again.tiers[0].creatures, sp.tiers[0].creatures)
        self.assertEqual(again.tiers[2].qmax, 6)
        self.assertEqual(again.radius, 300)
        self.assertEqual(e.node.get("Activity").items()[0].get("After Action").to_text(), after)  # its script stays
        self.assertEqual(MapDocument(self._save(doc)).to_bytes(), doc.to_bytes())                 # and it reparses

    def _save(self, doc):
        p = self.tmp / "edited.zax"
        p.write_bytes(doc.to_bytes())
        return p

    def test_a_new_spawner_reads_back_in_the_shipped_field_order(self):
        doc = self.doc()
        sp = ms.Spawner([ms.Tier(60, 1, 2, [("Monster Cans/Undead/Ghoul Male", 1)])])
        node = ms.new_spawner(sp, 1000, 800)
        doc.add_entity_copy(node, 1000, 800)
        reparsed = MapDocument(self._save(doc))
        e = next(e for e in reparsed.entities() if e.name == "Ghoul Male Generator")
        self.assertEqual(e.model, ms.SPAWNER_MODEL)
        self.assertEqual(ms.read(e.node), sp)
        shipped = ms.generator(self.wasp(reparsed).node)
        self.assertEqual([k for k, _ in ms.generator(e.node).fields], [k for k, _ in shipped.fields])
        self.assertEqual(ms.generator(e.node).get("New Name"), "Ghoul Male")   # the creatures it makes have a Name
        self.assertEqual(e.node.get("Visible"), "0")

    def test_problems_and_missing_creatures(self):
        self.assertEqual(ms.problems(ms.Spawner([ms.Tier(60, 1, 1, [("Monster Cans/Animals/Wasp", 1)])])), [])
        self.assertTrue(ms.problems(ms.Spawner([])))
        self.assertTrue(ms.problems(ms.Spawner([ms.Tier(60, 3, 1, [("x", 1)])])))
        self.assertTrue(ms.problems(ms.Spawner([ms.Tier(60, 1, 1, [])])))
        known = ms.known_refs(self.lib)
        doc = self.doc()
        self.assertEqual(ms.missing_creatures([e.node for e in doc.entities()], known), [])
        e = self.wasp(doc)
        sp = ms.read(e.node)
        sp.tiers[0].creatures = [("Monster Cans/Undead/No Such Thing", 1)]
        ms.write(e.node, sp)
        self.assertEqual([r for _, r in ms.missing_creatures([e.node], known)], ["Monster Cans/Undead/No Such Thing"])

    def test_the_creature_list_puts_the_mods_own_first(self):
        mod = self.tmp / "mod"
        can = mod / "files" / "Resources" / "Monster Cans" / "Undead" / "Zz New Thing.can"
        can.parent.mkdir(parents=True)
        can.write_bytes(self.lib.read("Resources/Monster Cans/Undead/Ghoul Male.can"))
        (mod / "mod.json").write_text("{}")
        refs = ms.creature_refs(Library(DAT, mod))
        self.assertEqual(next(iter(refs)), "Monster Cans/Undead/Zz New Thing")
        self.assertTrue(refs["Monster Cans/Undead/Zz New Thing"])
        self.assertFalse(refs["Monster Cans/Undead/Ghoul Male"])


@unittest.skipUnless(HAVE_QT and DAT.is_file(), "needs PySide6 and the vanilla archive")
class SpawnerDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.creatures = ms.creature_refs(Library(DAT, None))

    def test_the_dialog_edits_tiers_and_creatures(self):
        from mapedit_spawner_ui import SpawnerDialog
        sp = ms.Spawner([ms.Tier(60, 1, 1, [("Monster Cans/Animals/Wasp", 1)])])
        dlg = SpawnerDialog(None, sp, self.creatures)
        dlg.tiers.cellWidget(0, 2).setValue(3)
        dlg.add_creature()
        dlg.things.cellWidget(1, 0).setCurrentIndex(dlg.things.cellWidget(1, 0).findData("Monster Cans/Undead/Ghoul Male"))
        dlg.things.cellWidget(1, 1).setValue(4)
        dlg.add_tier()
        out = dlg.result_spawner()
        self.assertEqual(len(out.tiers), 2)
        self.assertEqual(out.tiers[0].qmax, 3)
        self.assertEqual(out.tiers[0].creatures,
                         [("Monster Cans/Animals/Wasp", 1), ("Monster Cans/Undead/Ghoul Male", 4)])
        self.assertEqual(out.tiers[1].strength, 70)
        self.assertEqual(sp.tiers[0].qmax, 1)                                  # the original is left alone
        dlg.remove_tier()
        self.assertEqual(len(dlg.result_spawner().tiers), 1)

    def test_a_reference_outside_the_list_is_kept(self):
        from mapedit_spawner_ui import SpawnerDialog
        ref = "Levels/1 Barcelona/Character Templates/Gate District/Gate Guard"
        dlg = SpawnerDialog(None, ms.Spawner([ms.Tier(3, 1, 1, [(ref, 1)])]), self.creatures)
        self.assertEqual(dlg.result_spawner().tiers[0].creatures, [(ref, 1)])


@unittest.skipUnless(HAVE_QT and DAT.is_file(), "needs PySide6 and the vanilla archive")
class MapWindowSpawnerTest(unittest.TestCase):
    """The map editor places a spawner for a mod's own creature, edits it, undoes the edit, and saves a map that
    reads back."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_place_edit_undo_save(self):
        import mapedit
        lib = Library(DAT, None)
        tmp = Path(tempfile.mkdtemp())
        try:
            files = tmp / "mods" / "my-mod" / "files"
            (tmp / "mods" / "my-mod" / "mod.json").parent.mkdir(parents=True)
            (tmp / "mods" / "my-mod" / "mod.json").write_text("{}")
            can = files / "Resources" / "Monster Cans" / "Undead" / "Zz New Thing.can"
            can.parent.mkdir(parents=True)
            can.write_bytes(lib.read("Resources/Monster Cans/Undead/Ghoul Male.can"))
            zax = files / "Levels" / "Wilderness Maps" / "Crossroads.zax"
            zax.parent.mkdir(parents=True)
            zax.write_bytes(lib.read(CROSSROADS))
            w = mapedit.MainWindow(zax, DAT.parent / "data")
            w._creature_library = Library(DAT, tmp / "mods" / "my-mod")

            class Accept:                      # stands in for the dialog: OK with the creature list's first entry
                def __init__(self, parent, sp, creatures, title=""):
                    self.sp, self.first = sp, next(iter(creatures))

                def exec(self):
                    return QDialog.Accepted

                def result_spawner(self):
                    self.sp.tiers[0].creatures = [(self.first, 1)]
                    self.sp.tiers[0].qmax = 2
                    return self.sp
            mapedit.SpawnerDialog = Accept
            before = len(w.doc.entities())
            w.add_spawner()
            self.assertEqual(len(w.doc.entities()), before + 1)
            e = next(x for x in w.doc.entities() if x.name == "Zz New Thing Generator")
            w.show_entity_properties(e)       # selected when its marker draws; this test has no sprites to draw
            self.assertEqual(ms.read(e.node).tiers[0].creatures, [("Monster Cans/Undead/Zz New Thing", 1)])
            self.assertIn("Spawns:", w.prop_spawner.text())
            w.run_validate()
            self.assertFalse([i for i in w.issues if "no mod or game file" in i.message])

            sp = ms.read(e.node)
            sp.tiers[0].creatures = [("Monster Cans/Undead/Missing", 1)]
            w.undo_stack.push(mapedit.EditSpawnerCommand(w, e, ms.read(e.node), sp))
            w.run_validate()
            self.assertTrue([i for i in w.issues if "Missing" in i.message and "crashes" in i.message])
            w.undo_stack.undo()
            self.assertEqual(ms.read(e.node).tiers[0].creatures, [("Monster Cans/Undead/Zz New Thing", 1)])

            (tmp / "mods" / "my-mod" / "mod.json").write_text('{\n  "id": "my-mod",\n  "files": [\n    '
                                                              '"Resources/Monster Cans/Undead/Zz New Thing.can"\n  ]\n}\n')
            w.save()                           # saving a map copied into a mod lists it, or install refuses the mod
            import json
            listed = json.loads((tmp / "mods" / "my-mod" / "mod.json").read_text())["files"]
            self.assertIn("Levels/Wilderness Maps/Crossroads.zax", listed)
            self.assertFalse(w.register_in_mod())                                      # once only
            again = MapDocument(zax)
            self.assertTrue([x for x in again.entities() if x.name == "Zz New Thing Generator"])
            w.doc.dirty = False
            w.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
