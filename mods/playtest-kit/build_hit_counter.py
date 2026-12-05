"""Hit counter: the engine counts Fang's and Fernand's strikes and the hits that land. Playtest kit only.

Asked after the combat log showed them landing 3 swings in 21 on a Brimstone Soul Reaver, where the traced hit roll
(`OneHandedMelee`: 0-100 plus skill / 0.6 against armor, `0x4a2880`) predicts about 60%. The log is a sample, not a
record, so the counts come from the game's own hooks:

* **Strikes.** A probe perk given to each of them (`CGiveCharacterPerkAction`, which works on companions) whose
  `CPlugInBehaviorStrikeAction` adds 1 to `Fixt Probe Strikes <name>` each time he strikes. Whether the engine calls
  that hook on every swing or only on hits is not traced; the two counts together answer it.
* **Hits.** Every `Plateau Dead` in the current map gets a damaged script that adds 1 to `Fixt Probe Companion Hits`
  when the attacker is a companion and not a summoned creature (the player's Soul Reaver is both), and keeps the
  plateau's own script: a blow from the player's side while `Fixt undead truce` stands still fires
  `Fixt truce breaks`.

If hits are fewer than strikes, strikes are swings and hits / strikes is the hit rate. Equal counts mean the hook
fires on hits only.

v1 swapped the companions' `CAIInventory` and crashed: `CAddAIAction` only takes layer-part AIs, and an inventory is
not one ("Tried to use a CAIInventory for a AI when a CLayerPartAI is expected").

    python mods/playtest-kit/build_hit_counter.py
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE / "files"
CR = "\r\n"
VARS = "Derived Character Attributes/Game Scripting Variables/"
CAN = "Common Objects and Scripts/Playtest/Hit Counter Arm"
PERK = "Perks/!NPC or Event Given Perks/Playtest Strike Counter "
WHO = {"Fang": "Fang", "Distressed Sailor": "Fernand"}
ENEMY = "Plateau Dead"


def block(cls, *fields):
    return cls + CR + "{" + CR + "".join(f + CR for f in fields) + "}"


def bump(var):
    return block("CAddCharacterModifierToCharacterAction", "Modifier Description=", "Modification is permanent=0",
                 "Character to modify=Player1",
                 "Modifiers=" + block("Array", "Item Count=1", "Modifier=" + block(
                     "CCharacterModifierDerivedAttribute", "Modification Amount=" + block("CConstant", "Constant Value=1"),
                     "Modification amount is a percent=0", "Allow Accumulation=1",
                     "Derived character attribute to modify=" + VARS + var)),
                 "OPTIONAL Duration=", "Expression Context=Player1")


def multi(actions):
    return block("CMultipleActionsAction", "Action=" + block("Array", "Item Count=%d" % len(actions), *("Action=" + a for a in actions)))


def category(who, cats, then, els=""):
    return block("CConditionalAction", "Try Action=" + block("CCheckCategoryAction", "Target Name=" + who, "Category to check for=" + cats),
                 "Succeed Action=" + then, "Fail Action=" + els, "Return failure if the TryAction failes=0")


def if_exists(name, then):
    return block("CIfAction", "If=" + block("CCheckExistenceAction", "Name To Check For=" + name, "Desired Minimum Count=1"),
                 "Then=" + then, "Else=", "Return failure if the If failes=0")


def if_zero(var, then):
    return block("CIfExpressionAction", "If Expression=" + block(
        "CIsEqualTo", "Operand1=" + block("CVariableDerivedCharacterAttribute", "Character Attribute=" + VARS + var),
        "Operator=", "Operand2=" + block("CConstant", "Constant Value=0")),
        "Character to get attributes from=Player1", "Then=" + then, "Else=")


def say(text):
    return block("CPrintCombatTextAction", "Text to print=" + text, "Character to show text to=Player1", "Emphasize=1",
                 "Suppress Duplicates=0")


def perk(name):
    return block("CCharacterPerk",
                 "PlugIn Behaviors=" + block("Array", "Item Count=1", "PlugIn Behavior=" + block(
                     "CPlugInBehaviorStrikeAction", "Strike Action=" + bump("Fixt Probe Strikes " + name))),
                 "Display Name=Playtest Strike Counter", "Description=Playtest kit: counts this companion's strikes.",
                 "Requirements=" + block("Array", "Item Count=0"), "Number of ranks=1")


def damaged_script():
    truce = block("CIfAction", "If=" + block("CCheckExistenceAction", "Name To Check For=Fixt undead truce"),
                  "Then=" + block("CTriggerRelayAction", "Relay Name=Fixt truce breaks"))
    count = category("$Instigator", "Summoned Creature", "", category("$Instigator", "Companion", bump("Fixt Probe Companion Hits")))
    return multi([category("$Instigator", "Player,Player Friend,Player Shot", truce), count])


def arm():
    actions = []
    for name in WHO:
        give = block("CGiveCharacterPerkAction", "Character to give perk to=" + name, "Perk to give=" + PERK + name)
        actions.append(if_exists(name, if_zero("Fixt Probe Counter Armed " + name, multi([give, bump("Fixt Probe Counter Armed " + name)]))))
    actions.append(block("CSetDamagedScriptActionAction", "New Damaged Action=" + damaged_script(), "Target Name=" + ENEMY))
    actions.append(say("Hit counter armed on Fang and Fernand."))
    return multi(actions)


def var_file(name, desc):
    return block("CDerivedCharacterAttribute", "Expression=" + block("CConstant", "Constant Value=0"), "Short Name=" + name,
                 "Long Name=" + name, "Description=" + desc, "Minimum Value=No Minimum", "Maximum Value=No Maximum",
                 "Allow Modification By Fractional Amounts=1", "Display In Attributes Window=0", "Position=0,0",
                 "Display In Character Creation Summary=0", "Character Creation Summary Sort Order=0",
                 "Display Some Other Place=0", "Include in character Import and Export=1") + CR


def indent(text):
    out, depth = [], 0
    for line in text.split(CR):
        if line == "}":
            depth -= 1
        out.append("\t" * depth + line if line else line)
        if line == "{":
            depth += 1
    assert depth == 0
    return CR.join(out)


def write(rel, text):
    p = KIT / ("Resources/" + rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(indent(text).encode("latin-1"))
    print("wrote", rel)


def main():
    write(CAN + ".can", "CCannedObject" + CR + "{" + CR + "Object=" + arm() + CR + "}" + CR)
    for name in WHO:
        write(PERK + name + ".Perk", perk(name) + CR)
        write(VARS + "Fixt Probe Strikes " + name + ".DerivedCharacterAttribute", var_file("Fixt Probe Strikes " + name, "Hit counter: his strikes."))
        write(VARS + "Fixt Probe Counter Armed " + name + ".DerivedCharacterAttribute", var_file("Fixt Probe Counter Armed " + name, "Hit counter: 1 once his strike perk is given."))
    write(VARS + "Fixt Probe Companion Hits.DerivedCharacterAttribute", var_file("Fixt Probe Companion Hits", "Hit counter: companion hits landed on Plateau Dead."))


if __name__ == "__main__":
    main()
