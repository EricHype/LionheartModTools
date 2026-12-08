"""Walk a conversation without the game: which replies a character is offered, where they lead, what they do.

    python dialogwalk.py <mod root> <tree> [--node ID] [--set FACT ...] [--fresh] [--choose REPLY ...]

`<tree>` is any unique, case-insensitive part of a DialogTree's path ("Joan of Arc", "Amir"). Files are read the
way the game loads them: the mod's copy, else vanilla's (lhcheck.Context).

**Three-valued gates.** A reply's `Requirement=` can and its `Custom Requirement=` tree (they AND) are evaluated
against the facts given. A fact not given is *unknown*, so a gate comes out SHOWN, hidden, or "if <what is left>":
naming only IN 7 tells you whether IN alone decides a reply, and what else it waits on. `--fresh` closes the world
instead: anything not given is a new character's default (zero, absent, never started). The one exception is an
entity check: a map's own parts usually exist from the start, so under --fresh only a `Fixt ...` flag defaults to
absent and any other name stays unknown.

Facts (`--set`, repeatable):

    IN=7  ST=3 ...            attributes (ST PE EN CH IN AG LK)
    Speech=40                 a skill, by its file name
    level=12  money=600  karma=800
    gender=Female  race=Demokin
    Templar Inquisitor Saladin Wielder      a faction rank of 1 (Derived .../Uber Perks/<X> Rank)
    var:Relican Dead=1        any derived attribute or scripting variable, by file name
    perk:Necromancer  trait:Bloody Talons  spirit:Dog  item:Felgnash Sword  item:Wolf Pelt=4
    flag:Fixt herald spoke    an entity that exists (CCheckExistenceAction); noflag:X for one that does not
    quest:Give Cortes a Hand=YJ2T7PXI        current state (an ID, or any part of its journal text)
    quest:X=done  quest:X=failed  quest:X=never

**Walking.** `--choose` takes replies in order, by number as offered (1-based, hidden ones not counted) or by any
part of the reply text, applying each reply's effects (quest states, flags, variables, money, items, perks) before
going on. Effects that leave the conversation -- relays into the map, fights, shops -- are listed, not followed.

What this cannot tell you: anything the engine decides at run time (the map's relays, AI, which entry node the
NPC's click names), and whether the engine evaluates a class the way this file models it. The model for each class
is written next to it; `UNMODELLED` in the output marks a class this does not know, as an unknown.
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dialogtree_format as dtf          # noqa: E402
import lhcheck                           # noqa: E402
import resource_format as rf             # noqa: E402

ATTR = {"ST": "(ST) Strength", "PE": "(PE) Perception", "EN": "(EN) Endurance", "CH": "(CH) Charisma",
        "IN": "(IN) Intelligence", "AG": "(AG) Agility", "LK": "(LK) Luck", "LU": "(LK) Luck"}
FACTIONS = {"templar": "Templar Rank", "inquisitor": "Inquisition Rank", "inquisition": "Inquisition Rank",
            "saladin": "Saladin Rank", "wielder": "Wielder Rank"}


def base(path: str) -> str:
    """The file name a game path ends in, lowercased: how every fact is keyed."""
    return path.replace("\\", "/").rsplit("/", 1)[-1].strip().lower()


# ---------------------------------------------------------------- three-valued logic
@dataclass(frozen=True)
class Cond:
    """What a gate still waits on, as readable text. Never True or False: those are plain bools."""
    text: str


def _negates(a, b):
    return a.text == "not (%s)" % b.text or b.text == "not (%s)" % a.text


def AND(a, b):
    if a is False or b is False:
        return False
    if a is True:
        return b
    if b is True:
        return a
    if a == b:
        return a
    if _negates(a, b):
        return False
    return Cond("%s and %s" % (a.text, b.text))


def OR(a, b):
    if a is True or b is True:
        return True
    if a is False:
        return b
    if b is False:
        return a
    if a == b:
        return a
    if _negates(a, b):
        return True
    return Cond("(%s or %s)" % (a.text, b.text))


def NOT(a):
    if isinstance(a, bool):
        return not a
    return Cond("not (%s)" % a.text)


@dataclass(frozen=True)
class Unknown:
    """A number this character's facts do not give."""
    name: str


# ---------------------------------------------------------------- the character
@dataclass
class State:
    closed: bool = False                 # --fresh: what is not given is a new character's default
    gender: str | None = None
    race: str | None = None
    numbers: dict = field(default_factory=dict)      # attribute / skill / derived base name -> value; "level", "money"
    perks: set = field(default_factory=set)
    traits: set = field(default_factory=set)
    spirit: str | None = None
    items: dict = field(default_factory=dict)        # item base name -> count
    flags: dict = field(default_factory=dict)        # entity name (lower) -> True (exists) / False (does not)
    quests: dict = field(default_factory=dict)       # quest base name -> {"state", "ever": set, "done", "failed"}

    def copy(self) -> "State":
        import copy
        return copy.deepcopy(self)

    def number(self, key: str, label: str):
        if key in self.numbers:
            return self.numbers[key]
        return 0 if self.closed else Unknown(label)

    def quest(self, name: str):
        q = self.quests.get(base(name))
        if q is None and self.closed:
            return {"state": None, "ever": set(), "done": False, "failed": False}
        return q


def parse_facts(facts: list[str], quest_ids, closed=False) -> State:
    """--set strings to a State. quest_ids(quest base name, text) resolves a state given by journal text."""
    s = State(closed=closed)
    for f in facts:
        key, eq, val = f.partition("=")
        k = key.strip()
        kl = k.lower()
        if kl in FACTIONS and not eq:
            s.numbers[FACTIONS[kl].lower()] = 1
        elif k.upper() in ATTR and eq:
            s.numbers[ATTR[k.upper()].lower()] = float(val)
        elif kl in ("level", "money", "karma") and eq:
            s.numbers[kl] = float(val)
        elif kl == "gender":
            s.gender = val.strip().lower()
        elif kl == "race":
            s.race = val.strip().lower()
        elif kl.startswith("var:"):
            s.numbers[k[4:].strip().lower()] = float(val or 1)
        elif kl.startswith("perk:"):
            s.perks.add(k[5:].strip().lower())
        elif kl.startswith("trait:"):
            s.traits.add(k[6:].strip().lower())
        elif kl.startswith("spirit:"):
            s.spirit = k[7:].strip().lower()
        elif kl.startswith("item:"):
            s.items[k[5:].strip().lower()] = int(val or 1)
        elif kl.startswith("flag:"):
            s.flags[k[5:].strip().lower()] = True
        elif kl.startswith("noflag:"):
            s.flags[k[7:].strip().lower()] = False
        elif kl.startswith("quest:"):
            q = k[6:].strip().lower()
            v = val.strip()
            if v.lower() == "never":
                s.quests[q] = {"state": None, "ever": set(), "done": False, "failed": False}
            elif v.lower() in ("done", "completed"):
                s.quests[q] = {"state": None, "ever": set(), "done": True, "failed": False}
            elif v.lower() == "failed":
                s.quests[q] = {"state": None, "ever": set(), "done": False, "failed": True}
            else:
                sid = quest_ids(q, v)
                s.quests[q] = {"state": sid, "ever": {sid}, "done": False, "failed": False}
        elif eq:                                         # a skill or any other number, by file name
            s.numbers[kl] = float(val)
        else:
            raise SystemExit("cannot read fact %r -- see --help" % f)
    return s


# ---------------------------------------------------------------- the game's files
class Game:
    def __init__(self, root, vanilla=None):
        self.ctx = lhcheck.Context(root, vanilla=vanilla)
        names = set(self.ctx.names)
        for p in self.ctx.root.rglob("*"):
            if p.is_file():
                names.add(p.relative_to(self.ctx.root).as_posix())
        self.names = sorted(names)
        self.lower = {n.lower(): n for n in self.names}
        self.reqcans = {}
        for n in self.names:
            if n.lower().endswith(".can") and "/requirements/" in n.lower():
                self.reqcans.setdefault(base(n)[:-4], n)
        self._parsed = {}
        self._quests = {}

    def read(self, rel: str) -> str:
        real = self.lower.get(rel.lower(), rel)
        return self.ctx.read(real)

    def exists(self, rel: str) -> bool:
        return rel.lower() in self.lower

    def tree_path(self, part: str) -> str:
        hits = [n for n in self.names if n.lower().endswith(".dialogtree") and part.lower() in n.lower()]
        exact = [n for n in hits if base(n)[:-len(".dialogtree")] == part.lower()]
        if len(exact) == 1:
            return exact[0]
        if len(hits) != 1:
            raise SystemExit("%d DialogTrees match %r%s" % (len(hits), part, (": " + "; ".join(hits[:12])) if hits else ""))
        return hits[0]

    def tree(self, part: str) -> dtf.DialogTree:
        p = self.tree_path(part)
        return dtf.parse(self.read(p), Path(p))

    def can_object(self, rel_no_ext: str):
        """A CCannedObject's Object, from a path without Resources/ or .can."""
        key = ("can", rel_no_ext.lower())
        if key not in self._parsed:
            p = "Resources/" + rel_no_ext + ".can"
            obj = None
            if self.exists(p):
                node = rf.parse_resource_text(self.read(p))
                obj = node.get("Object") or node.get("Action")
                obj = obj if isinstance(obj, rf.ResourceNode) else None
            self._parsed[key] = obj
        return self._parsed[key]

    def requirement_can(self, name: str):
        """The can's Object; None if no can has that name; "" if the can exists with an empty Object (vanilla ships
        eight such Pablo and Duke gates, and what the engine makes of an empty gate is unmeasured)."""
        n = self.reqcans.get(name.strip().lower())
        if n is None:
            return None
        obj = self.can_object(n[len("Resources/"):-len(".can")])
        return "" if obj is None else obj

    def quest_def(self, quest_path: str):
        """{"name", "states": [(id, text)]} for a quest path as a reply names it."""
        key = quest_path.lower()
        if key not in self._quests:
            p = "Resources/" + quest_path + ".Quest.txt"
            q = {"name": base(quest_path), "states": []}
            if self.exists(p):
                t = self.read(p)
                q["name"] = (re.search(r"Name=([^\r\n]*)", t) or [None, base(quest_path)])[1]
                q["states"] = re.findall(r"Text=([^\r\n]*)\r?\n\s*ID=([^\r\n]*)", t)
                q["states"] = [(i.strip(), x) for x, i in q["states"]]
            self._quests[key] = q
        return self._quests[key]

    def quest_by_base(self, qbase: str):
        hits = [n for n in self.names if n.lower().endswith(".quest.txt") and base(n)[:-len(".quest.txt")] == qbase]
        return self.quest_def(hits[0][len("Resources/"):-len(".Quest.txt")]) if hits else None

    def quest_state_id(self, qbase: str, given: str) -> str:
        q = self.quest_by_base(qbase)
        if q is None:
            raise SystemExit("no quest named %r" % qbase)
        for sid, text in q["states"]:
            if sid.lower() == given.lower():
                return sid
        hits = [sid for sid, text in q["states"] if given.lower() in text.lower()]
        if len(hits) != 1:
            raise SystemExit("%d states of %r match %r" % (len(hits), qbase, given))
        return hits[0]

    def state_label(self, quest_path: str, sid: str) -> str:
        for i, text in self.quest_def(quest_path)["states"]:
            if i == sid:
                return "%s: %s" % (sid, text[:70] + ("..." if len(text) > 70 else ""))
        return sid


def block_node(entry_block: list[str], cls: str):
    return rf.parse_resource_text(cls + "\r\n" + "\r\n".join(entry_block) + "\r\n")


# ---------------------------------------------------------------- gates
class Evaluator:
    def __init__(self, game: Game, state: State):
        self.g = game
        self.s = state

    def children(self, node):
        """The objects under a field that may be one object or an Array of them."""
        out = []
        for k, v in node.fields:
            if isinstance(v, rf.ResourceNode):
                if v.type_name == "Array":
                    out.extend(v.items())
                else:
                    out.append(v)
        return out

    def field_nodes(self, node, key):
        v = node.get(key)
        if not isinstance(v, rf.ResourceNode):
            return []
        return v.items() if v.type_name == "Array" else [v]

    def values(self, node, key):
        """Every value of `key` in node or its Arrays (e.g. Acceptable Race inside Acceptable Races)."""
        out = [v for k, v in node.fields if k == key and isinstance(v, str)]
        for k, v in node.fields:
            if isinstance(v, rf.ResourceNode) and v.type_name == "Array":
                out += [x for kk, x in v.fields if kk == key and isinstance(x, str)]
        return out

    # numbers
    def num(self, node):
        if not isinstance(node, rf.ResourceNode):
            return float(node) if isinstance(node, str) and re.fullmatch(r"-?[\d.]+", node.strip()) else Unknown("?")
        c = node.type_name
        if c == "CConstant":
            return float(node.get("Constant Value") or 0)
        if c == "CVariableSkill":
            return self.s.number(base(node.get("Skill") or ""), base(node.get("Skill") or "?").title())
        if c in ("CVariableCharacterAttribute", "CVariableDerivedCharacterAttribute"):
            a = node.get("Character Attribute") or ""
            return self.s.number(base(a), a.rsplit("/", 1)[-1])
        if c == "CVariableCharacterLevel":
            return self.s.number("level", "level")
        if c == "CExpressionManaRemaining":
            return self.s.number("mana", "mana")
        return Unknown("UNMODELLED %s" % c)

    def compare(self, node, op, sym):
        a = self.num(node.get("Operand1"))
        b = self.num(node.get("Operand2"))
        if isinstance(a, Unknown) or isinstance(b, Unknown):
            fa = a.name if isinstance(a, Unknown) else ("%g" % a)
            fb = b.name if isinstance(b, Unknown) else ("%g" % b)
            return Cond("%s %s %s" % (fa, sym, fb))
        return op(a, b)

    def quest_leaf(self, node, what):
        qp = node.get("Quest") or ""
        q = self.s.quest(qp)
        name = self.g.quest_def(qp)["name"]
        sid = (node.get("State") or "").strip()
        if what == "current":
            label = "quest '%s' is at %s" % (name, self.g.state_label(qp, sid))
            return Cond(label) if q is None else q["state"] == sid
        if what == "state ever":
            label = "quest '%s' has reached %s" % (name, self.g.state_label(qp, sid))
            return Cond(label) if q is None else sid in q["ever"]
        if what == "ever":
            return Cond("quest '%s' was started" % name) if q is None else bool(q["ever"] or q["done"] or q["failed"])
        if what == "done":
            return Cond("quest '%s' is complete" % name) if q is None else q["done"]
        if what == "failed":
            return Cond("quest '%s' failed" % name) if q is None else q["failed"]
        if what == "open":
            return Cond("quest '%s' can still be completed" % name) if q is None else not (q["done"] or q["failed"])

    def truth(self, node):
        """True, False, or a Cond. Each branch is the model of one engine class."""
        if node is None or isinstance(node, str):      # an empty field (If=, Then=) holds "", not an object
            return True
        c = node.type_name
        s = self.s
        # logic
        if c == "CAND":
            return AND(self.truth(node.get("Operand1")), self.truth(node.get("Operand2")))
        if c == "COR":
            return OR(self.truth(node.get("Operand1")), self.truth(node.get("Operand2")))
        if c in ("CAndAction", "COrAction"):
            acc = c == "CAndAction"
            for ch in self.field_nodes(node, "Action"):
                acc = AND(acc, self.truth(ch)) if c == "CAndAction" else OR(acc, self.truth(ch))
            return acc
        if c in ("CExpressionNot",):
            return NOT(self.truth(node.get("Operand1")))
        if c == "CNotAction":
            return NOT(self.truth(node.get("Action")))
        if c == "CActionExpression":
            return self.truth(node.get("Action"))
        if c == "CExpressionAction":
            return self.truth(node.get("Expression"))
        if c in ("CUseCannedExpressionExpression", "CUseCannedExpression"):
            ref = node.get("Canned Expression") or node.get("Canned Object") or ""
            obj = self.g.can_object(ref)
            return Cond("UNRESOLVED can %s" % ref) if obj is None else self.truth(obj)
        if c == "CSucceedAction":
            return True
        if c == "CFailAction":
            return False
        if c == "CIfAction":
            # an If returns the Then's result; when the If fails it runs Else and returns failure if asked to
            cond = self.truth(node.get("If"))
            then = self.truth(node.get("Then")) if node.get("Then") is not None else True
            fail_flag = (node.get("Return failure if the If failes") or "1").strip() == "1"
            els = False if fail_flag else (self.truth(node.get("Else")) if node.get("Else") is not None else True)
            return OR(AND(cond, then), AND(NOT(cond), els))
        if c == "CMultipleActionsAction":
            acc = True
            for ch in self.field_nodes(node, "Action"):
                acc = AND(acc, self.truth(ch))
            return acc
        # comparisons
        ops = {"CIsGreaterThan": (lambda a, b: a > b, ">"), "CIsGreaterThanOrEqual": (lambda a, b: a >= b, ">="),
               "CIsLessThan": (lambda a, b: a < b, "<"), "CIsLessThanOrEqual": (lambda a, b: a <= b, "<="),
               "CIsEqualTo": (lambda a, b: a == b, "=="), "CIsNotEqualTo": (lambda a, b: a != b, "!=")}
        if c in ops:
            return self.compare(node, *ops[c])
        # the character
        if c == "CIsGender":
            want = {v.strip().lower() for v in self.values(node, "Acceptable Gender")}
            return Cond("gender is " + "/".join(sorted(want))) if s.gender is None else s.gender in want
        if c == "CIsRace":
            want = {base(v) for v in self.values(node, "Acceptable Race")}
            return Cond("race is " + "/".join(sorted(want))) if s.race is None else s.race in want
        if c == "CHasPerkExpression":
            want = [base(v) for v in self.values(node, "Perk To Check For")]
            if s.closed or any(w in s.perks for w in want):
                return any(w in s.perks for w in want)
            return Cond("has perk " + " or ".join(want))
        if c == "CHasTrait":
            want = [base(v) for v in self.values(node, "Trait To Check For")]
            if s.closed or any(w in s.traits for w in want):
                return any(w in s.traits for w in want)
            return Cond("has trait " + " or ".join(want))
        if c == "CHasSpirit":
            want = {base(v) for v in self.values(node, "Spirit")} or {base(v) for v in self.values(node, "Spirit To Check For")}
            if s.spirit is None and not s.closed:
                return Cond("spirit is " + "/".join(sorted(want)))
            return s.spirit in want
        if c == "CActionCheckForInventoryItem":
            item = base(node.get("Inventory Item To Check For") or "")
            if item in s.items:
                return s.items[item] > 0
            return False if s.closed else Cond("carries " + item)
        if c == "CHasMoneyAction":
            need = float(node.get("Value to check for") or 0)
            m = s.number("money", "money")
            return Cond("money >= %g" % need) if isinstance(m, Unknown) else m >= need
        if c in ("CCheckExistenceAction", "CIsAliveAction"):
            name = (node.get("Name To Check For") or "").strip()
            v = s.flags.get(name.lower())
            if v is None:
                return False if s.closed and name.lower().startswith("fixt ") else Cond("'%s' %s" % (name, "exists" if c == "CCheckExistenceAction" else "is alive"))
            return v
        # quests
        if c == "CIsQuestStateTheCurrentStateAction":
            return self.quest_leaf(node, "current")
        if c == "CWasQuestStateActivatedAction":
            return self.quest_leaf(node, "state ever")
        if c == "CWasQuestEverActivatedAction":
            return self.quest_leaf(node, "ever")
        if c == "CIsQuestCompletedAction":
            return self.quest_leaf(node, "done")
        if c == "CIsQuestFailedAction":
            return self.quest_leaf(node, "failed")
        if c == "CIsQuestStillCompleatableAction":
            return self.quest_leaf(node, "open")
        return Cond("UNMODELLED %s" % c)

    def reply_gate(self, reply: dtf.Reply):
        req = reply.requirement.strip()
        g = True
        if req and req != "!None":
            obj = self.g.requirement_can(req)
            if obj is None:
                g = Cond("UNRESOLVED requirement %r" % req)
            elif obj == "":
                g = Cond("EMPTY requirement can %r (what the engine does with it is unmeasured)" % req)
            else:
                g = self.truth(obj)
            if isinstance(g, Cond):
                g = Cond("[%s] %s" % (req, g.text)) if not g.text.startswith(("UNRESOLVED", "EMPTY")) else g
        block = reply.block_for("Custom Requirement")
        if block:
            cls = reply._get("Custom Requirement")
            g = AND(g, self.truth(block_node(block, cls)))
        return g


# ---------------------------------------------------------------- effects
class Effects:
    """Walk a reply's Custom Action: apply what changes the character, describe everything."""

    def __init__(self, game: Game, state: State):
        self.g = game
        self.s = state
        self.ev = Evaluator(game, state)
        self.lines: list[str] = []
        self.sure: list[bool] = []       # per line: does it certainly happen, or only under an undecided condition
        self._cur = True

    def say(self, depth, text):
        self.lines.append("  " * depth + text)
        self.sure.append(self._cur)

    def run(self, node, depth=0, apply=True, sure=None):
        """apply=False: described, not applied to this character's state (an undecided If, another map).
        sure: does it certainly happen when the reply is taken -- False under an undecided If, but True for an action
        sent into another map, which happens though it changes nothing here. Defaults to apply."""
        prev, self._cur = self._cur, (apply if sure is None else sure) and self._cur
        try:
            self._run(node, depth, apply)
        finally:
            self._cur = prev

    def _run(self, node, depth=0, apply=True):
        if node is None or isinstance(node, str):
            return
        c = node.type_name
        s, g = self.s, self.g
        if c in ("CMultipleActionsAction",):
            for ch in self.ev.field_nodes(node, "Action"):
                self.run(ch, depth, apply)
        elif c == "CDelayAction":
            self.say(depth, "after %ss:" % (node.get("Delay") or "?"))
            self.run(node.get("Next Action"), depth + 1, apply)
        elif c in ("CIfAction", "CConditionalAction", "CIfExpressionAction"):
            # CIfAction: If/Then/Else. CIfExpressionAction: the condition is `If Expression`. CConditionalAction:
            # runs `Try Action` as its condition, then `Succeed Action` or `Fail Action`. Reading only If/Then/Else
            # made CIfExpressionAction always take Then and CConditionalAction vanish (found by the 0.99.x checks).
            if c == "CConditionalAction":
                cond = self.ev.truth(node.get("Try Action"))
                then, els = node.get("Succeed Action"), node.get("Fail Action")
            else:
                cond = self.ev.truth(node.get("If Expression") if c == "CIfExpressionAction" else node.get("If"))
                then, els = node.get("Then"), node.get("Else")
            if isinstance(then, str):
                then = None
            if isinstance(els, str):
                els = None
            if cond is True:
                self.run(then, depth, apply)
            elif cond is False:
                self.run(els, depth, apply)
            else:
                self.say(depth, "if %s:" % cond.text)
                a = len(self.lines)
                self.run(then, depth + 1, False)
                b = len(self.lines)
                if els is not None:
                    self.say(depth, "else:")
                    self.run(els, depth + 1, False)
                # an effect both branches have happens either way (Rakeb's buy opens the shop, restocked or not)
                both = {x.strip() for x in self.lines[a:b]} & {x.strip() for x in self.lines[b + 1:]}
                for i in range(a, len(self.lines)):
                    if self.lines[i].strip() in both:
                        self.sure[i] = self._cur
        elif c == "CUseCannedActionAction":
            ref = node.get("Canned Object") or node.get("Canned Action") or node.get("Canned Expression") or ""
            obj = g.can_object(ref) if ref else None
            self.say(depth, "canned action %s%s" % (ref.rsplit("/", 1)[-1] or "?", "" if obj is not None else "  (UNRESOLVED)"))
            self.run(obj, depth + 1, apply)
        elif c == "CPrintCombatTextAction":
            self.say(depth, "combat log: \"%s\"" % ((node.get("Text to print") or node.get("Text") or "").strip()))
        elif c == "CDisplayDialogTreeAction":
            self.say(depth, "opens %s / %s" % ((node.get("Dialog Tree File") or node.get("Dialog Tree") or "?").rsplit("/", 1)[-1],
                                               (node.get("Node ID") or "").strip()))
        elif c == "CForEachPlayerAction":
            self.run(node.get("Action"), depth, apply)
        elif c == "CActivateQuestStateAction":
            qp, sid = node.get("Quest") or "", (node.get("State") or "").strip()
            self.say(depth, "quest '%s' -> %s" % (g.quest_def(qp)["name"], g.state_label(qp, sid)))
            if apply:
                q = s.quests.setdefault(base(qp), {"state": None, "ever": set(), "done": False, "failed": False})
                q["state"] = sid
                q["ever"].add(sid)
        elif c == "CSetQuestSatusToCompletedAction":
            qp = node.get("Quest") or ""
            self.say(depth, "quest '%s' COMPLETED" % g.quest_def(qp)["name"])
            if apply:
                s.quests.setdefault(base(qp), {"state": None, "ever": set(), "done": False, "failed": False})["done"] = True
        elif c == "CSetQuestSatusToFailedIfActiveAction":
            qp = node.get("Quest") or ""
            self.say(depth, "quest '%s' FAILED (if active)" % g.quest_def(qp)["name"])
            if apply and base(qp) in s.quests:
                s.quests[base(qp)]["failed"] = True
        elif c in ("CActivateAction", "CDeactivateAction", "CDeleteAction"):
            t = (node.get("Target Name") or "").strip()
            verb = {"CActivateAction": "activate", "CDeactivateAction": "deactivate", "CDeleteAction": "delete"}[c]
            self.say(depth, "%s '%s'" % (verb, t))
            if apply:
                for one in [x.strip() for x in t.split(",") if x.strip()]:
                    s.flags[one.lower()] = c == "CActivateAction"
        elif c == "CAddCharacterModifierToCharacterAction":
            for m in self.ev.field_nodes(node, "Modifiers"):
                attr = (m.get("Derived character attribute to modify") or m.get("Character attribute to modify")
                        or m.get("Skill to modify") or m.get("Character Attribute") or "?")
                amt = m.get("Modification Amount")
                val = self.ev.num(amt) if isinstance(amt, rf.ResourceNode) else Unknown("?")
                perm = (m.get("Modification is permanent") or "").strip()
                acc = (m.get("Allow Accumulation") or "").strip()
                note = "  ** permanent=1 with Allow Accumulation=0: the engine never records this write" if (perm, acc) == ("1", "0") else ""
                self.say(depth, "%s += %s on %s%s" % (attr.rsplit("/", 1)[-1], val.name if isinstance(val, Unknown) else "%g" % val,
                                                     node.get("Character to modify") or "?", note))
                if apply and not isinstance(val, Unknown) and not note:
                    if base(attr) not in s.numbers and not s.closed:
                        continue                 # unknown plus anything is still unknown; name the variable to decide it
                    cur = s.numbers.get(base(attr), 0)
                    # Allow Accumulation=0: the modifier does not stack, so a second write leaves one instance
                    s.numbers[base(attr)] = cur + val if acc != "0" else max(cur, val)
        elif c == "CGiveExperiencePointsToAllPlayersAction":
            self.say(depth, "XP +%s (from '%s')" % (node.get("Experience Points To Add") or "?", (node.get("Get XP Frome") or "").strip()))
        elif c == "CGiveMoneyToAllPlayersAction":
            v = node.get("Value to give")
            amt = self.ev.num(v) if isinstance(v, rf.ResourceNode) else float(v or 0)
            self.say(depth, "gold +%s" % (amt.name if isinstance(amt, Unknown) else "%g" % amt))
            if apply and not isinstance(amt, Unknown) and "money" in s.numbers:
                s.numbers["money"] += amt
        elif c == "CTakeMoneyAction":
            v = node.get("Value to take") or node.get("Amount")
            self.say(depth, "gold -%s" % (v if isinstance(v, str) else "?"))
            if apply and isinstance(v, str) and "money" in s.numbers:
                s.numbers["money"] -= float(v)
        elif c == "CActionGiveStandardInventoryItem":
            it = node.get("Inventory Item To Give") or node.get("Item") or "?"
            self.say(depth, "gives item %s" % base(it))
            if apply:
                s.items[base(it)] = s.items.get(base(it), 0) + 1
        elif c == "CActionRemoveInventoryItem":
            it = node.get("Inventory Item To remove") or "?"
            self.say(depth, "takes item %s" % base(it))
            if apply and base(it) in s.items:
                s.items[base(it)] = max(0, s.items[base(it)] - 1)
        elif c == "CGiveCharacterPerkAction":
            for v in self.ev.values(node, "Perk") + self.ev.values(node, "Perk To Give") + self.ev.values(node, "Perk to give"):
                self.say(depth, "perk %s" % base(v))
                if apply:
                    s.perks.add(base(v))
        elif c == "CGiveCharacterTraitAction":
            for v in self.ev.values(node, "Trait") + self.ev.values(node, "Trait To Give") + self.ev.values(node, "Trait to give"):
                self.say(depth, "trait %s" % base(v))
                if apply:
                    s.traits.add(base(v))
        elif c == "CTriggerRelayAction":
            self.say(depth, "relay '%s' (runs in the map)" % (node.get("Relay Name") or "").strip())
        elif c == "CGoToCombatAction":
            self.say(depth, "FIGHT: '%s' turns on you" % (node.get("Enemy Name") or node.get("Target Name") or "?").strip())
        elif c == "CDisplayMerchantWindowAction":
            self.say(depth, "opens the shop")
        elif c == "CSetCompanionAction":
            self.say(depth, "companion joins: %s" % (node.get("Companion") or node.get("Target Name") or "?").strip())
        elif c == "CReleaseCompanionAction":
            self.say(depth, "companion leaves: %s" % (node.get("Companion To Release") or "?").strip())
        elif c == "CDisplayDialogBalloonAction":
            self.say(depth, "balloon: %s / %s" % ((node.get("Dialog Tree File") or "").rsplit("/", 1)[-1], node.get("Node ID") or ""))
        elif c == "COtherMapAction":
            self.say(depth, "in map %s:" % (node.get("Other Map Name") or "?"))
            self.run(node.get("Action"), depth + 1, False, sure=True)     # happens, but not to this map's state
        elif c in ("CTeleportAction", "CRelocateAction"):
            self.say(depth, "teleport to %s / %s" % (node.get("New Map Name") or "", node.get("New Location") or ""))
        elif c == "CSetQuestSatusToFailedAction":
            qp = node.get("Quest") or ""
            self.say(depth, "quest '%s' FAILED" % g.quest_def(qp)["name"])
            if apply:
                s.quests.setdefault(base(qp), {"state": None, "ever": set(), "done": False, "failed": False})["failed"] = True
        elif c in ("CSucceedAction", "CFailAction"):
            pass
        else:
            # everything else is described, not modelled: presentation (sound, fades, cameras), AI, and the rest
            label = re.sub(r"(?<!^)(?=[A-Z])", " ", c[1:]).replace(" Action", "").lower()
            target = next((v.strip() for k, v in node.fields if isinstance(v, str) and v.strip() and k in
                           ("Target Name", "Who To Switch", "Character to modify", "Companion Name", "Quest", "Item",
                            "New Level", "Level", "Race", "Faction", "Amount", "Value to give")), "")
            self.say(depth, label + (": " + target if target else ""))


# ---------------------------------------------------------------- walking
@dataclass
class Offered:
    reply: dtf.Reply
    gate: object            # True / False / Cond
    effects: list
    sure: list              # per effect line: True when it certainly happens if this reply is taken
    index: int | None       # 1-based among the replies shown, None if hidden or undecided


def offer(game: Game, node: dtf.Node, state: State) -> list[Offered]:
    ev = Evaluator(game, state)
    out, n = [], 0
    for r in node.replies:
        gate = ev.reply_gate(r)
        fx = Effects(game, state.copy())
        blk = r.block_for("Custom Action")
        if blk:
            fx.run(block_node(blk, r._get("Custom Action")), apply=True)     # on a copy: only to know what is certain
        idx = None
        if gate is True and r.text.strip():      # a blank reply draws no row, so it takes no number
            n += 1
            idx = n
        out.append(Offered(r, gate, fx.lines, fx.sure, idx))
    return out


def apply_reply(game: Game, reply: dtf.Reply, state: State) -> list[str]:
    fx = Effects(game, state)
    blk = reply.block_for("Custom Action")
    if blk:
        fx.run(block_node(blk, reply._get("Custom Action")), apply=True)
    return fx.lines


def show(game, tree, node, state, out=print):
    out("== %s" % node.node_id)
    out("   \"%s\"" % (node.text[:300] + ("..." if len(node.text) > 300 else "")))
    offered = offer(game, node, state)
    if not offered:
        out("   (no replies: the conversation ends here, or this is a balloon)")
    for o in offered:
        r = o.reply
        if o.gate is True:
            tag = "%2d." % o.index if o.index else " > "     # a shown blank reply draws no row
        elif o.gate is False:
            tag = " --"
        else:
            tag = " ? "
        text = r.text if r.text.strip() else "(blank: auto-advance)" if r.is_default else "(blank)"
        go = ("-> " + r.goto) if r.goto else "-> END"
        out("   %s %s  %s" % (tag, text, go))
        if isinstance(o.gate, Cond):
            out("         if %s" % o.gate.text)
        elif o.gate is False and (r.requirement.strip() not in ("", "!None") or r.block_for("Custom Requirement")):
            out("         hidden: %s" % (r.requirement.strip() if r.requirement.strip() != "!None" else "custom requirement"))
        for line in o.effects:
            out("         * " + line)
    return offered


def pick(offered: list[Offered], want: str) -> Offered:
    if want.lower() == "auto":
        # a blank reply carrying Is Default Reply advances on its own; taken here as the first whose gate holds,
        # in file order (an earlier undecided one could be the one taken, so that refuses rather than guesses)
        for o in offered:
            if o.reply.text.strip() or not o.reply.is_default or o.gate is False:
                continue
            if o.gate is not True:
                raise SystemExit("auto-advance: the blank reply to %r is undecided (if %s)" % (o.reply.goto, o.gate.text))
            return o
        raise SystemExit("auto-advance: no blank default reply is shown here")
    if want.isdigit():
        hits = [o for o in offered if o.index == int(want)]
    else:
        hits = [o for o in offered if want.lower() in o.reply.text.lower() and o.gate is not False]
    if len(hits) != 1:
        raise SystemExit("reply %r: %d match among those offered" % (want, len(hits)))
    if hits[0].gate is not True:
        print("   (taking a reply whose gate is undecided: if %s)" % hits[0].gate.text)
    return hits[0]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=__doc__.split("\n\n", 2)[2])
    ap.add_argument("root", help="the mod's files folder (the one holding Resources/)")
    ap.add_argument("tree", help="any unique part of the DialogTree's path")
    ap.add_argument("--node", help="node to start at (default: the tree's first node)")
    ap.add_argument("--set", nargs="*", default=[], dest="facts", action="extend", help="facts about the character")
    ap.add_argument("--fresh", action="store_true", help="anything not given is a new character's default")
    ap.add_argument("--choose", nargs="*", default=[], help="replies to take, by number offered or text")
    ap.add_argument("--vanilla", help="data.dat (default: lhcheck's)")
    a = ap.parse_args(argv)
    game = Game(a.root, a.vanilla)
    tree = game.tree(a.tree)
    print("tree: %s" % tree.path)
    state = parse_facts(a.facts, game.quest_state_id, a.fresh)
    node = tree.node_by_id(a.node) if a.node else tree.nodes[0]
    if node is None:
        raise SystemExit("no node %r" % a.node)
    offered = show(game, tree, node, state)
    for want in a.choose:
        o = pick(offered, want)
        print("\n>> %s" % o.reply.text)
        for line in apply_reply(game, o.reply, state):
            print("   * " + line)
        if not o.reply.goto:
            print("== END")
            return 0
        node = tree.node_by_id(o.reply.goto)
        if node is None:
            raise SystemExit("reply goes to %r, which is not in the tree" % o.reply.goto)
        offered = show(game, tree, node, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
