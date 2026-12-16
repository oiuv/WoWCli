# Combat observations

[All guides](README.md#gameplay) · [Boss mechanics by instance](instances/README.md) · [Live checks](#live-check)

| Activity | Guides |
| --- | --- |
| Inspect a character | <a name="character-sheet"></a>[Stats and play time](gameplay/character-sheet.md#character-sheet) · <a name="character-posture"></a>[Posture](gameplay/character-sheet.md#character-posture) · <a name="server-time-and-the-daily-quest-reset"></a>[Server time](gameplay/character-sheet.md#server-time-and-the-daily-quest-reset) · <a name="experience-and-level-gains"></a>[Experience](gameplay/character-sheet.md#experience-and-level-gains) · <a name="spellbook-and-action-bar"></a>[Spellbook and action bar](gameplay/character-sheet.md#spellbook-and-action-bar) |
| Check resources | <a name="check-a-spells-resource-cost"></a>[Spell cost](gameplay/spell-costs.md#check-a-spells-resource-cost) · <a name="death-knight-runes"></a>[Runes](gameplay/spell-costs.md#death-knight-runes) · <a name="check-combo-points"></a>[Combo points](gameplay/spell-costs.md#check-combo-points) · <a name="check-spell-equipment"></a>[Equipment](gameplay/spell-costs.md#check-spell-equipment) |
| Check availability | <a name="check-spell-and-item-cooldowns"></a>[Spell and item cooldowns](gameplay/spell-costs.md#check-spell-and-item-cooldowns) · <a name="check-cooldown-modifiers"></a>[Modifiers](gameplay/spell-costs.md#check-cooldown-modifiers) · <a name="check-skill-charges"></a>[Charges](gameplay/spell-costs.md#check-skill-charges) · <a name="monk-roll"></a>[Monk Roll](gameplay/spell-costs.md#monk-roll) |
| Cast a spell | <a name="use-a-unit-reference"></a>[Targets](gameplay/casting.md#use-a-unit-reference) · <a name="select-a-unit-and-aim-a-spell"></a>[Aim a spell](gameplay/casting.md#select-a-unit-and-aim-a-spell) · <a name="observe-spell-results"></a>[Events](gameplay/casting.md#observe-spell-results) · <a name="confirm-a-cast"></a>[Cast result](gameplay/casting.md#confirm-a-cast) |
| React to a cast | <a name="watch-another-unit-cast"></a>[Watch a cast](gameplay/casting.md#watch-another-unit-cast) · <a name="confirm-an-interrupt"></a>[Interrupt](gameplay/casting.md#confirm-an-interrupt) · <a name="stop-a-cast-or-channel"></a>[Stop casting](gameplay/casting.md#stop-a-cast-or-channel) |
| Fight automatically | <a name="fight-one-specific-creature"></a>[Choose a creature](gameplay/automatic-combat.md#fight-one-specific-creature) · <a name="bound-an-automatic-fight"></a>[Time limits and rest](gameplay/automatic-combat.md#bound-an-automatic-fight) · <a name="check-the-result-of-automatic-combat"></a>[Kill results](gameplay/automatic-combat.md#check-the-result-of-automatic-combat) · <a name="automatic-combat-and-spell-requirements"></a>[Spell selection](gameplay/automatic-combat.md#automatic-combat-and-spell-requirements) |
| Plan a spell | [Range](#inspect-a-spell-and-its-range) · [Auras](gameplay/auras.md) · [Rotation preview](gameplay/rotations.md) |
| Fight a creature | [Melee swings](#confirm-a-melee-swing) · [Ranged attacks](#stop-ranged-auto-attacks) · [Threat](#read-creature-threat) · [Combat log](#combat-log) |
| Fight with a group | [Boss mechanics](#dungeon-and-raid-encounters) · [Teammates](gameplay/group-combat.md#check-the-group-in-combat) · [Dispels](gameplay/auras.md#confirm-a-dispel-or-spell-steal) · [Footwork](travel/movement-forces.md#step-without-turning) |

## Read the current combat state

Use `state` for health, current and maximum power slots, and known spells. Run
`combat-state [GUID]` for a player or currently visible unit. Omitting the GUID selects
the player. GUIDs are decimal strings.

- `power_by_type` reports the latest server values by power type.
- `aura_baseline_received` indicates whether a full snapshot arrived. `auras` reports
  applied effects and tracks additions and removals by slot. Remaining duration is measured
  from the latest packet.
- `observed_cooldowns` shows timers explicitly supplied by the realm and reflects its
  clear messages.
- `estimated_global_cooldowns` estimates the player's remaining global cooldown in
  each category. It starts with the local `SpellCooldowns.dbc` duration and
  `SpellCategories.dbc` category when the realm reports the start of a player
  cast. It does not account for haste, spell modifiers, cancellations, or packet
  delay. Use the realm's cast result to determine whether a spell is ready.
- `last_cast_failure` includes the last server reason and cast sequence for the player.
  An observed aura change can confirm a successful buff.

## Inspect a spell and its range

Use `spell-info 19750 @focus` to compare a spell with a visible target.
See [spell details and range](gameplay/spell-info.md), including
[aura checks](gameplay/spell-info.md#check-aura-requirements) and
[stance and stealth](gameplay/spell-info.md#check-stance-and-stealth).

## Stop ranged auto-attacks

Use `auto-repeat-stop` for a hunter's Auto Shot or a wand's Shoot.
Use `attack-stop` for melee and `cast-stop` for a cast or channel.

```text
cast 75 @target
auto-repeat-state wait=5
auto-repeat-stop
auto-repeat-state
```

`auto-repeat-state [NAME_OR_GUID] [wait=SECONDS]` returns the last
observed event for you or a visible unit. With `wait`, it watches for the
next event, returning `timed_out` or `left_view` if appropriate. Check
`age_ms` before using an observation. The possible observations are

- `fired` for a release of spell 75 or 5019, with the spell, target and
  server timestamp. Check `combat-log` for damage.
- `stop_requested` for a local cancellation request. The
  `auto_repeat_stop` result confirms the client sent it.
- `cancelled` for a cancellation broadcast. In this realm the server
  sends it to nearby observers and excludes the shooter. A teammate can
  watch with `auto-repeat-state @focus wait=5`.
- `forced_stop` when the realm ordered your own character to stop
  attacking after a release or a stop request. This clears the automatic
  rotation's record of active shots.
- `unobserved` when no such event has been seen.

A previous release cannot tell you whether the unit is still firing.
Movement and automatic combat can request cancellation too.

When the starter rotation owns an automatic shot, the first failure
for that shot immediately sends a stop request. Check
`auto_repeat_interrupted` for `target_guid`, `spell_id`, `cast_sequence`,
`reason`, `reason_name` and `stop_requested`. A repeated failure for
the same attempt does not send another stop. Manual casts remain
under the player's control. For range and line-of-sight failures,
the fighter can move closer and try again.

In the Valley of Trials a hunter facing a target 21.92 yards away
behind terrain saw 46 repeated line-of-sight failures before the
change. The same test recorded one repeat after the change.
In a second fight without pet assistance, the hunter approached
from 24 to 16 to 8 yards of intended range, then successfully fired.
The number of replies already in transit can vary.

On an isolated 18414 realm, a hunter and a mage took turns shooting and
observing at an Orgrimmar training dummy. Each shooter fired twice and
requested a stop. For both spells, the two clients agreed on the first
release timestamp and only the observer received the cancellation. The
hunter saw no further release for 4.4 seconds and the mage for 3.5 seconds.

## Cancel a beneficial aura

Run `aura-cancel SPELL_ID_OR_NAME` to request removal of a beneficial aura
observed on your character. Use the spell ID shown in `combat-state` or an
exact aura name from the extracted spell table. Names containing spaces can
be quoted.

The `aura_cancel_result` event reports whether the request was sent and the
matching aura slots before and after it. `removed` means the realm's aura
updates removed the matching spell from the client's view. An aura can also
expire during that wait. `unconfirmed` means an aura remains after the wait.
Harmful and known passive effects are skipped. The realm decides which
beneficial auras can be removed.

## Read creature threat

```text
focus @target
threat
threat @focus wait=4
threat all
combat-log @focus type=damage limit=5
```

`threat` shows the last table received for your selected creature. You
can also pass a creature GUID or a [unit reference](gameplay/casting.md#use-a-unit-reference).
Use `threat all` to list visible creatures with nonempty tables.
These queries leave your target unchanged.

In `threat_state`, `victim_guid` identifies the last victim announced by
the realm if still on the list. It can be unknown. Members are sorted
by the server's integer threat values. `pct_of_max` compares each value
to the largest number and is null when all values are zero. A taunt can
make a lower-ranked member the victim. Use `age_ms` to check freshness.

`pct_of_victim` compares each member to the last announced victim.
The `pull_margin` on other members shows the estimated additional threat
that would exceed 110% of that victim's threat in melee or 130% at range.
The estimate uses the realm's reported integer threat values and the
client's observed positions and combat reach. When movement can put the
member in either range, `additional_threat_by_range` shows both margins
and `additional_threat` stays null. The same applies when positions or
reach are unknown. The margin is unavailable when the current victim's
threat is missing or zero. Taunts and encounter scripts can override the
ordinary threat comparison.

Add `wait=4` to wait up to four seconds for the next table update on
one creature, including a removal or full clear. This can also report
`timed_out` or `left_view`. A normal query distinguishes `no_target`,
`no_threat_observed`, `observed` and `cleared`. The client drops the
table when the creature leaves view or you switch maps.

Two players attacked a Stormwind training dummy on an isolated 18414
realm. After Taunt, the warrior became the victim with 255 threat while
the paladin still had 325. When the paladin left, only the warrior
remained. The dummy cleared its table after combat.

Two ordinary players also attacked a training dummy on an isolated
18414 realm. One retained the victim position while the other moved from
1.5 to 12.17 yards. The second player's measured threat remained 243, and
the readout changed from the 110% melee benchmark to the 130% ranged
benchmark using the latest victim values.

## Combat log

Run `combat-log [GUID|all] [limit=N] [type=damage|heal|energize|kill|summon|miss|reflect|instakill|building]` during play.
Omitting the GUID selects events involving the current character.
Use a [unit reference](gameplay/casting.md#use-a-unit-reference) such as `@focus` to filter by a visible unit. The
`all` selector reads any events the realm sent to this client's view.
The session keeps the latest 512 entries. Queries return up to 25 entries
by default and accept a limit from 1 to 200.

The `combat_event` stream reports events involving the current character
as they arrive. The same events are available in the optional session
event log. Source and target GUIDs are decimal strings. NPC entries and
local spell names are included when known.

Damage entries identify melee hits, direct spells, and periodic effects.
The amount includes overkill. Effective damage subtracts that excess.
Healing entries report the attempted amount after absorb and the amount
of overheal. Effective healing subtracts the overheal. The kill event
records the player to whom the realm credited the kill.

Use `combat-log type=building` for damage and repairs to destructible
objects such as [battleground gates](instances/battleground-objectives.md#strand-of-the-ancients).
`player_guid` identifies the player who received the report. The actual
source can be a vehicle. Filter by the player, source or target GUID.
`method` identifies damage or repair, `amount` is the magnitude and
`health_delta` is negative for damage. The server reports the amount
before applying the building's health limits. Use gate state and the
scoreboard to check destruction and credit separately. A zero spell ID
means that the building report did not identify a spell.

On Strand of the Ancients the driver's cast (52338) triggered a separate
1,000-point hit (52339) on the Green Gate. Only the driver received
that building record. Filtering by driver, vehicle or gate returned the
same event. [The four-player check](playtests/pvp.md#strand-of-the-ancients-round-changes-and-gates)
also covered an on-foot attacker and repairs.

Filter with `combat-log type=instakill` to see instant-kill effects, including
a caster sacrificing a summon. `SMSG_SPELLINSTAKILLLOG` identifies the caster,
spell and target. The realm emits it before final damage resolution, so the
event has no damage amount. Check the target state for death and use
`combat-log type=kill` to check for separate kill credit.

With Grimoire of Sacrifice (108503) on an isolated realm, a warlock and
a nearby observer saw the same instant effect on the imp (416). Only
the warlock received a subsequent kill credit for that GUID. The imp
disappeared from `combat-pet`, the warlock gained the aura and neither
client received a damage amount for the effect.

Environmental damage uses `method=environment` and includes the cause,
absorbed and resisted amounts from `SMSG_ENVIRONMENTALDAMAGELOG`.
The realm sends this before final damage resolution. The source GUID,
overkill and effective amount are null. Group totals skip this damage.
See [environment](travel/environment.md#check-environmental-damage) for
a character's recent injuries and the breath and fatigue timers.

The server links each `summon` row to its caster, spell, and entity GUID
through `SMSG_SPELL_EXECUTE_LOG`.

The original damage, heal, and kill data come from `SMSG_ATTACKERSTATEUPDATE`,
`SMSG_SPELLNONMELEEDAMAGELOG`, `SMSG_SPELLHEALLOG`,
`SMSG_SPELL_PERIODIC_AURA_LOG` and `SMSG_PARTYKILLLOG`.

### Check damage returned by a shield

On an isolated realm a warrior hit a Hulking Helboar (16880) for 135.
`combat-log @target type=damage` showed the warrior as the source of the
melee swing and the boar as the source of the 25 fire damage returned by
Burning Spikes (33908, school 4). The shield hit has its own sequence
number. Compare the GUIDs before adding up damage dealt or taken.

### Check for a miss after launch

```text
cast-confirm 133 @target
combat-log @target type=miss limit=5
combat-log @target type=damage limit=5
```

A cast can finish while a projectile is still in flight. Compare the
spell, caster, target and event sequence. The server supplies no cast
sequence in either follow-up message. Repeated casts can overlap.

- `method=spell_miss` reports a separate miss from `SMSG_SPELLLOGMISS`.
  Check `reason` and `reason_name`.
- `method=immunity` reports `SMSG_SPELL_OR_DAMAGE_IMMUNE`. It has
  `reason_name=IMMUNE` and a null numeric reason. Periodic effects can
  use a different spell ID from the cast.

The `misses` in [cast results](gameplay/casting.md#confirm-a-cast) remain the initial
per-target results. A miss entry has no damage amount.

Two players dueled on an isolated build 18414 realm with test spells
provided for the scenario. During Cyclone, both saw immunity updates for
Corruption's aura (146739), which differed from the cast ID (172).
From 26 yards away, Fireball (133) initially listed the mage as a hit.
The mage activated Ice Block 279 ms later, before impact. Both players
received a separate miss with reason 7 (`IMMUNE`) and no Fireball damage
for that target. A control cast against an unprotected target dealt 1,027
points of damage.

## Dungeon and raid encounters

See [all instances by expansion](instances/README.md) for routes, shortcuts and encounter commands.

| Instance | Boss mechanics |
| --- | --- |
| Siege of Niuzao Temple | <a name="commander-vojaks-defense"></a>[Commander Vo'jak](instances/dungeon-bosses.md#commander-vojaks-defense) · <a name="general-pavalaks-siege-explosives"></a>[General Pa'valak](instances/dungeon-bosses.md#general-pavalaks-siege-explosives) |
| End Time | <a name="echo-of-baines-totems"></a>[Echo of Baine](instances/dungeon-bosses.md#echo-of-baines-totems) · <a name="murozonds-hourglass-of-time"></a>[Murozond](instances/dungeon-bosses.md#murozonds-hourglass-of-time) |
| Mogu'shan Vaults | <a name="feng-the-accurseds-spirit-crystals"></a>[Feng](instances/mogushan-vaults.md#feng-the-accurseds-spirit-crystals) · <a name="garajals-spirit-realm"></a>[Gara'jal](instances/mogushan-vaults.md#garajals-spirit-realm) |
| Mogu'shan Vaults | <a name="spirit-kings-party-rescues"></a>[Spirit Kings](instances/mogushan-vaults.md#spirit-kings-party-rescues) · <a name="elegons-platform-and-energy-lanes"></a>[Elegon](instances/mogushan-vaults.md#elegons-platform-and-energy-lanes) · <a name="will-of-the-emperors-devastating-combo"></a>[Will of the Emperor](instances/mogushan-vaults.md#will-of-the-emperors-devastating-combo) |
| Heart of Fear | <a name="blade-lord-tayaks-spread-shared-strike-and-storm"></a>[Ta'yak](instances/heart-of-fear.md#blade-lord-tayaks-spread-shared-strike-and-storm) · <a name="garalons-pheromones-and-legs"></a>[Garalon](instances/heart-of-fear.md#garalons-pheromones-and-legs) |
| Heart of Fear | <a name="wind-lord-meljaraks-spears-prisons-and-resin"></a>[Mel'jarak](instances/heart-of-fear.md#wind-lord-meljaraks-spears-prisons-and-resin) · <a name="amber-shaper-unsoks-mutated-construct"></a>[Un'sok](instances/heart-of-fear.md#amber-shaper-unsoks-mutated-construct) · <a name="grand-empress-shekzeers-fields-and-resin-traps"></a>[Shek'zeer](instances/heart-of-fear.md#grand-empress-shekzeers-fields-and-resin-traps) |
| Throne of Thunder | <a name="tortos-shell-kicks"></a>[Tortos](instances/raid-bosses.md#tortos-shell-kicks) |
| Siege of Orgrimmar | <a name="immerseuss-split-phase"></a>[Immerseus](instances/raid-bosses.md#immerseuss-split-phase) |
| The Ruby Sanctum | <a name="halion-in-the-ruby-sanctum"></a>[Halion](instances/raid-bosses.md#halion-in-the-ruby-sanctum) |
| Sunwell Plateau | <a name="kalecgoss-spectral-rift"></a>[Kalecgos](instances/raid-bosses.md#kalecgoss-spectral-rift) |

## Check melee auto-attacks

`attack-state` reports your last observed melee auto-attack and the GUIDs
of visible units attacking you. Inspect a teammate, creature or pet with
`attack-state NAME_OR_GUID`. Unit references such as `@target`, `@focus`
and `@pet` also work. The command sends no attack or selection request.

```text
attack-state
attack-state @target
attack-state @focus wait=5
```

Read `attack_state.status` for the inspected unit's outgoing attack.
`attacking` gives the realm's last start target in `target_guid`.
`stopped` includes `stopped_target_guid` and `target_dead` when available.
`unobserved` means the client has no start or stop for this unit.
Read `attacker_guids` separately for incoming attacks, even when the unit
has no observed attack of its own.

Use `wait=SECONDS` to wait for a change in either direction. The command
returns `timed_out` if nothing changed or `left_view` if the unit went out
of sight. A start can precede the first hit. Check the [combat log](#combat-log)
for actual damage. Ranged Auto Shot and spell casts use different events.

On an isolated 18414 realm, two ordinary characters attacked Stormwind
Training Dummy 31144. Both saw the same two attackers. As they stopped,
the list dropped to one and then zero. A teammate's map change ended the
observer's wait with `left_view`. The traveler saw `unobserved` on arrival.

The realm can also send a personal `attack_cancelled` event. Check
`last_cancel_age_ms` in your own `attack-state` for the most recent one
on this map. It stops an active swing but carries no target, death flag or
reason. A separate stop with those details remains visible. Orders
received at character selection have no active recipient and are ignored.
Other units' attacks and your selected target are tracked independently.
Check `state`
for the current combat flag.

On a local realm, two duels that ended with a decisive hit each sent
both players two personal stop orders. The hunter saw `forced_stop`
while the opponent's last observation of the hunter was still `fired`.
In separate surrender tests neither player received the personal order.
Check the [duel result](gameplay/duels.md#read-the-result) independently.

## Confirm a melee swing

Use `attack-confirm NAME_OR_GUID [timeout=SECONDS]` to start auto-attacking
a visible unit and wait up to five seconds for a swing. If you are already
attacking it, the client waits for another swing without resending the request.
The command does not move or turn for you. **Auto-attacks can continue after
a result or timeout.** Use `attack-stop` when finished.

```text
face-target @target
attack-confirm @target
attack-stop
```

The `attack_result` event identifies the requested target and whether a
request was sent. Only a new melee record from your character to that
target yields `hit` or `no_damage`. Read `swing` for the amount, critical
flag and combat log sequence. A prior hit, a spell or a pet cannot confirm it.

`swing_error` reports a new player error during the wait. The separate
`attack_error` event carries the same code and reason. The realm supplies
no target in this packet. For `NOT_IN_RANGE`, move closer. For `BAD_FACING`,
turn toward the target. Recheck your target after `DEAD_TARGET` or
`CANNOT_ATTACK`. The server can suppress repeated warnings.

A fresh personal stop order can end the wait with `cancelled`.
A visibly dead unit returns `dead_target` before sending. A stop or loss
of visibility returns `stopped` or `left_view`. A timeout returns
`unconfirmed`. Check `attack-state` before deciding how to proceed.

An ordinary warrior on an isolated 18414 realm faced away from Training
Dummy 31144 and received `BAD_FACING`. Turning around produced two
distinct melee records without new attack requests. Starting from 13 yards
away produced `NOT_IN_RANGE`. Both the close and out-of-range stops
returned `stopped` for that dummy. Repeating the stop while idle returned
`unconfirmed`.

## Live check

A level 11 monk used Roll (109132) once through `cast-confirm` and once
through `cast`. The client tracked two consumed charges with a shared
20-second recovery interval. After logging in again with the extracted
tables disabled, the realm reported one remaining consumed charge for
category 1365 and about 12 seconds until recovery. The realm then cleared
the category and the client showed zero consumed charges.


The same monk subsequently rolled 14.63 yards with `cast-confirm 109132`
and 14.69 yards with `cast 109132` on open ground. The realm raised the
run speed from 7.7 to 19.25 yards per second for each Roll, then restored
it. After a normal logout, a fresh login returned the second Roll's
endpoint within 0.001 yard.


A draenei test character used Gift of the Naaru (59544), logged out and
signed back in with the local data tables disabled. The realm's history
reported about 156 seconds of remaining cooldown. A later `cast-confirm`
during that same cooldown returned `cooldown` immediately, without reserving
a sequence, and the timer continued to count down. Using a Hearthstone
recorded a 30-minute item estimate from the client table. The test realm's
next login snapshot contained no Hearthstone entry. Item-specific blocking
and explicit cooldown modifications are covered by regression tests.


A level 3 paladin applied *Seal of Command* (105361). The realm added the aura and sent
a mana update. Attempting *Crusader Strike* (35395) immediately after the seal returned code 70 (not ready). A targetless attempt after the cooldown returned code 13 (bad targets).
The tests also cover aura and explicit cooldown additions and removals.

The same character ran the confirmation command with sequence 2 for the seal and
sequence 3 for the targetless strike. The realm confirmed execution of the seal,
including its caster and remaining mana, and rejected the strike with code 13.

The paladin used its next quest's objective to find Blackrock Spies with the nearby
command. After facing a visible spy by GUID, it confirmed a targeted strike and
killed the spy. The quest log advanced from zero to one.

An instant *Seal of Command* produced a cast-start event and a category 133
estimate. During the estimate the realm rejected a repeat with code 70. After
the estimate expired the next cast executed. Using the character's Hearthstone
produced a 10,000 ms cast-start event and completed the teleport successfully.

An ordinary orc found *Blood Fury* (33697) by name and *Hardiness* (20573)
by ID. The first spell was placed in slot 132, appeared there after a
fresh login, and executed through `action-cast 132`. Clearing the slot
restored the empty button after another login. The original Blood Fury
assignment in slot 10 remained available.

A second character bought apprentice First Aid from Michelle Belle. The
realm reported *First Aid* (3273) and *Linen Bandage* (3275) through
`spellbook_changed`. Both appeared in the next `spellbook` query.

An ordinary level 3 shaman's character sheet showed 87 armor with a Worn
Wooden Shield equipped and 30 after removing it. Equipping the same shield
restored 87 armor. *Blood Fury* raised melee attack power from 38 to 49
and Nature damage and healing bonuses from 10 to 15. Those bonuses returned
to their original values after the aura expired. A fresh login showed the
original attack power and shield equipped.

A level 20 Arms warrior hit a Stonetusk Boar with a 43-point melee swing.
The realm reported 269 damage, including 210 overkill, for Mortal Strike
(12294), then credited the kill. The boar's GUID selected all three rows.
A starter priest's Shadow Word: Pain (589) ticked for 17 damage. The final tick
reported 9 overkill and 8 effective damage. Gift of the Naaru (59544) on a
full-health priest reported 4 overheal per tick and zero effective healing.

A level 5 paladin removed *Seal of Command* with `aura-cancel "Seal of Command"`
and, after reapplying it, with `aura-cancel 105361`. Both requests removed the
aura from its observed slot. A repeat returned `not_active` without sending
another request. A fresh login confirmed that the aura stayed removed, after
which the paladin reapplied the seal to restore the starting state.

The same paladin began a ten-second Hearthstone cast and interrupted spell
8690. The character stayed in the original position after ten seconds.
Near Goldshire, starting Fishing with 131474 produced a 22-second channel
for 131476. Interrupting that channel returned the cast state to idle and
the realm removed the observed fishing bobber.
