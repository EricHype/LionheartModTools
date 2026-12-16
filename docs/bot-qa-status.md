# Bot QA status, 2026-12-14

Where the play bot stands after the save-row work on Fixt 0.99.64, and what comes next. The method is in
[bot-qa.md](bot-qa.md). The goal is the bot playing through the game unattended; this is step 1 of six (set-up
orders), proven on the save rows the bot could not reach before.

## What works now

| Capability | Where | Proven by |
|---|---|---|
| **Bot orders**: set-up steps run from any companion's kit menu | `bot_orders.py`, `mods/playtest-kit/build_orders.py`, `bot_qa.order` | every run below |
| Teleport beside any named creature, across maps | `near(map, name)` | Galileo, Sahar, the troll chief, Amir |
| Give an item | `give(item)` | TH8: the hide arrived |
| Kill a creature by script | `kill(name)` | TH8: the chief died, the hide dropped |
| Strip a creature's armor (-95%) so blows land | `expose(name)` | Sahar: 17 misses before, steady hits after |
| Take a creature down to a few HP | `weaken(name, leave)` | **half**: Sahar survived it, but at about 28 of 165 HP, not 5 |
| A batch that survives a stop | `bot_qa.batch` | progress in `playbot_shots/batch_NAME.json`; a rerun skips finished rows; it waits up to an hour for memory |
| Attacks wait out a companion standing beside the target | `bot_qa._target_now` | the troll chief runs no longer gave up |

Untested constructors: `gold`, `quest_state`, `quest_done`, `quest_failed`, `var`, `modify` on the player, `activate`,
`relay`.

## QA rows the bot settled

You can skip these in manual testing.

| Row | Result | Evidence |
|---|---|---|
| PK11 | pass | killing Amir granted FACTION Saladin Killer |
| FB7 | pass | Fang's stance reads 2 after a save and reload |
| HV1, HV2 | pass | one line per group, "Not a scratch on me." at full health. The row text predates the damage and speed lines, so update it |
| KM1 | pass | karma -100 on the first blow at Sahar (-2935 to -3035), and "truce broken" fired |
| KM2 | pass | no further karma loss through about 10 hits and her death |
| TR7 | pass | Sahar's ring kept after the truce broke |
| MA6 | pass | Sahar killed, no journal change |
| TH8 | pass | holding a hide, killing the chief gave a second one |
| LT12 | pass, from TH8 | the kill delivered the hide; LT12's own run failed in set-up |
| DN7 (Warrens Khan), DN16, DN17 | pass, save only | the save shows "Goblin Khan", "Sir Jorge", "Knight Templar"; no blow landed, so no log line yet |

From earlier saves (before this work): CS7, HH12, HH55, H8, NR1, PK5, PK9, PK14, FN10, TH5, LU13, BU61, MF8, S1, FN14,
GB16 pass; SP8, E3, TR9, EB18, G11 partly settled.

## Found, for you to look at

* **DN6 is a stale row, not a fail.** The Mine Foreman's can is named "Goblin Striker" and the log prints the can's
  name, which Fixt's test route already notes (0.60.3: "a hat goblin logs Goblin Striker"). The row's "Mongol Goblin
  Officer" predates that finding.
* **Duplicate perks.** Goblin Chum and Goblin Champion are each held twice, which started between beforemachiavelli
  and beforenecro, on the dark Wielder path. "Fernand learns Dodger." also printed twice when Fang's menu opened.
* **LD13, possible fail.** "Convince DaVinci to Join the Dark Wielders" is still active, if you reported to Relican.

## Not settled

| Row | Why | What would settle it |
|---|---|---|
| DN10 | Leonardo is not in the Gate District at this point in the save | a save from when he is, or a `near` to his current map |
| DN7b | Rumjun Khan is not in Desert Sprawl in this save | the same |
| DN11 | the pit Galileo is scripted to throw you to a random map when struck | the endgame Galileo, or read the log line printed before the throw |
| DN12 | after the jump to `08 Final Encounter` the save has no player | that map moves the player on arrival; needs a different entry |
| PK7, and the walk-up in DN16/DN7a | the bot's walk-up does not reach targets over 1,000 px away | the `near` order first |

## What comes next

1. **Far targets: teleport, then attack.** Every name-check row should start with a `near` order instead of the
   jump plus a walk.
2. **Make `weaken` exact.** Run the ladder in three or four rounds a second apart. The guess is that damage registers on
   the next tick, so one pass skips later steps. Note that its damage counts as an attack: it broke Sahar's truce
   before the bot's first blow.
3. **A stand-down order for companions**, so the killing blow is the bot's own. Fernand took Sahar.
4. **The rest of the six-step plan:** reading the screen's text; rows as small scripts; walking in short hops with the
   game's pathfinding; spells; an overnight runner over the whole QA list.

## Lessons for the method

* **A save holds two karma lines.** The first is a base that never moves; the last is the sheet value. Reading the
  first reported "karma unchanged" on a run where it had dropped by 100.
* **Script damage is an attack.** `kill` and `weaken` fire damaged scripts like a blow does, so a row about what a
  blow triggers must use the bot's own attack for its first hit.
* **An order runs in the map you are in.** A teleport and an order on its target are two orders.

## Left behind

Saves in the game's `SaveGames`: `qakm2s`, `qakm2hit`, `qakm2`, `qama6s`, `qama6`, `qath8k`, `qa<tag>j` for the name
checks, plus the earlier `qa*o` and `qa*` saves. The log is `playbot_shots/qa_run.log`. The ModTools changes
(`bot_orders.py`, `bot_qa.py`, `playtest_kit.py`, `mods/playtest-kit/build_orders.py`, its README and `orders.json`)
are uncommitted. **The kit is on**, with these orders staged: run `python playtest_kit.py off` before testing a release
for real.
