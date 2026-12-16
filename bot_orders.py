"""Set-up orders for the play bot: the game does the walking, fighting and story-following, the bot does the one step a test
row asks for and reads the save.

An order is a label and a script action. `stage()` writes them to mods/playtest-kit/orders.json and rebuilds the kit, so
the playtest menu gains them under "Bot orders."; `bot_qa.order(label)` then runs one from any companion's menu. A stage
rebuilds data.dat, so stage a whole run's orders at once.

The constructors use the engine's own actions, each from vanilla:

    near(map, name)      CTeleportAction to a named level part, the kit's own jump; a spawned creature is a level part too
    give(item)           CActionGiveStandardInventoryItem, as vanilla hands over quest items
    gold(n)              CGiveMoneyToAllPlayersAction
    quest_state(q, s)    CActivateQuestStateAction;  quest_done(q) / quest_failed(q): CSetQuestSatusTo...Action
    var(attr, v)         a scripting variable, in the form that is recorded (permanent 0, no accumulation)
    kill(name)           CPainAction for 99999, Unavoidable, as Fixt's crypt line uses; no XP and no killer, so use the
                         bot's own attack when a row is about who killed it
    weaken(name, leave)  down to `leave` hit points and no further, so the bot's own blow is the killing one
    expose(name)         -95% armor class on a creature, so the bot's blows land
    modify(who, attr, v, percent)  any derived attribute on the player or a named creature
    activate(name), relay(name)
    several(*actions)    one order that runs them in order

    python bot_orders.py demo      # stage the proof orders below
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE / "mods" / "playtest-kit"
CR = "\r\n"


def B(cls, fields):
    out = cls + CR + "{" + CR
    for k, v in fields:
        out += k + "=" + (v if v.endswith(CR) and "{" in v else v + CR)
    return out + "}" + CR


def near(map_name, name):
    return B("CTeleportAction", [("Return to map", "definitely soon"), ("New Map Name", map_name), ("New Location", name),
                                 ("Who To Switch", "$Instigator"), ("Relative Position", "0"), ("Ignore Party Ready Rules", "1"),
                                 ("Warp Behavior", "")])


def give(item):
    return B("CActionGiveStandardInventoryItem", [("Who to give to", "$instigator"), ("Delete Trigger", "0"), ("Notify Player", "1"),
                                                  ("Inventory Item To Give", item), ("Additions to add", B("Array", [("Item Count", "0")]))])


def gold(n):
    return B("CGiveMoneyToAllPlayersAction", [("Value to give", str(n))])


def quest_state(quest, state):
    return B("CActivateQuestStateAction", [("Quest", quest), ("State", state)])


def quest_done(quest):
    return B("CSetQuestSatusToCompletedAction", [("Quest", quest)])


def quest_failed(quest):
    return B("CSetQuestSatusToFailedAction", [("Quest", quest)])


def modify(who, attr, value, percent=False):
    """A modifier on `who` ($Instigator or a creature's name, as vanilla names Khan and Quinn), permanent 0 and no
    accumulation, the form the game records."""
    path = attr if attr.startswith("Derived Character Attributes/") else "Derived Character Attributes/Game Scripting Variables/" + attr
    mod = B("CCharacterModifierDerivedAttribute", [("Modification Amount", B("CConstant", [("Constant Value", str(value))])),
                                                   ("Modification amount is a percent", "1" if percent else "0"), ("Allow Accumulation", "0"),
                                                   ("Derived character attribute to modify", path)])
    return B("CAddCharacterModifierToCharacterAction", [("Modifier Description", ""), ("Modification is permanent", "0"),
                                                         ("Character to modify", who),
                                                         ("Modifiers", B("Array", [("Item Count", "1"), ("Modifier", mod)])),
                                                         ("OPTIONAL Duration", ""), ("Expression Context", who)])


def var(attr, value):
    return modify("$Instigator", attr, value)


def expose(name):
    """-95% armor class on the creature `name`, vanilla's own figure (the Plateau's curse), so the bot's blows land:
    17 swings at Sahar all missed."""
    return modify(name, "Derived Character Attributes/(AC) Armor Class", -95, percent=True)


def pain(name, hp):
    return B("CPainAction", [("Hit Points", str(hp)), ("Damage Type", "Unavoidable"), ("Sound", "!None.wav"), ("Target", name)])


def kill(name):
    return pain(name, 99999)


def _remaining_at_least(name, n):
    """True while `name` has n hit points or more: vanilla's CExpressionHitPointsRemaining (the Gate District duel)."""
    cmp = B("CIsGreaterThanOrEqual", [("Operand1", B("CExpressionHitPointsRemaining", [])), ("Operator", ""),
                                      ("Operand2", B("CConstant", [("Constant Value", str(n))]))])
    return B("CExpressionAction", [("Expression", cmp), ("Character to get attributes from", name)])


def weaken(name, leave=5):
    """Take `name` down to `leave` hit points without killing it, so the killing blow is the bot's own. The save keeps
    only the damage taken, not the full health, so this works it out in the game: 15 pains of 16384, 8192, ... 1, each
    only if the creature would still have `leave` left after it. The checks read the health afresh, so a pain that
    lands softer than asked never makes a later one overshoot."""
    steps = []
    for k in (1 << e for e in range(14, -1, -1)):
        steps.append(B("CIfAction", [("If", _remaining_at_least(name, k + leave)), ("Then", pain(name, k)), ("Else", ""),
                                     ("Return failure if the If failes", "0")]))
    return several(*steps)


def activate(name):
    return B("CActivateAction", [("Target Name", name), ("Play Activate Sound", "0"), ("Delay Between Activations", "0"), ("Warp Behavior", "")])


def relay(name):
    return B("CTriggerRelayAction", [("Relay Name", name)])


def delay(secs, action):
    return B("CDelayAction", [("Next Action", action.rstrip(CR)), ("Delay", str(secs)), ("Plus or Minus", "0"), ("Forget Trigger", "0")])


def weaken_rounds(name, leave=5, rounds=3, start=0):
    """weaken() `rounds` times a second apart, after `start` seconds: one pass left Sahar at 28 of 165 HP, likely because
    a pain registers on the next tick, so the ladder's later checks still saw the old health."""
    return several(*[delay(start + k, weaken(name, leave)) for k in range(rounds)])


def kill_all(names):
    return several(*[kill(n) for n in names])


def tide(n):
    """The crypt's war tide, moved the way its levers move it: a permanent, accumulating modifier."""
    mod = B("CCharacterModifierDerivedAttribute", [("Modification Amount", B("CConstant", [("Constant Value", str(n))])),
                                                   ("Modification amount is a percent", "0"), ("Allow Accumulation", "1"),
                                                   ("Derived character attribute to modify",
                                                    "Derived Character Attributes/Game Scripting Variables/Crypt War Tide")])
    return B("CAddCharacterModifierToCharacterAction", [("Modifier Description", "Crypt war tide"), ("Modification is permanent", "1"),
                                                         ("Character to modify", "Player#1-9#"),
                                                         ("Modifiers", B("Array", [("Item Count", "1"), ("Modifier", mod)])),
                                                         ("OPTIONAL Duration", ""), ("Expression Context", "$Instigator")])


def show_node(tree, node, speaker):
    """Open a dialogue node directly, as a map does, so its replies' gates can be read off the screen."""
    return B("CDisplayDialogTreeAction", [("Dialog Tree File", tree), ("Node ID", node), ("Speaker", speaker),
                                          ("Player Being Spoken To", "$Instigator")])


def several(*actions):
    arr = "Array" + CR + "{" + CR + "Item Count=" + str(len(actions)) + CR + "".join("Action=" + a for a in actions) + "}" + CR
    return "CMultipleActionsAction" + CR + "{" + CR + "Action=" + arr + "}" + CR


def stage(orders):
    """orders: [(label, action)]. Writes orders.json and rebuilds the kit and data.dat (about a minute)."""
    data = [{"label": label, "action": action} for label, action in orders]
    (KIT / "orders.json").write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    subprocess.run([sys.executable, str(HERE / "playtest_kit.py"), "on"], check=True)


def staged():
    p = KIT / "orders.json"
    return [o["label"] for o in json.loads(p.read_text(encoding="utf-8"))] if p.exists() else []


SEWERS, WILD, BARCA, MONT, ALAMUT = "Sewers/", "Wilderness Maps/", "1 Barcelona/", "2 Montserrat/", "8 Alamut/"
HIDE = "Inventory/Specific Item Cans/Quest Items/Lava Troll Hide"
DEMO = [
    ("near the troll chief", near(SEWERS + "05 Troll Pit", "Troll Chief")),
    ("a hide, then near the troll chief", several(give(HIDE), near(SEWERS + "05 Troll Pit", "Troll Chief"))),
    ("near Sahar", near(MONT + "02 Druid Council Level2", "Sahar")),
    ("near Amir (Jafar's can)", near(BARCA + "Gate District", "Amir")),
    ("near Galileo in the pit", near(BARCA + "Inquisition Pit3", "Galileo")),
    ("near the endgame Leonardo", near(ALAMUT + "08 Final Encounter", "DaVinci")),
]

if __name__ == "__main__":
    if sys.argv[1:] == ["demo"]:
        stage(DEMO)
