"""Tests for dialogwalk.py: the gate model, three-valued, and the effects a walk applies.

    python -m unittest tests.test_dialogwalk -v

A tiny mod and a stand-in vanilla archive are built in a temp folder, so these run anywhere. Each test pins one
modelling decision, with the control beside it (a gate that is SHOWN for one character must be hidden for another,
or the test proves nothing).
"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dialogwalk as dw  # noqa: E402

CR = "\r\n"
SEP = "-" * 60


def can(obj_lines):
    return CR.join(["CCannedObject", "{", "\tObject=" + obj_lines[0]] + ["\t" + l for l in obj_lines[1:]] +
                   ["\tUse=Shared Global Instance", "}"]) + CR


SPEECH_40 = can(["CIsGreaterThanOrEqual", "{", "\tOperand1=CVariableSkill", "\t{", "\t\tSkill=Skills/Thieving/Speech", "\t}",
                 "\tOperator=", "\tOperand2=CConstant", "\t{", "\t\tConstant Value=40", "\t}", "}"])
MALE = can(["CIsGender", "{", "\tAcceptable Genders=Array", "\t{", "\t\tItem Count=1", "\t\tAcceptable Gender=Male", "\t}", "}"])
EMPTY = CR.join(["CCannedObject", "{", "\tObject=", "\tUse=Shared Global Instance", "}"]) + CR

QUEST = CR.join(["CQuestDefinition", "{", "\tName=Find the Ring", "\tStates=Array", "\t{", "\t\tItem Count=2",
                 "\t\tState=CQuestStateDefinition", "\t\t{", "\t\t\tText=Look for the ring in the well.", "\t\t\tID=AAAA1111", "\t\t}",
                 "\t\tState=CQuestStateDefinition", "\t\t{", "\t\t\tText=Bring the ring back.", "\t\t\tID=BBBB2222", "\t\t}",
                 "\t}", "\tSub-Quest of=!None", "}"]) + CR

QPATH = "Levels/Test/Quests/Find the Ring"


def reply(text, goto, req="!None", custom=None, action=None):
    out = ["", "Requirement=" + req]
    if custom:
        out += ["Custom Requirement=" + custom[0]] + custom[1:]
    out += ["Reply Text=" + text, "Go to node ID=" + goto]
    if action:
        out += ["Custom Action=" + action[0]] + action[1:]
    return out


def quest_current(sid):
    return ["CActionExpression", "{", "Action=CIsQuestStateTheCurrentStateAction", "{", "Quest=" + QPATH, "State=" + sid, "}", "}"]


def exists(name):
    return ["CActionExpression", "{", "Action=CCheckExistenceAction", "{", "Name To Check For=" + name, "Desired Minimum Count=1", "}", "}"]


TREE = CR.join(
    ["CDialogTree", "{", "Name=Tester", "Portrait=", "Should Have Voiceovers=0", "Default Canceled Node Action=",
     SEP, "Node ID=1 start", "Text=Hello.", "Should Have Voiceover=0"]
    + reply("Smooth talk.", "2 smooth", req="Speech moreequal 40")
    + reply("Smooth and male.", "2 smooth", req="Male IS", custom=exists("Fixt door open"))
    + reply("The empty gate.", "", req="Empty gate")
    + reply("Take the ring quest.", "3 quest", action=["CActivateQuestStateAction", "{", "Quest=" + QPATH, "State=AAAA1111", "}"])
    + reply("Not while the door is open.", "", custom=["CExpressionNot", "{", "Operand1=CActionExpression", "{",
                                                       "Action=CCheckExistenceAction", "{", "Name To Check For=Fixt door open",
                                                       "Desired Minimum Count=1", "}", "}", "}"])
    + reply("Goodbye.", "")
    + [SEP, "Node ID=2 smooth", "Text=Very smooth.", "Should Have Voiceover=0"]
    + reply("Back.", "1 start")
    + [SEP, "Node ID=3 quest", "Text=Find my ring.", "Should Have Voiceover=0"]
    + reply("I found it.", "", custom=quest_current("BBBB2222"))
    + reply("Where was it again?", "1 start", custom=quest_current("AAAA1111"),
            action=["CAddCharacterModifierToCharacterAction", "{", "Character to modify=$Instigator", "Modifiers=Array", "{",
                    "Item Count=1", "Modifier=CCharacterModifierDerivedAttribute", "{",
                    "Derived character attribute to modify=Derived Character Attributes/Game Scripting Variables/Asked Twice",
                    "Modification Amount=CConstant", "{", "Constant Value=1", "}", "Modification amount is a percent=0",
                    "Allow Accumulation=0", "Modification is permanent=1", "OPTIONAL Duration=0", "Modifier Description=", "}", "}", "}"])
    + [SEP, "Node ID=4 classes", "Text=Three field names the walker once misread.", "Should Have Voiceover=0"]
    + reply("Conditional.", "", action=["CConditionalAction", "{", "Try Action=CCheckExistenceAction", "{", "Name To Check For=Fixt door open",
                                         "Desired Minimum Count=1", "}", "Succeed Action=CActivateAction", "{", "Target Name=Fixt went through", "}",
                                         "Fail Action=CActivateAction", "{", "Target Name=Fixt stayed out", "}", "}"])
    + reply("If expression.", "", action=["CIfExpressionAction", "{", "If Expression=CIsGender", "{", "Acceptable Genders=Array", "{",
                                          "Item Count=1", "Acceptable Gender=Female", "}", "}", "Then=CActivateAction", "{", "Target Name=Fixt she", "}",
                                          "Else=CActivateAction", "{", "Target Name=Fixt he", "}", "}"])
    + reply("Canned.", "", action=["CUseCannedActionAction", "{", "Canned Object=Levels/Test/Give Ring", "}"])
    + ["}"]) + CR

GIVE_RING = CR.join(["CCannedObject", "{", "\tObject=CActionGiveStandardInventoryItem", "\t{", "\t\tWho to give to=$instigator",
                     "\t\tInventory Item To Give=Inventory/Quest Items/Ring", "\t}", "\tUse=Shared Global Instance", "}"]) + CR


class Walker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        mod = d / "mod"
        (mod / "Resources/Levels/Test/Dialog").mkdir(parents=True)
        (mod / "Resources/Levels/Test/Dialog/Tester.DialogTree").write_bytes(TREE.encode("latin-1"))
        van = d / "data.dat"
        with zipfile.ZipFile(van, "w") as z:
            z.writestr("Resources/Dialog/Requirements/Skills/Speech/Speech moreequal 40.can", SPEECH_40)
            z.writestr("Resources/Dialog/Requirements/Male IS.can", MALE)
            z.writestr("Resources/Levels/Test/Dialog/Requirements/Empty gate.can", EMPTY)
            z.writestr("Resources/" + QPATH + ".Quest.txt", QUEST)
            z.writestr("Resources/Levels/Test/Give Ring.can", GIVE_RING)
        (d / "Lionheart.exe").write_bytes(b"")
        cls.game = dw.Game(mod, vanilla=van)
        cls.tree = cls.game.tree("Tester")

    @classmethod
    def tearDownClass(cls):
        cls.game.ctx.zf.close()
        cls.tmp.cleanup()

    def offered(self, facts=(), fresh=False, node="1 start"):
        s = dw.parse_facts(list(facts), self.game.quest_state_id, fresh)
        return {o.reply.text: o for o in dw.offer(self.game, self.tree.node_by_id(node), s)}, s

    def test_unknown_fact_leaves_the_condition(self):
        o, _ = self.offered()
        self.assertIsInstance(o["Smooth talk."].gate, dw.Cond)
        self.assertIn("Speech >= 40", o["Smooth talk."].gate.text)
        self.assertIs(o["Goodbye."].gate, True)

    def test_a_given_fact_decides_it_both_ways(self):
        self.assertIs(self.offered(["Speech=40"])[0]["Smooth talk."].gate, True)
        self.assertIs(self.offered(["Speech=39"])[0]["Smooth talk."].gate, False)

    def test_fresh_closes_the_world(self):
        o, _ = self.offered(fresh=True)
        self.assertIs(o["Smooth talk."].gate, False)
        self.assertIs(o["Not while the door is open."].gate, True)

    def test_requirement_and_custom_requirement_AND(self):
        o, _ = self.offered(["gender=Male"])
        self.assertIn("'Fixt door open' exists", o["Smooth and male."].gate.text)
        self.assertIs(self.offered(["gender=Male", "flag:Fixt door open"])[0]["Smooth and male."].gate, True)
        self.assertIs(self.offered(["gender=Female", "flag:Fixt door open"])[0]["Smooth and male."].gate, False)

    def test_not_inverts(self):
        self.assertIs(self.offered(["flag:Fixt door open"])[0]["Not while the door is open."].gate, False)
        self.assertIs(self.offered(["noflag:Fixt door open"])[0]["Not while the door is open."].gate, True)

    def test_an_empty_can_is_flagged_not_guessed(self):
        g = self.offered(fresh=True)[0]["The empty gate."].gate
        self.assertIsInstance(g, dw.Cond)
        self.assertIn("EMPTY requirement can", g.text)

    def test_numbers_are_offered_positions(self):
        o, _ = self.offered(["Speech=0", "gender=Female", "noflag:Fixt door open"])
        shown = sorted((x.index, t) for t, x in o.items() if x.index)
        self.assertEqual(shown, [(1, "Take the ring quest."), (2, "Not while the door is open."), (3, "Goodbye.")])

    def test_a_walk_applies_the_quest_state(self):
        o, s = self.offered(["quest:Find the Ring=never"])
        dw.apply_reply(self.game, o["Take the ring quest."].reply, s)
        nxt = {x.reply.text: x for x in dw.offer(self.game, self.tree.node_by_id("3 quest"), s)}
        self.assertIs(nxt["Where was it again?"].gate, True)
        self.assertIs(nxt["I found it."].gate, False)

    def test_a_quest_state_by_journal_text(self):
        o, _ = self.offered(["quest:Find the Ring=Bring the ring"], node="3 quest")
        self.assertIs(o["I found it."].gate, True)

    def test_the_unrecorded_write_is_called_out_and_not_applied(self):
        o, s = self.offered(["quest:Find the Ring=AAAA1111"], node="3 quest")
        lines = dw.apply_reply(self.game, o["Where was it again?"].reply, s)
        self.assertTrue(any("never records" in l for l in lines))
        self.assertNotIn("asked twice", s.numbers)

    def effects(self, text, facts):
        o, s = self.offered(facts, node="4 classes")
        lines = dw.apply_reply(self.game, o[text].reply, s)
        return lines, s

    def test_conditional_action_reads_try_succeed_fail(self):
        _, s = self.effects("Conditional.", ["flag:Fixt door open"])
        self.assertIs(s.flags.get("fixt went through"), True)
        self.assertNotIn("fixt stayed out", s.flags)
        _, s = self.effects("Conditional.", ["noflag:Fixt door open"])
        self.assertIs(s.flags.get("fixt stayed out"), True)

    def test_if_expression_action_reads_its_condition(self):
        _, s = self.effects("If expression.", ["gender=Male"])
        self.assertIs(s.flags.get("fixt he"), True)
        self.assertNotIn("fixt she", s.flags)

    def test_a_canned_object_is_followed(self):
        lines, s = self.effects("Canned.", [])
        self.assertEqual(s.items.get("ring"), 1)
        self.assertFalse(any("UNRESOLVED" in l for l in lines))

    def test_cli_walk(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dw.main([str(self.game.ctx.root), "Tester", "--set", "Speech=50", "--choose", "Smooth talk", "Back"])
        text = out.getvalue()
        self.assertIn("== 2 smooth", text)
        self.assertEqual(text.count("== 1 start"), 2)


if __name__ == "__main__":
    unittest.main()
