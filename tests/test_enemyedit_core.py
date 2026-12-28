"""Tests for the enemy editor's headless core.

    python -m unittest tests.test_enemyedit_core -v

Needs the game's `data.dat.vanilla.bak`; skips without it. Writes only to temporary mods.
"""
from __future__ import annotations

import difflib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import enemyedit_core as e  # noqa: E402
import itemedit_core as ic  # noqa: E402
from canedit_core import default_vanilla_dat  # noqa: E402
from icontool import Library  # noqa: E402

DAT = default_vanilla_dat()
WOLF = "Resources/Monster Cans/Animals/Wolf Gray.can"
HORSE_MODEL = "Characters/Monsters/Animals/Horse"
BEAR_MODEL = "Characters/Monsters/Animals/Bear"
HP = "Derived Character Attributes/(HP) Hit Points"
POISON = "Derived Character Attributes/Damage Related/Poison Damage Resistance"


def changed(a: bytes, b: bytes) -> list[str]:
    return [l.replace("\t", "") for l in difflib.unified_diff(
        a.decode("latin-1").split("\r\n"), b.decode("latin-1").split("\r\n"),
        lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("---", "+++")]


@unittest.skipUnless(DAT.is_file(), "needs the vanilla game archive")
class EnemyCoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lib = Library(DAT)

    def wolf(self):
        return e.Creature.from_library(self.lib, WOLF)

    def test_every_creature_round_trips(self):
        problems = {}
        for n in e.creature_cans(self.lib):
            c = e.Creature.from_library(self.lib, n)
            self.assertEqual(c.can.to_bytes(), self.lib.read(n), n)
            if c.race is not None:
                self.assertEqual(c.race.to_bytes(), self.lib.read(c.race.rel), c.race.rel)
            self.assertFalse(c.dirty, n)
            for w in c.weapons():
                ic.damage_lines(w), ic.on_hits(w)
            if c.problems():
                problems[n.rsplit("/", 1)[-1]] = c.problems()
        # the known cases only: the Horse's missing Attack, and monsters on a player race
        self.assertEqual(problems.pop("Horse.can"), ["Its model has no animation for: Attack."])
        # and three whose hit reaction plays "hit" on a model whose clip is GetHit (two of them Simon's test cans)
        for name in ("Mongol Bounty Hunter Attacker.can", "Simon Bow Fire Test.can", "Simon Spell Cast Test.can"):
            self.assertIn("Its model has no animation for: hit.", problems.get(name, []), name)
            problems[name].remove("Its model has no animation for: hit.")
            if not problems[name]:
                del problems[name]
        for name, ps in problems.items():
            self.assertTrue(all("sets no" in p for p in ps), (name, ps))
        self.assertLessEqual(len(problems), 6)

    def test_what_it_fights(self):
        """The sewer thieves target only Scripted Custom 2: a copy summoned in Barcelona stood still (2026-12-27).
        The Basics card says so, as it says a summoned skeleton fights for the player."""
        can = lambda n: e.Creature.from_library(self.lib, f"Resources/Monster Cans/{n}.can")
        self.assertEqual(self.wolf().targets, ["Player", "Player Friend"])
        self.assertEqual(self.wolf().targets_words(), "The player and their companions.")
        thief = can("Sewers/Sewer Theif3 Bow")
        self.assertEqual(thief.targets, ["Scripted Custom 2"])
        self.assertIn("unless a script sets it on them", thief.targets_words())
        self.assertIn("player's side", can("Summoned Cans/Greater Skeleton 01").targets_words())
        self.assertIn("never starts a fight", can("Animals/Chicken 01").targets_words())

    def test_experience_is_the_creatures_own(self):
        """A kill pays the creature's own Experience Points, not its death action's literal (kills logged in saves,
        2026-12-27: a Grey Wolf paid 39, not 250). Changing it leaves the literal alone."""
        w = self.wolf()
        self.assertEqual([a.get("Experience Points To Add") for a in w.death_xp_awards()], ["250"])
        self.assertEqual([a.get("Get XP Frome") for a in w.death_xp_awards()], ["$Trigger"])
        w.set_experience("55")
        self.assertEqual(w.experience, "55")
        self.assertIn(b"Experience Points=55", w.can.to_bytes())
        self.assertEqual([a.get("Experience Points To Add") for a in w.death_xp_awards()], ["250"])

    def test_wolf_reads(self):
        w = self.wolf()
        self.assertEqual((w.name, w.level, w.experience), ("Grey Wolf", "1", "39"))
        self.assertEqual(w.categories, ["Animal", "Enemy"])
        self.assertEqual(w.model, "Characters/Monsters/Wolf Gray")
        self.assertEqual(w.preset(HP).value, "18")
        self.assertEqual(len(w.attributes()), 7)
        self.assertIn(("When hurt", "Enemies/Animals/Wolf Pain.ogg"),
                      [(s.when, s.file) for s in w.sounds()])
        (weapon,) = w.weapons()
        self.assertEqual(ic.damage_range(ic.damage_lines(weapon)[0]), ("2", "5"))
        self.assertEqual(weapon.reach.get("Max Attack Range"), "35")

    def test_model_info_and_swap_check(self):
        info = e.model_info(self.lib, "Characters/Monsters/Wolf Gray")
        self.assertEqual(info.mesh, "Models3D/Enemies/Wolves/Gray Wolf/GrayWolf")
        self.assertIn("Attack01", info.clip_names)
        self.assertEqual(info.scaling, "0.28")
        self.assertTrue(info.finds("Attack"))           # name and number: Attack -> Attack01
        self.assertFalse(info.finds("Att"))             # not any shorter start
        goon = e.ModelInfo("x", clips=["a/AttackOneHanded01", "a/Idle"])
        self.assertFalse(goon.finds("Attack"))          # drew GRANNY MODEL in game
        self.assertTrue(goon.finds("AttackOneHanded"))
        self.assertTrue(goon.finds("idle"))
        w = self.wolf()
        self.assertEqual(w.missing_sequences(HORSE_MODEL), ["Attack"])
        with self.assertRaises(ic.ItemError):
            w.set_model(HORSE_MODEL)
        before = w.can.to_bytes()
        w.set_model(BEAR_MODEL)
        self.assertEqual(changed(before, w.can.to_bytes()),
                         ["-Model=Characters/Monsters/Wolf Gray", f"+Model={BEAR_MODEL}"])
        with self.assertRaises(ic.ItemError):
            w.set_model("Characters/Monsters/No Such Thing")

    def test_bone_check(self):
        """a launch bone the new model lacks blocks the swap; the shipped creatures all pass"""
        w = self.wolf()
        self.assertEqual(w.bones_used(), [])
        self.assertEqual(w.missing_bones(HORSE_MODEL), [])
        launcher = w.entity.fields
        w.entity.fields = launcher + [("Parents Bone Launch Location", "Bip01 L Wing")]
        self.assertEqual(w.bones_used(), ["Bip01 L Wing"])
        self.assertEqual(w.missing_bones(), ["Bip01 L Wing"])          # no shipped wolf has wings (its legs are Biped arms: it has R Hand)
        self.assertTrue(any("no bone called Bip01 L Wing" in p for p in w.problems()))
        with self.assertRaisesRegex(ic.ItemError, "no bone called"):
            w.set_model(BEAR_MODEL)
        w.entity.fields = launcher + [("Parents Bone Launch Location", "Bip01 Head")]
        self.assertEqual(w.missing_bones(), [])
        self.assertIn("Bip01 Head", e.model_bones(self.lib, e.model_info(self.lib, w.model)))

    def test_rig_beside_its_model_is_not_listed(self):
        names = [m.lower() for m in e.creature_models(self.lib)]
        self.assertFalse(any(m.endswith(" rig") and m[:-4] in names for m in names))

    def test_stat_edits_are_one_line(self):
        w = self.wolf()
        before = w.race.to_bytes()
        w.set_preset(HP, "30")
        self.assertEqual(changed(before, w.race.to_bytes()),
                         ["-Value To Preset=18", "+Value To Preset=30"])
        self.assertFalse(w.can.dirty)
        w.set_preset(POISON, "25")                    # a new preset is added, count kept
        arr = ic.child(w.race.root, "DerivedCharacterAttribute")
        self.assertEqual(arr.get("Item Count"), str(len(arr.items())))
        self.assertEqual(w.preset(POISON).value, "25")
        w.remove_preset(POISON)
        self.assertIsNone(w.preset(POISON))
        self.assertEqual(arr.get("Item Count"), "5")
        with self.assertRaises(ic.ItemError):
            w.set_preset(HP, "lots")

    def test_attribute_range_widens(self):
        w = self.wolf()
        w.set_attribute("Character Attributes/(ST) Strength", "12")
        arr = ic.child(w.race.root, "Initial CharacterAttribute Values")
        self.assertEqual(arr.get("Character Attributes/(ST) Strength"), "12,1,12")
        self.assertEqual(dict(w.attributes())["Character Attributes/(ST) Strength"], "12")

    def test_shared_race_is_forked(self):
        w = self.wolf()
        self.assertEqual(sorted(x.rsplit("/", 1)[-1] for x in w.race_users()),
                         ["Horse.can", "Wolf Gray.can"])
        old = w.race.rel
        w.fork_race()
        self.assertEqual(w.race.rel, old.replace("Wolf Gray.Race", "Wolf Gray 2.Race"))
        self.assertEqual(w.profile.get("Race"), "Races/Enemies/Animals/Wolf Gray 2")
        self.assertEqual(w.race.to_bytes(), self.lib.read(old))   # same stats, new file

    def test_clone_and_save(self):
        w = self.wolf()
        new = w.clone("Wolf Shadow", "Shadow Wolf")
        self.assertEqual(new.can.rel, "Resources/Monster Cans/Animals/Wolf Shadow.can")
        self.assertEqual(new.race.rel, "Resources/Races/Enemies/Animals/Wolf Shadow.Race")
        self.assertEqual(new.profile.get("Race"), "Races/Enemies/Animals/Wolf Shadow")
        self.assertEqual(new.name, "Shadow Wolf")
        new.set_preset(HP, "40")
        self.assertEqual(w.preset(HP).value, "18")       # the original is untouched
        self.assertFalse(w.dirty)
        self.assertEqual(new.problems(), [])
        with self.assertRaises(ic.ItemError):
            w.clone("wolf black", "x")                  # taken, case-insensitively
        with tempfile.TemporaryDirectory() as tmp:
            mod = ic.create_mod(Path(tmp), "Wolves")
            written = new.save_into_mod(mod)
            self.assertEqual(len(written), 2)
            files = json.loads((mod / "mod.json").read_text())["files"]
            self.assertIn(new.can.rel, files)
            self.assertIn(new.race.rel, files)
            again = e.Creature.from_library(Library(DAT, mod), new.can.rel)
            self.assertEqual((again.name, again.preset(HP).value), ("Shadow Wolf", "40"))
            self.assertEqual(again.race.origin, "mod")

    def test_weapon_damage_through_item_cards(self):
        w = self.wolf()
        before = w.can.to_bytes()
        line = ic.damage_lines(w.weapons()[0])[0]
        ic.set_damage_range(line, "3", "5")
        self.assertEqual(changed(before, w.can.to_bytes()),
                         ["-Constant Value=2", "+Constant Value=3"])

    def test_drops(self):
        w = self.wolf()
        self.assertEqual([d.label for d in w.drops()], ["Spirit Energy: FERAL HEALTH 1 in 2"])
        self.assertIn("Wolf Pelt base", w.item_generators())
        choices = {c.ref: c for c in e.drop_choices(self.lib)}
        gold = "Inventory/Enemy Drop Items Cans/Gold/Chance 1 in 2 SmallMedium Gold Pile Drop Action"
        self.assertIn(gold, choices)
        self.assertTrue(choices[gold].comment)
        # item lists the recipes use are not recipes
        self.assertFalse(any("Arrows N Bolts" in r for r in choices))
        d = w.add_drop(gold)
        again = e.Creature(self.lib, e.ResDoc("x.can", w.can.to_bytes(), "new"), None)
        self.assertEqual([x.ref for x in again.drops()][-1], gold)
        arr = w._drop_array()
        self.assertEqual(arr.get("Item Count"), str(len(arr.items())))
        w.remove_drop(d)
        self.assertEqual(w.can.to_bytes(), self.lib.read(WOLF))
        with self.assertRaises(ic.ItemError):
            w.add_drop("Inventory Items/Gem")

    def test_ranged_weapon(self):
        h = e.Creature.from_library(self.lib, "Resources/Monster Cans/Thugs/Crossroads Hunter.can")
        (wp,) = h.weapons()
        self.assertTrue(wp.ranged)
        self.assertEqual(wp.ammunition, ["Inventory Items/Enemy Items/Arrow Thug3 Bow"])
        self.assertEqual(wp.name, "natural weapon")      # "unnamed" in the file
        self.assertEqual(wp.reach.get("Max Attack Range"), "500")
        self.assertGreater(len(e.sound_choices(self.lib)), 1000)

    def test_sounds(self):
        w = self.wolf()
        s = next(s for s in w.sounds() if s.when == "When hurt")
        w.set_sound(s, "Enemies/Animals/Bear Pain.ogg")
        self.assertEqual(s.file, "Enemies/Animals/Bear Pain.ogg")
        with self.assertRaises(ic.ItemError):
            w.set_sound(s, " ")


if __name__ == "__main__":
    unittest.main()
