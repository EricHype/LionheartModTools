"""savequery.py against fixtures cut from real saves (the Fixt crypt QA, 2026-12-10).

Each test pins a misreading that happened that night:

  * an off-screen knight's talk specifier, removed but still listed with Marked For Deletion=1, read as live;
  * a hit wrapped over two log lines read as two events, and a finished hit glued to the next;
  * a part whose save omits `Active=` read as off.

    python -m unittest tests.test_savequery -v
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import savequery as Q  # noqa: E402

CR = "\r\n"


def entity(name, body, ua="Undead Templar", x="100", y="200"):
    """A CEntityWalking as a save writes it: one tab level per brace."""
    lines = ["\tLevel Part=CEntityWalking", "\t{", "\t\tName=" + name, "\t\tActivity=Array", "\t\t{",
             "\t\t\tItem Count=%d" % len(body)]
    for cls, fields in body:
        lines += ["\t\t\tActivity=" + cls, "\t\t\t{"] + ["\t\t\t\t" + f for f in fields] + ["\t\t\t}"]
    lines += ["\t\t}", "\t\tCategory=Enemy,Undead", "\t\tCurrent Target=", "\t\tPosition X=" + x, "\t\tPosition Y=" + y,
              "\t\tUser Assigned Name=" + ua, "\t}"]
    return CR.join(lines) + CR


TALK = ("CAIInteractionSpecifier", ["Marked For Deletion=1", "Interaction Type=Interaction Specifiers/GetCloseThenTalk"])
FIGHT_GONE = ("CAIInteractionSpecifier", ["Marked For Deletion=1",
                                          "Interaction Type=Interaction Specifiers/GetCloseThenTriggerAndFight"])
FIGHT = ("CAIInteractionSpecifier", ["Interaction Type=Interaction Specifiers/GetCloseThenTriggerAndFight"])
SKEL = ("CSkeletonAI", ["Valid Targets=Player,Player Friend", "Attack AI=CNormalAttackAI"])
AURA = ("CTouchingOvalTriggerAI", ["Was Triggered=1", "Repeat Action=CActionDoDamage", "{",
                                   "Damage Type=Damage Types/Fire", "}", "X Radius=80"])

LAYER = ("CLayerHolder" + CR + "{" + CR +
         entity("Player1", [], ua="Claude Villain", x="0", y="0") +
         entity("Knight Intro", [SKEL, TALK, FIGHT_GONE, FIGHT], x="300", y="400") +
         entity("Knight Joan", [SKEL, FIGHT], x="30", y="40") +
         entity("Bonewright", [SKEL, AURA, ("CAIInteractionSpecifier", ["Interaction Type=Interaction Specifiers/GetCloseThenTalk"])],
                ua="Bonewright") +
         "\tLevel Part=CEntityBase" + CR + "\t{" + CR + "\t\tName=Fixt undead truce" + CR + "\t}" + CR +
         "\tLevel Part=CEntityBase" + CR + "\t{" + CR + "\t\tName=Fixt dead struck" + CR + "\t\tActive=0" + CR + "\t}" + CR +
         "}" + CR)


def log(*items):
    return "".join("Event=CGameEventLogItem" + CR + "{" + CR + "Type=%d" % t + CR + "Event Description=" + d + CR + "}" + CR
                   for t, d in items)


class Creatures(unittest.TestCase):
    def test_marked_specifiers_are_not_live(self):
        self.assertEqual(Q.specifiers(LAYER, "Knight Intro"), {1: ["GetCloseThenTriggerAndFight"]})

    def test_state_lists_what_was_marked(self):
        s = Q.state(LAYER, "Knight Intro")[0]
        self.assertEqual(s["specifiers"], ["GetCloseThenTriggerAndFight"])
        self.assertEqual(s["marked for deletion"], ["CAIInteractionSpecifier", "CAIInteractionSpecifier"])
        self.assertEqual(s["valid targets"], "Player,Player Friend")

    def test_state_shows_a_burning_oval(self):
        ov = Q.state(LAYER, "Bonewright")[0]["touch ovals"]
        self.assertEqual(len(ov), 1)
        self.assertTrue(ov[0]["damage"])
        self.assertFalse(ov[0]["flag check"])
        self.assertIsNone(ov[0]["players"])          # the save omits a field left at its default
        self.assertEqual(ov[0]["damage types"], ["Fire"])

    def test_walkers_nearest_the_player_first(self):
        w = Q.walkers(LAYER)
        self.assertEqual([r[1] for r in w], ["Player1", "Knight Joan", "Bonewright", "Knight Intro"])
        self.assertEqual(round(w[1][0]), 50)


class Flags(unittest.TestCase):
    def test_missing_active_line_is_on(self):
        self.assertEqual(Q.flags(LAYER, ["Fixt undead truce", "Fixt dead struck", "Nope"]),
                         {"Fixt undead truce": True, "Fixt dead struck": False, "Nope": None})


    def test_a_relay_reads_as_fired_not_active(self):
        relay = lambda name, fields: ("\tLevel Part=CEntityBase" + CR + "\t{" + CR + "\t\tName=" + name + CR +
                                      "\t\tActivity=CRelayAI" + CR + "\t\t{" + CR +
                                      "".join("\t\t\t" + f + CR for f in fields) + "\t\t}" + CR + "\t}" + CR)
        t = "CLayerHolder" + CR + "{" + CR + relay("Fixt Bonecaller fights", ["Trigger Only Once=1"]) + \
            relay("Fixt truce breaks", ["Trigger Only Once=0", "Was Triggered=1"]) + "}" + CR
        self.assertEqual(Q.flags(t, ["Fixt Bonecaller fights", "Fixt truce breaks"]),
                         {"Fixt Bonecaller fights": False, "Fixt truce breaks": True})
        self.assertIsNone(Q.fired(LAYER, "Fixt undead truce"))


class Log(unittest.TestCase):
    def test_a_wrapped_hit_is_one_event(self):
        m = Q.join_log(Q.log_lines(log((6, "Bonewright hit Claude Villain for 2 (2 Fire Damage)"), (6, "(Resisted 1) INFLICTED 1"),
                                       (6, "Bonewright hit Claude Villain for 3 (3 Fire Damage)"), (6, "(Resisted 1) INFLICTED 2"))))
        self.assertEqual(len(m), 2)
        self.assertEqual(Q.hits_on(m, "Claude Villain"), [("Bonewright", 1), ("Bonewright", 2)])

    def test_an_open_bracket_carries_on(self):
        m = Q.join_log(Q.log_lines(log((6, "Ghoulish Hag hit Claude Villain for 4 (Disease Infection, 4"),
                                       (6, "Slashing Damage) (Resisted 1) INFLICTED 3"),
                                       (6, "Claude Villain is infected (2 Disease Damage) INFLICTED 2"),
                                       (6, "Ghoulish Hag missed Claude Villain"))))
        self.assertEqual(len(m), 3)
        self.assertEqual(Q.event(m[0][1])["inflicted"], 3)
        self.assertEqual(Q.hits_on(m, "Claude Villain"), [("Ghoulish Hag", 3)])

    def test_speech_rejoins_but_short_lines_do_not(self):
        m = Q.join_log(Q.log_lines(log((2, "The Crypt Captains: The Bonewright stops on the shale,"),
                                       (2, "and behind you the fallen begin to sit up."),
                                       (12, "Gained 191 experience"), (12, "Temporary +2000 modifier to HP"))))
        self.assertEqual([t for t, _ in m], [2, 12, 12])
        self.assertTrue(m[0][1].endswith("sit up."))

    def test_a_bare_inflicted_carries_on(self):
        m = Q.join_log(Q.log_lines(log((7, "Fang hit Revenant for 7 (7 Slashing Damage) (Resisted 1)"), (7, "INFLICTED 6"))))
        self.assertEqual(len(m), 1)
        self.assertEqual(Q.event(m[0][1])["inflicted"], 6)

    def test_new_messages_survive_a_full_log(self):
        before = [(2, "a"), (5, "The dead here know whose word you carry."), (7, "X missed Y")]
        after = [(2, "a"), (7, "X missed Y"), (7, "X missed Y"), (7, "X hit Y for 4")]   # the type 5 line was lost
        self.assertEqual(Q.new_messages(before, after), [(7, "X missed Y"), (7, "X hit Y for 4")])

    def test_types_do_not_join(self):
        m = Q.join_log(Q.log_lines(log((6, "Bonewright hit Claude Villain for 2 (2 Fire Damage"), (2, "(an aside)"))))
        self.assertEqual(len(m), 2)


if __name__ == "__main__":
    unittest.main()
