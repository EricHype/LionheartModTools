"""Turn probe: records how a companion turns hostile. Playtest kit only.

Reported on Fixt 0.99.56: in the crypt Fang turned hostile with no click, and the cursor on him became an attack
cursor. Only two engine routes switch a companion's click specifier to a fight type: go-to-combat (0x447c40), which
also sends the companion a "GoToCombat" message, and a bare release (0x5e77a0), which sends none. The probe tells
them apart.

Arming (a [TEST KIT] reply in the companion menu, see playtest_kit.py) gives every companion present, once:

* a CHandleMessageAI on GoToCombat: prints "[PROBE] <name> was sent into combat." and adds the companion's bit to
  `Fixt Probe GoToCombat` on Player1;
* a CRepeatTimerTriggerAI, every second: the first time the companion carries `Enemy`, or carries neither
  `Companion` nor `Player Friend`, prints the matching line and adds its bit to `Fixt Probe Enemy` /
  `Fixt Probe Left`; a per-companion `Fixt Probe Reported` flag keeps each line to one print.

Membership is `Companion,Player Friend` (a comma list matches any of its categories, as `Healing.Skill`'s
`Player,Player Friend` does) because Fernand carries `Player Friend` only. Checking `Companion` alone reported him
as having left the moment the probe armed, on the Doomed Plateau.

Bits are 2**index in NAMES, so a variable's value says which companions fired. Variables use permanent=0 with
accumulation, the form that is recorded (permanent non-accumulating modifiers never are).

    python mods/playtest-kit/build_turn_probe.py
"""
from pathlib import Path

KIT = Path(__file__).resolve().parent / "files"
CR = "\r\n"
VARS = "Derived Character Attributes/Game Scripting Variables/"
CAN = "Common Objects and Scripts/Playtest/Turn Probe Arm"
NAMES = ["Bishop Diego", "Cervantes", "Cortes", "Cortes with arm", "Darsh", "Distressed Sailor", "Fang", "Goblin Girl",
         "Goblin Grumdjum", "Golem", "Grace", "Joan of Arc", "Knight of Saladin", "Lost Knight", "Sir Roger Templeton",
         "Trapped Conquistador"]
DESC = {
    "Fixt Probe GoToCombat": "Turn probe: sum of 2^i for each companion i that received GoToCombat.",
    "Fixt Probe Enemy": "Turn probe: sum of 2^i for each companion i first seen carrying Enemy.",
    "Fixt Probe Left": "Turn probe: sum of 2^i for each companion i first seen with neither Companion nor Player Friend.",
    "Fixt Probe Reported": "Turn probe, on the companion: 1 once its category change has been reported.",
    "Fixt Probe Armed": "Turn probe, on the companion: 1 once the probe is attached.",
}


def attr_file(name):
    return ("CDerivedCharacterAttribute\n{\nExpression=CConstant\n{\nConstant Value=0\n}\nShort Name=%s\nLong Name=%s\n"
            "Description=%s\nMinimum Value=No Minimum\nMaximum Value=No Maximum\nAllow Modification By Fractional Amounts=1\n"
            "Display In Attributes Window=0\nPosition=0,0\nDisplay In Character Creation Summary=0\n"
            "Character Creation Summary Sort Order=0\nDisplay Some Other Place=0\nInclude in character Import and Export=1\n}\n"
            % (name, name, DESC[name]))


def add(var, amount, who):
    return ("CAddCharacterModifierToCharacterAction\n{\nModifier Description=\nModification is permanent=0\n"
            "Character to modify=%s\nModifiers=Array\n{\nItem Count=1\nModifier=CCharacterModifierDerivedAttribute\n{\n"
            "Modification Amount=CConstant\n{\nConstant Value=%d\n}\nModification amount is a percent=0\nAllow Accumulation=1\n"
            "Derived character attribute to modify=%s%s\n}\n}\nOPTIONAL Duration=\nExpression Context=%s\n}"
            % (who, amount, VARS, var, who))


def say(text):
    return ("CPrintCombatTextAction\n{\nText to print=%s\nCharacter to show text to=Player1\nEmphasize=1\n"
            "Suppress Duplicates=0\n}" % text)


def multi(actions):
    return "CMultipleActionsAction\n{\nAction=Array\n{\nItem Count=%d\n%s}\n}" % (
        len(actions), "".join("Action=" + a + "\n" for a in actions))


def if_var_zero(var, who, then):
    return ("CIfExpressionAction\n{\nIf Expression=CIsEqualTo\n{\nOperand1=CVariableDerivedCharacterAttribute\n{\n"
            "Character Attribute=%s%s\n}\nOperator=\nOperand2=CConstant\n{\nConstant Value=0\n}\n}\n"
            "Character to get attributes from=%s\nThen=%s\nElse=\n}" % (VARS, var, who, then))


def if_category(who, cat, succeed, fail):
    return ("CConditionalAction\n{\nTry Action=CCheckCategoryAction\n{\nTarget Name=%s\nCategory to check for=%s\n}\n"
            "Succeed Action=%s\nFail Action=%s\nReturn failure if the TryAction failes=0\n}" % (who, cat, succeed, fail))


def watchers(i, n):
    bit = 2 ** i
    on_msg = multi([say("[PROBE] %s was sent into combat." % n), add("Fixt Probe GoToCombat", bit, "Player1")])
    enemy = multi([say("[PROBE] %s is now counted as an enemy." % n), add("Fixt Probe Enemy", bit, "Player1"),
                   add("Fixt Probe Reported", 1, n)])
    left = multi([say("[PROBE] %s has left the party." % n), add("Fixt Probe Left", bit, "Player1"),
                  add("Fixt Probe Reported", 1, n)])
    tick = if_var_zero("Fixt Probe Reported", n, multi([if_category(n, "Enemy", enemy, ""),
                                                         if_category(n, "Companion,Player Friend", "", left)]))
    handler = ("CAddAIAction\n{\nTarget Name=%s\nAI=CHandleMessageAI\n{\nMarked For Deletion=0\nPublisher=\n"
               "Message To Handle=GoToCombat\nAction=%s\n}\nDelay Between Adds=0\n}" % (n, on_msg))
    timer = ("CAddAIAction\n{\nTarget Name=%s\nAI=CRepeatTimerTriggerAI\n{\nMarked For Deletion=0\nPublisher=\nAction=%s\n"
             "Delay Between Actions=1\nPlus or Minus=0\nSeconds Till Next Execute=1\n}\nDelay Between Adds=0\n}" % (n, tick))
    arm = if_var_zero("Fixt Probe Armed", n, multi([handler, timer, add("Fixt Probe Armed", 1, n)]))
    return ("CIfAction\n{\nIf=CCheckExistenceAction\n{\nName To Check For=%s\nDesired Minimum Count=1\n}\n"
            "Then=%s\nElse=\nReturn failure if the If failes=0\n}" % (n, arm))


def indent(text):
    out, depth = [], 0
    for line in text.split("\n"):
        if line == "}":
            depth -= 1
        out.append("\t" * depth + line if line else line)
        if line == "{":
            depth += 1
    assert depth == 0
    return CR.join(out)


def write(rel, text):
    p = KIT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(indent(text).encode("latin-1"))
    print("wrote", rel)


def main():
    body = multi([watchers(i, n) for i, n in enumerate(NAMES)] + [say("Probe armed on every companion here.")])
    write("Resources/" + CAN + ".can", "CCannedObject\n{\nObject=" + body + "\n}\n")
    for v in DESC:
        write("Resources/" + VARS + v + ".DerivedCharacterAttribute", attr_file(v))


if __name__ == "__main__":
    main()
