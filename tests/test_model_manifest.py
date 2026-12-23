"""Tests for model_manifest.py: new .mdl16 model manifests cloned from shipped ones.

    python -m unittest tests.test_model_manifest -v

Needs the game's `data.dat.vanilla.bak`; the tests skip without it.

In-game check, 2026-12-22: a manifest cloned from the Bear Cub's as Characters/Monsters/Animals/BlueBear, naming a
subdivided blue bear at Models3D/Enemies/Animals/BlueBear/Bear, with the stock Bear Cub model left vanilla. A save
whose Fang read Model=Characters/Monsters/Animals/BlueBear showed the blue bear, walking on the Bear Cub's animations.
"""
from __future__ import annotations

import struct
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import model_manifest as mm  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402

DAT = default_vanilla_dat()


@unittest.skipUnless(DAT.is_file(), "needs data.dat.vanilla.bak")
class ManifestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(DAT) as z:
            cls.all = {n[len("Cache/Models/"):-len(".mdl16")]: z.read(n) for n in z.namelist()
                       if n.startswith("Cache/Models/Characters/")}

    def test_every_manifest_reads_and_clones_unchanged(self):
        with_model = 0
        for path, data in self.all.items():
            info = mm.describe(data)
            self.assertEqual(info["self"].lower(), mm.self_path_for(path).lower(), path)
            if info["model"]:
                with_model += 1
                self.assertEqual(mm.clone(data, path)[0], data, path)
        self.assertEqual(with_model, 190)

    def test_substitution_rebuilds_a_shipped_variant(self):
        """Wererat -> Wererat boss by strings and footprint alone; the boss's strings are longer, so this also shows
        that nothing in the file counts bytes across them."""
        a, b = self.all["Characters/Monsters/Wererat"], self.all["Characters/Monsters/Wererat boss"]
        ia, ib = mm.describe(a), mm.describe(b)
        extra = dict(zip(ia["sounds"], ib["sounds"]))
        extra.update(zip(ia["animations"], ib["animations"]))
        extra.update({"WereRat": "AlphaWereRat", "Werewolf": "Alpha Wererat"})
        out, _ = mm.clone(a, "Characters/Monsters/Wererat boss", ib["model"], extra=extra)
        at = mm.footprint(out)[0]
        buf = bytearray(out)
        for j, (x, y) in enumerate(mm.footprint(b)[1]):
            struct.pack_into("<2f", buf, at + 4 + 8 * j, x, y)
        diffs = [i for i in range(len(b)) if buf[i] != b[i]]
        self.assertEqual(len(buf), len(b))
        self.assertEqual(len(diffs), 1)          # one sound setting (-1 vs -3) before the Activate sound
        self.assertEqual(b[diffs[0] + 4:diffs[0] + 8], struct.pack("<I", len("Enemies/Wererat Boss Activate.ogg")))

    def test_clone_new_creature(self):
        bear = self.all["Characters/Monsters/Animals/Bear Cub"]
        out, log = mm.clone(bear, "Characters/Monsters/Animals/Blue Bear", "Models3D/Enemies/Animals/Blue Bear/Bear",
                            footprint_scale=1.5)
        info = mm.describe(out)
        self.assertEqual(info["model"], "Models3D/Enemies/Animals/Blue Bear/Bear")
        self.assertEqual(info["self"], "Models/Characters/Monsters/Animals/-Blue Bear")
        self.assertEqual(info["animations"], mm.describe(bear)["animations"])
        self.assertAlmostEqual(info["footprint"][0][0], 1.5 * mm.describe(bear)["footprint"][0][0], places=4)

    def test_body_slot_names_the_model_file(self):
        """The slot table names the model FILE, not the sidecar's Short Name: true of every shipped creature with a
        Body slot except the player's composite Human Male."""
        n = 0
        for path, data in self.all.items():
            info = mm.describe(data)
            body = [v for s, v, _ in mm.slots(data) if s == "Body" and v]
            if not info["model"] or not body or path.endswith("/Human Male"):
                continue
            n += 1
            self.assertEqual(body[0].lower(), info["model"].rsplit("/", 1)[1].lower(), path)
        self.assertEqual(n, 188)

    def test_renamed_model_renames_its_slots(self):
        """A slot left naming the old file spawned an invisible creature that never moved (2026-12-22)."""
        out, log = mm.clone(self.all["Characters/Monsters/Thugs/Thug Boss"], "Characters/Monsters/Undead/Grave Ghoul",
                            "Models3D/Fixt Tests/Grave Ghoul/Ghoul")
        self.assertEqual([v for s, v, _ in mm.slots(out) if v], ["Ghoul"])
        self.assertIn("Body: Thug Boss -> Ghoul", log)
        shifter = self.all["Characters/Monsters/Demon Shapeshifter"]   # slot "Shapeshifter", file "ShapeShifter"
        out, _ = mm.clone(shifter, "Characters/Monsters/Mimic", "Models3D/X/Mimic")
        self.assertEqual([v for s, v, _ in mm.slots(out) if v], ["Mimic"])
        dwarf = self.all["Characters/Dwarf"]          # its file is "Idle", also a sequence name, and it has no slot
        out, _ = mm.clone(dwarf, "Characters/Dwarf 2", "Models3D/X/Dwarf2")
        self.assertEqual(out.count(mm._s("Idle")), dwarf.count(mm._s("Idle")))

    def test_missing_string_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            mm.clone(self.all["Characters/Monsters/Animals/Bear Cub"], "Characters/X", extra={"No Such": "Thing"})


if __name__ == "__main__":
    unittest.main()
