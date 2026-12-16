# Overnight results: the crypt, 0.99.63 to 0.99.66 (2026-12-15)

The plan is [bot-qa-plan-crypt.md](bot-qa-plan-crypt.md). Saves are `c66*` in SaveGames. The log is the scratchpad's
`crypt66.log`, and the progress file is `playbot_shots/batch_crypt66.json`.

## The berserk answer

**Berserk works in the engine, but 0.99.66 does not trigger it.**
- After the oath breaks, every live dead targets `Player,Player Friend` only. It stays that way a minute later, and no
  dead hits another dead (`c66oathnow`, `c66oath60`).
- Two probe orders set the oath relay's four-way targets (`Player,Player Friend,Scripted Custom 1,Scripted Custom 2`)
  6 s after the death. The targets stuck on every live dead, and the log shows the dead fighting each other:
  *"Ghoulish Hag hit Skeleton"*, three times in `c66probea` and twice in `c66probeb`.
- Probe B ran CGoToCombatAction first, then set the targets 2 s later. That works too.
- So the relay sets the targets at the moment of death, and something resets them straight after. The likely culprit
  is the CGoToCombatAction the relay runs right after setting them.
- **Fix:** in `build_crypt_oathbreaker.py` (line 99), set the targets again in a CDelayAction about 2 s later. That is
  the shape both probes proved.

## Defects

| # | Row | What | Evidence | Cause | Proposed fix |
|---|---|---|---|---|---|
| 1 | OB3 | The dead do not go berserk | Save, log (above) | Targets are reset after the oath relay sets them | Set them again after a delay |
| 2 | OB2 | The oath break moves the tide two steps (-3 to -1), and *"The knights' line is giving ground."* prints twice | Save and log, seen twice (`c66oathnow`, `c66ob5now`) | The death script runs the oath relay first. The relay switches off the sworn checker, so the ground claim's guard (`build_crypt_front.py:775`) no longer sees a sworn player and pays its own +1 | Drop the relay's own `modify(TIDE, "1")` and `call_report()` (`build_crypt_oathbreaker.py:102`). The claim already pays +1 and reports it |
| 3 | HO13 | The instrument's line break records `Fixt Crypt Line Broken`=3 (master, by force), not 4. The end slide would show the wrong ending | Save (=3), log (the instrument's own line, *"...The Bonecaller owes you nothing."*), `c66ho13` | Not found. The built check relay writes 4 on the instrument branch | Needs a look. Read the value in a save just after the break, before anything else runs |
| 4 | HO11, HO13 | Killing Jehanne while sworn still pays vanilla-era *"The door is open. Your side of the Bonecaller's bargain is kept."* and 5,000 XP. The master then gets 4,000 more, the instrument 2,000 | Log and XP, `c66ho11`, `c66ho13` | `build_crypt_front.py` build_milestones (0.9x) and 0.99.64's line break both pay | Your call: keep both, or gate the door payment off when the master or instrument route is active |
| 5 | TI10 | A sworn player pushed back to +1 gets the garrison's hold, *"Knights come up from the rear of the keep and take the line forward."*, and its reserve knights, right after the slip's *"The Bonecaller keeps its side of the bargain..."* | Save (`Fixt line held`), log, `c66ti10` | The hold check is not gated on the oath (the recovery is) | Gate the hold on not sworn, like the recovery |

## Rows

| Row | Result | Evidence |
|---|---|---|
| HO1 | Pass | The master's line naming both captains, *"The horde is yours..."* (log, `c66master`) |
| HO2 | Pass (shot) | The Sergeant's challenge text, with the Charisma and Speech replies showing for this character (`qa_sergeant_0.png`). Opened by order: a click on the moving Sergeant missed four times |
| HO4 | Not settled | *"Good. That, I understand..."* printed and the Sergeant fought the player. But the truce broke (`Fixt dead struck`): the bot's weaken landed before it chose the challenge reply, which is a blow on one of the dead |
| HO5 to HO10 | Not run | Depend on a clean duel |
| HO11 | Pass (first half) | Jehanne and the knights dead with both captains untouched: no line break (`c66ho11`). The second half needs the duels. The run loaded an older master save that had been given +4 tide (see the note below) |
| HO12 | Fail (suspected) | Four clicks at the Sergeant as the instrument gave its look line and the sworn dead's *"Go on. We are with you."* and *"You are his now. Walk."*, never *"You are the Bonecaller's, not ours..."* (`c66ho13`). The clicks may have landed on the dead beside it, so this needs one click in play |
| HO13, TI12 | Pass, with defects 3 and 4 | *"The line breaks... The Bonecaller owes you nothing."*, 2,000 XP, *The Doomed Line* completed (`c66ho13`) |
| HO15 | Pass | Truce only, clicking the Sergeant: the dead's ordinary balloons, *"Go on. The one who raises us is that way."*, *"Not us. Him. He is waiting."* (`c66ho15`) |
| HO16 | Not run as written | Ran from the truce-only save, not a sworn master's: the bot struck a Greater Skeleton and the truce broke (`Fixt dead struck`), the old behaviour. The sworn-master version is still open |
| OB1 | Pass | *"The truce is over. The dead turn towards you."* (`c66oathnow`) |
| OB2 | Pass except defect 2 | *"The Bonecaller falls, and the oath falls with it..."*, `Fixt Oathbreaker`=1, sworn cleared, journal "giving ground" |
| OB3 | **Fail** | Defect 1 |
| OB5 | Pass | After the oath, Jehanne and the knights dead: no line break, no 2,000 or 4,000 XP, no door payment (`c66ob5`) |
| OB9 | Pass (shot) | The join replies show. Picking one gives *"<He does not lower his blade.> You knelt to that thing, and then you cut it down..."* (`qa_ob9_1.png`). The journal's CRY1KNGT is the quest's first state, which this save already had |
| OB11 | Cannot run | The kit's script damage counts as the player's blow, so a script death always sets "struck" |
| OB12 | Pass (save) | Never sworn, the bot's own blow killed it: tide +1, journal "forward", no oathbreaker. The claim lines were pushed out of the log by the fight |
| OB13 | Pass (shot) | Node 40, *"Excellent. We can use more swords."* (`qa_ob13_1.png`) |
| TI1 | Pass | Barring the rear door: tide 0 to 1, *"The knights' line stands forward of where it was."* once, *The Doomed Line* appears (`c66lever`). The door's own line is logged four times. The tide moved once, so this is likely how the log records the balloon. Worth one look in play |
| TI4 | Pass | *"The knights' line is giving ground."* after the oath, journal state "giving ground" (`c66master`, `c66instr`) |
| TI7 | Pass | Slip first, *"The dead come up through the galleries you opened..."*. Back at +1: *"Knights come back down the galleries behind the line... The line steadies."*, and no hold line (`c66ti7trip1` to `c66ti7trip3`). The breach dead's corpses and the relief knights could not be counted: neither name is in the save near the entry |
| TI8 | Not run | A further visit after the recovery |
| TI9 | Pass | Hold line only, no recovery (`c66ti9`) |
| TI10 | Pass, with defect 5 | No recovery for the sworn |
| DN16, DN7a | Pass | The log names *Sir Jorge* and *Goblin Khan* |
| PK7 | Still open | Fang killed the Templar first |

## The 0.99.67 fixes, checked (2026-12-15, afternoon)

Built by `LionheartFixt/tools/build_crypt_qa66_fixes.py`, deployed to data.dat (verified in the archive), saves `c67*`
from a fresh `beforefloor2` chain. The pass was stopped by the host for low memory during TI9.

| Row | Result | Evidence |
|---|---|---|
| Defect 3 probe | Cause confirmed | The non-permanent, non-accumulating write recorded 4 as 3 and 2 as 1; the tide's form recorded 4 (`c66p3old4`, `c66p3old2`, `c66p3tide4`) |
| QF1 (OB3) | Pass | Every live dead holds the four-way targets 13 s after the death, and the log shows *"Zombie hit Disemboweled Gangler"*, *"Zombie hit Zombie"* (`c67oath`) |
| QF2 (OB2) | Pass | Tide -3 to -2, one *"giving ground"* after *"The Bonecaller falls..."* (`c67oathnow`) |
| QF3 (HO13) | Pass | `Fixt Crypt Line Broken`=4, 7,000 XP, no door line or 5,000 (`c67ho13`) |
| QF4 | Not run | Needs both duels |
| QF5 (TI10) | Pass | Sworn master pushed from -3 to +1, walked back onto the arrival watch: no `Fixt line held`, no *"Knights come up..."*; the slip's *"The Bonecaller keeps its side of the bargain..."* only (`c67ti10`, rerun in the evening) |
| QF6 (TI9) | Pass | Never sworn, +1: `Fixt line held` and *"Knights come up from the rear of the keep and take the line forward."* (`c67ti9`) |

## Method notes (bot, not build)

- **The game's Load list includes saves in SaveGames subfolders.** A `c66_stale` folder sent passes 6 to 8 to the wrong
  saves, which looked like broken truces and a tide jump. `playbot.load_save` now refuses to run with nested saves.
- **A teleport into a touch oval does not fire it.** The tide runs now land on the entry marker and walk in.
- **The kit cannot be opened mid-fight.** After the oath, follow-up steps are queued inside the same order.
- **Clicks on moving captains miss.** Challenges are opened by order instead.
- **A taken save name gets a v2 suffix**, so a rerun reads the old file. Move old saves out of the game folder first.
