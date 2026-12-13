# Combat observations

[All guides](README.md#gameplay) · [Boss mechanics by instance](instances/README.md) · [Live checks](#live-check)

| Goal | Start here |
| --- | --- |
| Inspect a character | [Character sheet](#character-sheet) · [Experience](#experience-and-level-gains) · [Spellbook](#spellbook-and-action-bar) · [Auras](gameplay/auras.md) |
| Plan a spell | [Range](#inspect-a-spell-and-its-range) · [Resource cost](#check-a-spells-resource-cost) · [Combo points](#check-combo-points) · [Runes](#death-knight-runes) · [Cooldowns](#check-spell-and-item-cooldowns) · [Charges](#check-skill-charges) |
| Cast or interrupt | [Targets](#use-a-unit-reference) · [Aim](#select-a-unit-and-aim-a-spell) · [Cast result](#confirm-a-cast) · [Interrupt](#confirm-an-interrupt) · [Stop casting](#stop-a-cast-or-channel) |
| Fight a creature | [One target](#fight-one-specific-creature) · [Melee swings](#confirm-a-melee-swing) · [Ranged attacks](#stop-ranged-auto-attacks) · [Threat](#read-creature-threat) · [Combat log](#combat-log) |
| Fight with a group | [Teammates](group.md#check-the-group-in-combat) · [Dispels](gameplay/auras.md#confirm-a-dispel-or-spell-steal) · [Footwork](travel/movement-forces.md#step-without-turning) |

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

## Death knight runes

```text
runes
cast-confirm 45477 @target
runes limit=2
combat-state
```

The six slots are numbered from 1. The three pairs start as blood,
unholy and frost. A death rune keeps its original slot. Read `type` for
its current use and `base_type` for the pair it recharges with.

`reported_ready` and `readiness` (0–255) describe the last full report.
`age_ms` measures how long ago it arrived. Two depleted runes in one pair
recover in sequence. `estimated_remaining_ms` uses the reported progress
and regeneration rate. The countdown can reach zero before another report
arrives. A null estimate means the rate or the recharge order is unknown.
The realm decides whether a cast succeeds.

`runes` shows `not_applicable` for another class and `not_observed` before
the first full report. `combat-state` includes the current rune view for
your own death knight. `rune_update` events record casts, conversions
and resyncs. The last ten appear in `recent` by default. Use `limit=0`
through `limit=50` to change that count.

In an isolated duel, choosing Frost converted slots 1 and 2 to death
runes. A missed Icy Touch left all six ready. On a miss the realm can
send a zero `before_mask`, so use `after_mask` for availability. Two hits
spent frost slots 5 and 6. The next hit after slot 5 recovered confirmed
that only slot 5 had been ready in this pair and slot 6 was now ahead
in the queue. Empower Rune Weapon (47568), supplied for the test, also
produced full resyncs and restored all six.

## Check combo points

```text
combo-points
combo-points limit=0
combat-state
```

Check `combo_points` before using a finisher. The current observation
belongs to the character or the controlled mover. Match `target_guid`
against the intended target. Changing selection alone does not transfer
points to that unit. `combat-state` includes the same current observation.

`observed` means the realm reported a positive count. `cleared` means a
zero update arrived. `not_observed` has a null count, including after the
target leaves view. `recent` contains up to ten `combo_point_update` events
by default, including the original target on a zero update. Choose
`limit=0` through `limit=50`. A map transfer clears the history.

In a test duel, two Sinister Strikes raised the counter to two. Selecting
the rogue left both points on the opponent. Eviscerate on that opponent
cleared them. On a separately summoned Wyrmrest Skytalon (30161),
`vehicle-cast 1 target=32534` earned one point for the drake and
`vehicle-cast 2 target=32534` spent it. The quest 13413 drake (32535)
had zero maximum energy on the test realm and could not repeat the cast.

## Check spell equipment

Use `spell-info 1329` to check Mutilate. Read `equipment.required_hands`
and `allowed_types` together. Each entry in `items` identifies an
equipped slot and reports a match, an empty slot, a type mismatch,
a broken required weapon or missing data. With a replacement spell,
check `override.equipment` for the action the realm will use.

| Example | What to look for |
| --- | --- |
| `spell-info 1329` | Both hands need a dagger |
| `spell-info 1752` as an Assassination rogue | The replacement Dispatch (111240) needs a main-hand dagger |
| `spell-info 3044` | A bow, gun or crossbow in a usable weapon slot |
| `spell-info 23922` | A shield in the off hand |

The client reads `SpellEquippedItems.dbc`, `SpellMisc.dbc`,
`SpellTargetRestrictions.dbc` and `Item.db2` alongside the observed
equipment. The starter rotation skips only an explicit `mismatch`.
Missing data returns `unknown`. Spells that affect a selected item
report `item_target`. Other equipment classes outside the weapon and
shield checks report `not_checked`. A match describes the gear alone.
Temporary disarms and other live restrictions can still block the cast.

On the local realm, a rogue with a sword and an off-hand dagger
received `EQUIPPED_ITEM_CLASS` (31) for a manual Mutilate. The automated
fight skipped the cast and completed with normal attacks. Equipping
a second dagger restored Mutilate. Removing and re-equipping a hunter's
bow and a warrior's shield changed each corresponding check immediately.

## Check a spell's resource cost

Run `spell-cost 3044` for a known spell. This read-only command returns
`spell_cost` with `status=estimated`, the resource, its zero-based slot,
`current`, `maximum`, `base_cost`, flat adjustment, multiplier and final
`cost`. Values use the same units as `state.power_slots` (300 raw rage
means 30 displayed rage). If the slot has not been observed, `current`
and `sufficient` are null. Resource sufficiency alone cannot confirm a cast.

If the action is replaced, `spell_id` in the cost report is the spell
being priced and `requested_spell_id` is what you entered. Both
`spell-info` and automatic combat use the replacement's resource row
and modifiers. In `spell-info`, the `override` object includes its cast
time, duration, passive flag, range and, with a target, the range check.

In local duels starting at full resources, the predicted costs matched
the realm's post-cast balances. A Destruction warlock spent 36,000 mana
on Immolate through 172 and 60,000 on Incinerate through 686. A paladin
spent 2,106 mana on Fist of Justice through 853. Jab through 100780
spent 40 energy in Fierce Tiger and 24,000 mana in Wise Serpent.

For a stance-dependent spell, `cost_aura_id` names the active requirement
from SpellPower. A null value means the default row was selected after
the realm supplied a full aura list. Switch stances and repeat
`spell-cost 100780` to compare Jab's energy and mana costs.
`auras_unavailable`, `no_matching_aura` and `ambiguous_auras` indicate
missing observations, no applicable row or several active alternatives.
None of these statuses implies a free cast.

A local warlock spent the predicted 60,000 mana to summon an imp.
A monk used Legacy of the Emperor (115921) in Fierce Tiger, Wise Serpent
and Fierce Tiger again. The cast results matched the predicted 20 energy,
3,000 mana and 20 energy. Before the first stance, Jab returned
`no_matching_aura`.

For a death knight, `spell-cost 45477` checks Icy Touch. Rune spells use
`SpellRuneCost.dbc` with `resource=runes`, a total `cost`, and a
`rune_cost` breakdown by type. `estimated_slots` uses the one-based
[slot numbers](#death-knight-runes) and the paired recharge estimates.
It prefers the requested type and fills shortages with death runes.
`sufficient` is null when availability is unknown. A free cast needs
no slots. `base_runic_power_gain` is the unmodified table value in
tenths of a point. Spenders such as Frost Strike use the separate
`runic_power` resource. `spell-info` includes the same cost report.

On an isolated realm, Path of Frost (3714) used one frost rune even
though it has no spell family. After recovery, three Icy Touch hits used
slots 5, 6 and 1 in the predicted order. Slot 1 was a death rune.

The client uses build 18414 SpellPower, Spell, SpellClassOptions and
ChrClassesXPowerTypes tables, base mana for percentage mana costs and
the latest flat and percentage spell cost modifiers sent by the realm.
Missing data, unlearned spells, recurring costs and
ambiguous modifiers return a status without an estimate. School-specific
auras and custom spell scripts can change the amount paid. Compare
`cast-confirm`'s `power_after` with the pre-cast value before regeneration.

On a local realm, Arcane Shot consumed 30 focus. A Retribution paladin's
Crusader Strike cost 1,799 mana with the transmitted multiplier on a
base of 9,000. Seal of Righteousness and Flash of Light cost 9,840 and
22,680 mana. Each figure matched the corresponding cast result.

## Automatic combat and spell requirements

Use [`rotation-preview`](gameplay/rotations.md) to see which spell the
starter rotation would choose at your current distance and why.

In the built-in `kill` and `collect` rotations, the client waits for the
target's low-health flag before using Execute (`5308`), Hammer of Wrath
(`24275`) or Kill Shot (`53351`). Until then, it can choose another
known spell without starting a cooldown for the skipped spell. Death
Sentence and Avenging Wrath can lift the restriction when the corresponding
aura effect is active on the player.

Build 18414 reports the target flag in `UNIT_FIELD_AURA_STATE` (state 2).
The rule applies to automatic selection. Use `cast-confirm` to request a
specific spell manually and inspect the realm's response. Use
`combat-log type=damage` to check which spells actually dealt damage.

Local checks on a warrior, paladin and hunter recorded damage from all
three spells without a target aura state rejection (result 114). Unit
tests cover the two temporary aura exceptions.

Assassination rogues use Dispatch (111240) when the target has the
realm's below-35% state (13) or the rogue has the active Blindside
effect (121153, effect 0). This applies to Sinister Strike (1752)
when the specialization replaces it, too. A local fight against a
53,681 HP Young Crocolisk recorded five successful Dispatch casts,
two above the threshold and three below, with no cast rejections.

During a stun, fear or confusion, the built-in fight loop keeps reading
updates until the realm returns control and clears the unit flags.
[Preview the rotation](gameplay/rotations.md) for the current reason.
Manual spell commands remain available for abilities that break control.
The ordinary fight timeout and stop conditions still apply.

A Redstone Basilisk stunned the test character with spell 77576.
With 1.49 seconds still showing in `control-state`, the character started
`kill`, resumed casting after the stun and received kill credit without
a cast failure.

The same rotation checks the player's `UNIT_FIELD_AURA_STATE` for Judgment
(state 5) and Victory Rush (state 10). It skips Judgment when the paladin
has no seal. It uses Victory Rush only when the warrior receives the
required state, which can end as soon as the spell is used.

For spells with a known mana or focus cost, automatic combat checks
[`spell-cost`](#check-a-spells-resource-cost) before casting. When short,
it considers the next spell without starting a cooldown or a failure
delay. Missing tables, unsupported costs and unobserved power slots
leave spell selection unchanged. Manual casts still go to the realm.

On the local realm, a hunter with 13 focus used Steady Shot while
Arcane Shot required 30. In a longer fight the hunter resumed Arcane
Shot after Steady Shot. An unspecialized paladin started a fight at
6,074 mana, below the 9,000 needed for Crusader Strike. Judgment and
Hammer of Wrath each landed twice and the character finished the fight.
Neither character received a resource rejection (result 88) in these checks.

Death knights check both rune slots and runic power. A death rune can
cover a missing type. When both the matching and substitute slots are
recharging, the rotation considers other spells. Uncertain rune timing
still allows a cast attempt. Use `runes` and `spell-cost` to inspect the
estimates without starting combat.

In a level 55 test against a Bonepicker Felfeeder, only the two unholy
runes were ready at the start and runic power was zero. The rotation
opened with Plague Strike, used Icy Touch after a frost rune returned
and landed Frost Strike later in the fight. The realm confirmed the kill
without a resource rejection.

Rogues require positive [combo points](#check-combo-points) from their own
character on this enemy before attempting Eviscerate or Envenom.
The rotation checks the available energy and current spell cost before
choosing a generator or finisher. A free finisher still needs points.

A level 90 rogue originally received both `NO_COMBO_POINTS` and `NO_POWER`
in a fight against a Bonepicker Felfeeder. The repeat started with Sinister
Strike followed by Eviscerate. On a fresh Windroc, energy dropped to four
and the rotation waited for it to recover. Both kills completed without
a cast failure.

The rotation considers each effective spell once. If two learned buttons
both cast Immolate, the first keeps its priority and both use Immolate's
cast time, cooldown and refresh interval. The client waits while a local
cast or channel has time remaining, including any reported pushback.

A Destruction warlock fighting a Young Crocolisk initially cast Immolate
twice in 1.761 seconds. Repeating the fight at 13 yards after the fix
produced four casts spaced 15.176, 15.165 and 15.320 seconds apart.
The realm confirmed the kill with no cast failures during the second fight.

Monks use the observed Chi balance in slot 4 for Rising Sun Kick,
Blackout Kick and Tiger Palm. Missing initial Chi counts as zero.
The current stance determines whether Jab and Expel Harm need energy
or mana. The client skips unaffordable spells when it has a cost estimate.
Below 55% health it prioritizes Expel Harm on the player, honoring its
15-second recovery and any longer observed cooldown.

On a local level 90 monk, a Fierce Tiger Jab was followed by a
two-Chi Blackout Kick. In Wise Serpent the monk spent one Chi on Tiger
Palm. Against a Windroc in Nagrand, the realm recorded two successful
Expel Harm casts on the monk 16.349 seconds apart and confirmed the kill.

Warriors check rage before Thunder Clap and the other rage spenders.
The rotation uses the current modifiers when available and keeps the
base rage thresholds as a fallback. Retribution paladins wait for the
Holy Power needed for Templar's Verdict. An initial balance omitted
by the realm counts as zero for these spenders. An observed reduction
to zero cost allows the spell even before the first resource gain.

On the local realm, Thunder Clap hit five nearby attackers. Choosing
Arms reduced its estimated cost from 200 raw rage to 100. A Retribution
paladin also landed Templar's Verdict without a resource rejection.

The built-in rotation also checks shared cooldowns. It reads the
category from SpellCategories and its duration from SpellCooldowns,
separately from the global cooldown and the rotation's own spell delay.
For example, Crusader Strike and Hammer of the Righteous share 4.5
seconds. Flame Shock's 18-second refresh interval delays Earth Shock
for only the shared six seconds. The rotation keeps its per-spell
timers when the tables are missing. Battle Shout reserves a 1.5-second
global cooldown after a successful opener.

On the local realm, a paladin and warrior finished fights without the
previous `NOT_READY` responses to Hammer of the Righteous and Thunder
Clap. A shaman landed Earth Shock 8.5 seconds after the first Flame
Shock hit. Earth Shock landed six times. Neither shock returned `NOT_READY`.

When the realm reports the completion of a player cast, the rotation
counts the spell's individual cooldown from that confirmation. The
caster, spell ID and sequence must match the active cast. Lightning
Bolt has no individual cooldown and can be used again after its cast
and global cooldown finish. Local delays still apply if the client
cannot read the tables or match a completion packet.

A follow-up shaman fight recorded five Lava Burst hits and one
interrupted Lava Burst. The shortest interval between hits was 9.01
seconds, with no `NOT_READY` rejection.

Automatic combat stops its own repeated cast when a fight ends. This
also applies on target loss, retreat or timeout. A hunter can continue
to another target without a separate cancellation command. On the local
realm, two fights each recorded Auto Shot damage. Neither six-second
wait after combat produced the previous stream of `BAD_TARGETS` errors.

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
can also pass a creature GUID or a [unit reference](#use-a-unit-reference).
Use `threat all` to list visible creatures with nonempty tables.
These queries leave your target unchanged.

In `threat_state`, `victim_guid` identifies the last victim announced by
the realm if still on the list. It can be unknown. Members are sorted
by the server's integer threat values. `pct_of_max` compares each value
to the largest number and is null when all values are zero. A taunt can
make a lower-ranked member the victim. Use `age_ms` to check freshness.

Add `wait=4` to wait up to four seconds for the next table update on
one creature, including a removal or full clear. This can also report
`timed_out` or `left_view`. A normal query distinguishes `no_target`,
`no_threat_observed`, `observed` and `cleared`. The client drops the
table when the creature leaves view or you switch maps.

Two players attacked a Stormwind training dummy on an isolated 18414
realm. After Taunt, the warrior became the victim with 255 threat while
the paladin still had 325. When the paladin left, only the warrior
remained. The dummy cleared its table after combat.

## Combat log

Run `combat-log [GUID|all] [limit=N] [type=damage|heal|kill|summon|miss|instakill]` during play.
Omitting the GUID selects events involving the current character.
Use a [unit reference](#use-a-unit-reference) such as `@focus` to filter by a visible unit. The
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

The `misses` in [cast results](#confirm-a-cast) remain the initial
per-target results. A miss entry has no damage amount.

Two players dueled on an isolated build 18414 realm with test spells
provided for the scenario. During Cyclone, both saw immunity updates for
Corruption's aura (146739), which differed from the cast ID (172).
From 26 yards away, Fireball (133) initially listed the mage as a hit.
The mage activated Ice Block 279 ms later, before impact. Both players
received a separate miss with reason 7 (`IMMUNE`) and no Fireball damage
for that target. A control cast against an unprotected target dealt 1,027
points of damage.

## Character posture

Run `posture` to read the character's current pose, also included in `state`.
Use `sit`, `stand`, `kneel`, or `sleep` to change it. The result is
`confirmed` when the realm acknowledges the pose and `already_set` if
the character was already in it. The realm reports posture updates in
`posture_observed`.

Walking sends a stand request before moving a seated, kneeling, or sleeping
character. Use `emote NAME` to send a text emote to nearby units and players.

## Character sheet

Run `character-stats` to read the active character's current attributes,
armor, resistances, weapon damage, and combat ratings. WoWCli reads the
realm's player update fields. Run the command again after changing equipment
or gaining an aura to see the updated values.

- `attributes` and `attribute_modifiers` show the five primary attributes
  and the separate modifier fields.
- `defense` includes armor, each magic resistance, and percentages for block,
  dodge, and parry.
- `attack_power` uses the realm's value and multiplier. Weapon swing times
  are in milliseconds. The weapon rows include damage ranges and crit chances.
  Use `inventory-state` to see which weapons and shield are equipped.
- `spells` shows the cast time multiplier, healing bonus, and per-school
  damage bonuses and crit chances. Combat ratings are raw rating points.
- `inebriation` separates the current percentage from `aura_modifier`,
  the signed amount from effects that simulate inebriation. The realm
  classifies 0 as `sober`, 1–49 as `tipsy`, 50–89 as `drunk` and
  90–100 as `smashed`. A change of band emits `inebriation_changed`.
  Its `item_id` is null when no source item was reported. `last_change`
  retains your last such notice, even when the percentage later moves
  within the same band.

In a local session, item 2594 raised the reported percentage by 20
per use. The character crossed three bands and a nearby player
remained sober. Aura 65607 alone reported a modifier of 60 and
an actual percentage of zero.

Run `played-time` for a fresh pair of realm counters. The `played_time`
event reports the active character, GUID, current level, total time
played in seconds (`total_seconds`) and time played at that level
(`level_seconds`). Both counters advanced while online and continued
from the saved values after two characters reconnected to a local
build 18414 realm.

## Server time and the daily quest reset

Run `server-time` to ask the realm when daily quests reset. The
`server_time` event gives the current time and next reset as Unix seconds
(`server_time_unix`, `daily_reset_unix`) and UTC timestamps
(`server_time_utc`, `daily_reset_utc`). Use `daily_reset_in_seconds`
for a countdown independent of the client clock. If the realm sends an
out-of-range countdown, the reset fields are null. Query again after the
reset. Raid lockouts and the character's played time have separate clocks.

When available, `login_clock` preserves the realm's two local timestamps
at login, its game minutes per second and both advertised timezone labels.
These timestamps have minute precision and stay fixed until the next login.
For a current local clock and its measured UTC offset, use
[`calendar-list`](calendar.md). The realm can advertise a fixed timezone
label independent of its actual calendar clock.

On a local 18414 realm, consecutive queries two seconds apart reduced the
countdown by two seconds. The reset timestamp stayed the same after login.
A separate login and relog both advertised `Etc/UTC` but reported 20:10
local at 12:10 UTC. The calendar independently measured +480 minutes.

## Experience and level gains

Run `experience` to see the level cap, current XP, next threshold, XP
remaining, rested pool, and whether the character is resting or has XP
gains disabled. At the level cap, `remaining` is null. `state` keeps its
compact pair of current and next-level values.

```text
experience limit=0
kill 49871 count=1
experience limit=3
```

The default report includes the last 10 notifications in chronological
order. Set `limit` from 0 to 50. Only `xp_gain.amount` increases
`session_xp`. This total continues when older entries leave the list
and starts over on login or a character switch.

- `xp_gain` includes the total award. Kill awards include the victim GUID,
  base XP and bonus XP. Other sources omit the breakdown on the wire and
  those fields are null in the event.
- `area_discovered` carries the area ID and the exploration notice's
  `reported_xp`. The same award may already appear in `xp_gain`.
- `level_up` carries the new level and changes to base health, mana and
  the five primary attributes. Read `character-stats` for current values
  with gear and modifiers.

On an isolated build 18414 realm, eight 50 XP kills in Northshire raised
a paladin from level 1 to 2. The realm reported +31 base health and +1
to each primary attribute. The next threshold was 900 XP. A level 90
character reported no remaining XP.
Walking into Goldshire (area 87) generated an XP award of 45 and a
discovery notice for 45. The running total went from 400 to 445. After
relogin the level bar still read 45 of 900 and the session total was 0.
Selecting both options at the experience eliminator toggled
`xp_disabled` on and back off. Each change cost 10 gold on this realm.

## Spellbook and action bar

For shaman summons, see [inspect and recall individual totems](gameplay/totems.md).

Run `spellbook [NAME_OR_ID]` to list learned spells or search by name or ID.
Names and passive flags come from the extracted `Spell.dbc` and
`SpellMisc.dbc`. Each spell lists its slots in the latest observed action bar.

When a trainer unlocks a higher rank, `spellbook_changed` reports the
activated rank under `learned` and the previous one under `removed`.
The spell ID offered by the trainer can differ from both. On a downgrade
the lower rank becomes active again. The extra `rank_pairs` field keeps
the IDs in wire order. If the current spellbook cannot distinguish the
active side, the pair is reported without guessing a change. Use a new
login to refresh that spellbook. A rank change does not by itself confirm
a saved action button edit.

On a local realm, two players bought First Aid offer 3280 from trainer
2329. Both spellbooks immediately replaced 3273 with 3274 and still
showed only 3274 after relogging. Removing the higher rank in the test
fixture activated 3273 again.

- `action-bar [SLOT]` shows the occupied player buttons, or one slot from 1
  through 132. It reports the action kind, ID, and local name when available.
- `action-set SLOT SPELL_ID` assigns a learned spell. `action-clear SLOT`
  removes the assignment. Both commands report `sent` and show the request
  under `pending` until a new action bar snapshot arrives. A fresh login
  fetches the saved action bar.
- `action-cast SLOT [GUID] [timeout=SECONDS]` casts the spell in an observed
  player slot and returns the usual `cast_result`.

## Observe spell results

Each `spell_go` event carries the packet size and a single `spell` ID. Its
`data` includes the caster, cast source, explicit target, sequence, hit
GUIDs and miss reasons. GUIDs are decimal strings. A decoded event can come
from another player or an NPC, even without a pending `cast-confirm`.
An unsupported or truncated packet reports `spell=?`, `status=undecoded`
and a null `spell_id`. It cannot confirm a pending cast.

Check `hits` separately from `target_guid`. On the local 18414 realm,
Lothos Riftwaker (14387) cast 25139 on the player after quest 7848.
The event identified the player as the target, but the hit list was empty
and the player remained on map 0. Battle Shout (6673) had target GUID `"0"`
and three hits. The caster and a nearby party member observed the same
sequence, timestamp and hit list. The caster's `cast_result` matched them.

## Use a unit reference

After selecting a teammate, you can see who they are targeting and cast
a spell without copying either GUID.

```text
target Neryth
target-state @target
combat-state @target
face-target @target
cast-confirm 19750 @target
```

| Reference | Unit |
| --- | --- |
| `@self` | Your character |
| `@target` | Your selected unit |
| `@targettarget` | The unit your target has selected |
| `@focus` | Your [saved unit](group.md#keep-a-focus) |
| `@focustarget` | The unit your focus has selected |
| `@leader` | Your active group leader |
| `@tank`, `@healer` | The [only member assigned that role](group.md#target-a-party-slot-or-role), possibly yourself |
| `@party1` through `@party4` | Your party in roster order, skipping yourself |
| `@pet` | Your summoned pet |
| `@pettarget` | The unit currently selected by your pet |
| `@vehicle` | The visible vehicle you are riding, including as a passenger |

Use `combat-log @pettarget type=damage` to check the fight your pet is
in while keeping a different enemy selected. Use `auras @vehicle` or
`combat-state @vehicle` on board. These references are resolved for
each command, so a pet that stops attacking can lose its target. Keep
the GUID if you want to inspect that unit's combat log later.

In an isolated check, `@pettarget` followed a boar between two identical
training dummies while `@target` stayed on the nearer one. Both occupants
of a Demolisher resolved `@vehicle` to the same GUID. Each lost the
reference on leaving their seat.

Run `help @target` to list the commands that accept these references.
Each command resolves its unit from current observations. If the unit
is outside your view or missing, the command stops before sending a
request. If you need to keep acting on one particular unit even after
a target change, use `focus @target` or its GUID.

## Confirm a cast

Use `cast-confirm SPELL_ID [GUID|at=X,Y,Z] [timeout=SECONDS]` to wait for the realm's result.
`cast_result` reports `executed`, `rejected`, `cooldown` or `timed_out`.
`cooldown` means a known timer blocked the request locally.
The `spell_start` event reports the spell ID, caster, target, and cast time in
milliseconds. The client matches the spell and request sequence, and verifies the caster on a
success packet. A spell can execute and still miss its target. The result exposes
both hit GUIDs and miss reasons when supplied by the realm.

For learned replacements, both `cast-confirm` and `action-cast` send the
original action. The client checks the effective spell's reported cooldown
before sending and matches the original or replacement ID on the reply.
A replacement result includes `requested_spell_id` and `override_source`.
The realm checks specialization entries first, then talents and explicit
class or glyph replacements, then any applicable action-bar aura.

On a local Destruction warlock, slot 1 held Shadow Bolt (686) and executed
Incinerate (29722). Corruption (172) executed Immolate (348). After
learning Grimoire of Supremacy, Summon Imp (688) summoned a Fel Imp
(112866). After relogging with 78 seconds left on Dark Soul: Instability
(113858), retrying 77801 returned `cooldown` without sending a cast.
A paladin learned Fist of Justice (105593), cast it through 853, and
received `NOT_READY` on an immediate retry.

When an active aura replaces an action, send the learned spell ID as usual.
The client snapshots the active effect amount and checks its spell family
and mask against the local build 18414 tables. For a matching replacement,
`spell_id` is the ID returned by the realm, `requested_spell_id` is the
original action and `override_aura_id` identifies the aura. If the tables
are missing or the candidates disagree, only the original ID can match.

On the local 5.4.8 realm a staff-wielding monk requested Jab (100780).
Aura 108561 changed it to 108557. The two successful replies showed energy
100 → 60 in Fierce Tiger and mana 300,000 → 276,000 in Wise Serpent.
At 11 yards the same action returned `OUT_OF_RANGE` with both spell IDs.

On rejection, read `reason` and `reason_name`. The player's `combat-state`
keeps the numeric code under `last_cast_failure.result` with the same name
and cast sequence. Check the sequence before associating an earlier
failure with your latest command.

| Observed result | Next check |
| --- | --- |
| `LINE_OF_SIGHT` (50) | Find a clear sight line to the target. |
| `NO_POWER` (88) | Use `spell-cost SPELL_ID` to compare the resource cost and available amount. |
| `OUT_OF_RANGE` (100) | Check distance and move closer. |
| `REAGENTS` (103) | Look up `missing_item_id` with `item-info` when the realm supplies it. |

Optional `reason_args` holds the additional integers sent by the realm.
Unknown codes keep their numeric value and the label `UNKNOWN`.
For an executed spell, inspect `misses[].reason_name` separately.
Reflected spells can include `reflected_result_name`.

On an isolated build 18414 realm, casting Linen Bandage without cloth
reported item 2589. Flash of Light failed behind an obstruction, out of
range at 52 yards, and after the paladin exhausted her mana. In a duel,
Heroic Throw executed against Divine Shield with no hits and one
`IMMUNE` miss (7).

## Watch another unit cast

```text
cast-state @target
cast-state @focus wait=5
nearby-casts range=30
```

Use `cast-state` alone for your own spell. Supply a visible unit's GUID,
a teammate's name or a [unit reference](#use-a-unit-reference) to watch
another unit. With `wait=5` the command returns the current activity or
waits up to five seconds for one to begin. It follows the original unit
through changes of selection. It reports `left_view` if the unit vanishes
and `timed_out` if no activity appears. Without a wait, a snapshot can
report `no_cast_observed`.

`nearby-casts` lists other visible casters, ordered by estimated time
remaining. The optional range is measured in yards. Each row gives the
caster GUID, spell, explicit target when known, and the time estimate.
The client applies reported delays and channel updates. When a unit comes
into view mid-spell, `source=resume_cast_bar` means the realm supplied
both the original duration and a remaining timer. The cast sequence is
unknown. The unit's channel field identifies a channel. If the field is
the only information available, `source=channel_field` has no timing
estimate. Check `spell_interrupt` for a confirmed interruption.

On an isolated realm an observer arrived midway through a ten-second
Hearthstone cast and saw 5,031 ms left. Entering view during Eagle Eye
showed 56,286 ms remaining of a 60,000 ms channel. The caster's next
readings were within 170 ms of the observer's. Cancelling either spell
cleared the observer's cast bar.

On an isolated 18414 realm, one player saw another's 1,500 ms Flash
of Light and 6,000 ms First Aid channel. The watch cleared on completion
or cancellation and returned `left_view` during a transfer. In a duel,
the warrior waited for Flash of Light, used Pummel, and received the
matching interrupt log for spells 6552 and 19750.

## Confirm an interrupt

```text
interrupts
focus @target
interrupt 6552 @focus if-spell=19750 wait=4
```

`interrupts` lists learned spells with a direct interrupt effect in the
base rows of build 18414 `SpellEffect.dbc`. Scripted and indirect interrupts
may be absent. A null `cooldown` means no blocking timer was reported.
See `estimated_cooldown` for the separate local estimate.
The realm can still reject the ability.

Choose a spell from this list and a visible caster. Use a GUID, a teammate's
name or a [unit reference](#use-a-unit-reference). Face the caster and move
into range first. Without `wait`, the command checks once. With `wait=4`,
it waits up to four seconds for a cast or channel on that unit. The optional
`if-spell` checks the first activity it sees. A different spell immediately
returns `different_spell`. The command makes at most one attempt.

Check `request_sent` in `interrupt_result`. With no observed cast, an expired
wait, a lost target, a mismatched spell or an observed cooldown, it stays
false. For a sent request, `cast` contains the ordinary cast result. A matching
`spell_interrupt` log confirms `interrupted` only when the observed spell ID
also matches. A changed ID gives `interrupted_other_spell`. Other possible
outcomes include `rejected`, `missed` and `unconfirmed`. To cancel your own
spell, use [cast-stop](#stop-a-cast-or-channel).

In a duel on an isolated 18414 realm, the warrior skipped an idle target,
timed out on a second check and ignored Flash of Light with a different
filter. With the commands above, the log confirmed Pummel (6552) interrupted
Flash of Light (19750). The next check found no active cast.

## Stop a cast or channel

Run `cast-state` to see the spell ID and estimated time remaining for the
current player's cast or channel. Start a spell with `cast` or an item with
`use-item` when you want to issue another command during the cast.

Use `cast-stop [SPELL_ID]` to interrupt the observed spell. When you provide
an ID, use the one shown in `cast-state`. A spell such as Fishing can start
a channel with a different ID. `cast_stop_result` reports `interrupted`
when the realm sends a matching interruption. An ordinary completion during the request reports
`completed` for a cast or `ended` for a channel. `unconfirmed` means the
realm's result has yet to arrive.

## Tortos shell kicks

In the Throne of Thunder, `tortos status` reports Tortos's observed Fury,
Furious Stone Breath, and visible Whirl Turtles. Damage a Whirl Turtle
until it shows `ready: true`. Use a GUID from the status output to choose
a particular shell.

```text
tortos status
tortos aim
tortos interrupt timeout=90
```

`tortos aim` moves behind the blocked shell and faces Tortos. Use
`tortos kick` to kick immediately or `tortos interrupt` to wait for the
breath before kicking. The client reports the kick and boss hit
separately. It reports `breath_interrupted` when the realm identifies
the selected shell as the source of the successful interrupt.
The `spell_interrupt` event also exposes the caster, target, interrupt
spell, and interrupted spell for other observed interrupts.

An ordinary mage on an isolated build 18414 realm pulled Tortos in
a 10-player normal raid. The mage hit a naturally summoned Whirl
Turtle until its shell locked, aimed it, and interrupted the breath.
The fixture reduced creature damage and turtle health, and raised
the mage's base health.

## Commander Vo'jak's defense

At the Siege of Niuzao Temple defense platform, `vojak status` shows Yang
Ironclaw's availability, clickable Mantid Tar Kegs, visible attackable
enemies, and nearby tar puddles.

```text
vojak start
vojak pickup timeout=40
vojak status
vojak throw X,Y,Z
```

Clear the nearby Sik'thik Warden before starting the defense.
`vojak start` approaches Yang Ironclaw and selects his defense option.
`vojak pickup` approaches a keg delivered by a helper and waits for the
carrying aura. Pass a keg GUID to choose a specific visible keg.
`vojak throw` accepts ground coordinates or an enemy GUID from `vojak status`.
With an enemy GUID, it aims at that enemy's observed position at cast time.
`deployed` confirms that the carry aura ended and the server logged the
character summoning a puddle. The result includes its GUID, and subsequent
status output reports the Caustic Tar aura on affected enemies.

An ordinary mage on an isolated heroic 5.4.8 realm started the defense,
picked up two kegs delivered by the helpers, and threw one at ground
coordinates and the other at the first wave. The server logged both
puddle summons from the character and reported Caustic Tar on four
Swarmers. The fixture placed the character on the platform after
Jin'bak and adjusted health for solo verification.

## General Pa'valak's Siege Explosives

In Siege of Niuzao Temple, Pa'valak's Bulwark phase brings in sappers
that drop Siege Explosives. `pavalak status` reports the shield and the
nearby explosives, including which ones are armed or still clickable.

```text
pavalak status
pavalak pickup
pavalak throw
```

Add the explosive's GUID to `pavalak pickup` to choose a particular one.
The pickup is confirmed by the carried-explosive aura. `pavalak throw`
aims at Pa'valak's current position. Pass `X,Y,Z` to aim at another ground
point. The result reports aura consumption separately from observed
blast damage, including damage absorbed by the boss's shield.

If a visible explosive cannot be reached on foot, the pickup reports
`bomb_unreachable`. In the current LoA-Pandaria build, the native drop
can remain at the sapper's flight height.

An ordinary Frost mage in an isolated build 18414 realm picked up two
sapper drops and threw them with `pavalak throw` and a ground-targeted
`cast-confirm`. The realm recorded 400,000 and 419,999 damage absorbed by
Bulwark. The fixture assigned the drop spells a walkable destination
and raised the test character's health.

## Echo of Baine's totems

In End Time, `baine status` shows Baine's position and health, visible
clickable totems, and whether the character is carrying one. During the
encounter, use these commands to send a totem back at Baine:

```text
baine status
baine pickup timeout=35
baine throw
```

`baine pickup` waits for the nearest clickable totem, walks within reach,
and confirms the carrying aura. Add a totem GUID to choose a specific
visible totem. `baine throw` targets Baine's observed position and reports
`hit` when the combat log records the character's returned totem damaging
Baine. If the server executes the cast without a matching damage event,
the command reports `impact_unconfirmed`.

An ordinary mage on an isolated 5.4.8 realm pulled Baine, picked up the
totem that his encounter spawned, and threw it back. The server removed
the carrying aura and logged 271,570 damage to Baine from spell 101602.
The fixture placed the test character on the platform and increased the
character’s health for the solo run.

## Murozond's Hourglass of Time

During the final fight in End Time, check the visible Hourglass of Time,
Distortion Bombs and your Temporal Blast stacks with `murozond status`.
Use `murozond rewind` to approach the Hourglass and use it once.

```text
murozond status
murozond rewind timeout=20
```

The client confirms the rewind when the server reports a lower shared
charge count. The result includes the remaining charges, before and after
health and Temporal Blast stacks, and the observed bombs that disappeared.
The server can leave the starting charge count unreported, so `charges`
is `null` until a current count arrives. The command reports `no_charges`
when the server has reported zero for the active encounter. If a distant
approach reports `hourglass_unreachable`, use
`goto-path 4115,-429,122.314` to move near the Hourglass and retry.

On an isolated heroic 5.4.8 realm, an ordinary mage opened the fight,
walked to the Hourglass, and used all five rewinds. The first removed
two bombs, cleared Temporal Blast, and restored full health. Frost
Nova had returned server failure 70 before the rewind and succeeded
immediately afterward. The fixture saved both prior echoes as defeated
and increased the mage’s health for the solo test.

## Feng the Accursed's Spirit Crystals

In Mogu'shan Vaults, `feng status` shows the current phase, both Spirit
Crystals, reversible debuffs on visible group members, and the skills
that the server has granted to your character.

```text
feng status
feng claim reversal
feng shroud ALLY_GUID
feng reflect
```

Claim a crystal on a tank during combat. `feng shroud` targets a visible
group member and reports `copied` when the temporary reversal appears.
Then `feng reflect` uses that exact temporary spell. A targeted reversal
uses Feng by default and can take an enemy GUID. A self or area reversal
uses its native targeting.

The other tank can run `feng claim barrier` and `feng barrier` to deploy
Nullification Barrier. The result includes the new area GUIDs and the
group members with the observed protection aura.

On an isolated 10-player normal 5.4.8 realm, two ordinary Protection
Warriors grouped and each claimed one crystal. Shroud copied Flaming
Spear from the other tank. The server confirmed that the reversal hit
Feng and restored the Shroud action. The barrier produced three area
objects and applied its protection aura to both tanks. The fixture
preset the Stone Guard and the lead-in event, scaled Feng’s health and
damage, and increased test character health.

## Halion in the Ruby Sanctum

Use `halion status` on map 724 to check your realm, the attackable
Halions visible there, and the portals leading to the other side.

```text
halion status
halion enter
halion status
halion leave
```

- `bosses` shows each GUID separately, with targets in combat first.
  Check the GUIDs if you see more than one Halion in the same realm.
- `portal_action` tells you which direction applies. `portals` lists
  the matching game objects by distance, including interaction blocks.
- `halion enter [GUID] [timeout=SECONDS]` and
  `halion leave [GUID] [timeout=SECONDS]` choose the nearest usable portal
  or the exact GUID supplied. The 15-second default covers walking to
  the portal and checking the result. If the chosen portal disappears,
  the client stops without clicking a substitute.
- `entered` and `left` require a change to your own Twilight Realm aura
  (`74807`). Your position can stay the same. If the aura does not
  change, the result is `phase_unconfirmed`. If there is no usable
  portal, the result is `portal_unavailable`.
- In the final phase, `corporeality` reports the physical and twilight
  percentages. It stays null until the realm enables the display and
  both percentages add up to 100.

On an isolated 5.4.8 realm, three players defeated the three prerequisite
bosses and engaged Halion. One player walked to portal `202794` from
30.71 yards away using its GUID. Another used automatic selection. Both
gained `74807`. The player who stayed outside still saw the entrance.

The final phase displayed 50% on each side. Neither player in twilight
saw exit `202796`. The encounter requests spell `300002` while the exit
script is bound to `203751`. Both spells exist in the test database.
Of the two, only `203751` has the two summon effects for `202796`
in `spelleffect_dbc`.
In a separate check, a test GM placed temporary entrance and exit objects
during combat. Both ordinary players then entered and returned. Their
positions stayed unchanged on exit as `74807` cleared.

Rejoining after General Zarithrian died produced additional physical
Halions. A second group stayed online from that kill until the final
phase. It saw one physical Halion and two twilight Halions with distinct
GUIDs.

## Kalecgos's Spectral Rift

At Kalecgos in Sunwell Plateau, check for temporary rifts and your current
floor with `kalecgos status`.

```text
kalecgos status
kalecgos enter timeout=35
kalecgos status
```

`kalecgos enter [GUID] [timeout=SECONDS]` waits up to 35 seconds by default
for the nearest usable rift during combat, walks to it and clicks once.
The timeout covers the whole operation. Supplying a GUID selects only that
rift. A missing or expired selection returns `rift_unavailable`. While
`exhausted` is true, wait for aura `44867` to clear before retrying.

Use `floor` and `spectral_aura` together. Entry requires a fresh transfer,
aura `46021` and a position on the lower floor. The result includes the
selected `rift_guid` and the observed position. `wrong_floor` means that
the player acquired the aura but did not reach the expected floor.
`transfer_unconfirmed` means a required transfer or aura update is missing.

In two isolated raids, ordinary players used rifts spawned by Spectral
Blast. The realm applied the aura but placed the players on the dragon
floor near Z 53.08. Teammates confirmed that height. The destination of
spell `46019` is near Z -74.56. After exhaustion expired, one player
walked to a selected rift from 30.36 yards away and observed the same
result. Access to the lower encounter remains unverified.

## Gara'jal's Spirit Realm

In Mogu'shan Vaults, `garajal status` shows your realm, the remaining
Spirit Realm or Banishment time, visible Spirit Totems and enemies, and
whether the temporary return action is ready.

```text
garajal status
garajal enter SPELL_ID [TOTEM_GUID]
garajal return
garajal sever SPELL_ID [SEVERER_GUID]
```

`garajal enter` moves into the totem's crossing range and casts a known
damage spell once. It confirms arrival from the Crossed Over and Life's
Fragile Thread auras. If the totem survives, use another damage cast.
The command reports Voodoo Doll or Frail Soul while either condition
prevents a normal crossing.

In the Spirit Realm, heal to full with normal healing spells and wait for
`return_ready` to become true. `garajal return` uses the server-granted
Soul Back ability and waits for the crossing auras to clear. A banished
tank uses `garajal sever` against a visible Severer of Souls. The result
reports whether the tank's Banishment aura actually cleared.

Two ordinary player accounts verified the flow on an isolated 5.4.8
realm in 10-player Normal. The paladin walked into range of a normally
spawned totem, crossed at 10% health, healed to unlock Soul Back, and
returned to the physical realm. Voodoo Doll blocked totem entry for the
warrior, who later killed the Severer with Heroic Throw and received
confirmation that Banishment had ended. The fixture preset the earlier
encounters, adjusted the boss's starting position, and scaled creature
combat stats and player health.

## Spirit Kings party rescues

In Mogu'shan Vaults, `spirit-kings status` shows each visible king, the
approaching handoff, Pinning Arrows and affected party members. Use
these commands on the character who will take the next king.

```text
spirit-kings status
spirit-kings approach
spirit-kings wait-active subetai timeout=20
spirit-kings free SPELL_ID [ALLY]
spirit-kings break-shout SPELL_ID ALLY
spirit-kings wait-complete timeout=20
```

- `incoming` lists unattackable kings with the activation visual
  (118212). Before finishing the current king, use `approach` to walk
  to the announced one. It requires a single marked king and a ground
  route. `positioned` reports the local distance, within 2.5 yards.
  A lost mark stops the walk. After `character_pinned`, have a teammate
  free you and try again.
- `active` lists attackable kings in combat. `wait-active` accepts
  `qiang`, `subetai`, `meng` or `zian` and returns the target GUID once
  that king engages. Use your usual combat commands to pick up the
  target. Watch for the next mark before switching.
- `free` aims a known damage spell at the Pinning Arrow on an ally.
  Supply a name or GUID, or omit it if exactly one other visible
  member has a targetable arrow. `break-shout` aims the spell at an
  ally affected by Maddening Shout. Stay within spell range. If an
  aura persists, another hit may be needed. A rescue succeeds when
  the ally stays visible and the aura clears.
- `wait-complete` confirms the exit passage (213373) has opened.
  Once open, both wait commands report `completed` and the active and
  incoming lists clear, even if a king remains visible during cleanup.
  If the door is outside view, `exit_state` is `unknown`. A timeout
  alone cannot distinguish a wipe from a delayed transition.

`approach` defaults to 20 seconds. Waits and rescues default to 10.
Append `timeout=SECONDS` to change the limit.

Two ordinary characters cleared 10-player Normal on an isolated 5.4.8
realm. The fixture preset earlier encounters, adjusted combat stats
and reduced the shout's absorb amount. The kings used their original
spawns and cast their own abilities. The party freed both characters
from arrows and broke Maddening Shout. A second client checked all
three approach distances. Both players saw the exit open and confirmed
completion against the instance save. In a separate attempt with both
players away from Subetai, the fight reset during the handoff.

## Elegon's platform and energy lanes

`elegon status` shows the Celestial Control Console, the actual Energy
Platform state, your Overcharged stacks, and the visible Energy Charges
and Empyreal Foci.

```text
elegon status
elegon start
elegon clear-overcharge
elegon charge SPELL_ID [LANE|GUID]
elegon focus SPELL_ID LANE|GUID
elegon wait-platform present|absent
```

Use `start` after the Spirit Kings to activate the control console.
The command waits for the platform to appear and Elegon to become
attackable. Use `clear-overcharge` during a stable platform phase. It
checks for an accessible landing on the outer ring, exits the platform,
and waits for the server to remove Touch of the Titans and Overcharged.

The six lanes are `northwest`, `north`, `northeast`, `southeast`, `south`,
and `southwest`. Each charge follows the lane of its destination focus.
Omit the lane for `charge` to select the closest attackable charge. Both
combat commands cast the supplied damage spell once. A successful cast
and a destroyed charge or depleted focus have separate results.
Use `wait-platform absent` to confirm the retraction. Wait for
`wait-platform present` to succeed before crossing the center.

Two ordinary characters verified the loop on an isolated 5.4.8 realm
in 10-player Normal. They walked to the console, removed Overcharged by
walking onto the outer ring, observed all six charge lanes, and destroyed
the northbound charge. After the platform retracted, they depleted all
six foci and confirmed the platform's return. The fixture preset the
preceding encounters, scaled combat stats, and used test administrator
placement at points on the outer ring beside the conduit lines.

## Will of the Emperor's Devastating Combo

After defeating Elegon, use the Ancient Control Console to start Will
of the Emperor. The construct waves begin before Qin-xi and Jan-xi
become attackable.

```text
emperor status
emperor start
emperor wait-bosses
emperor dodge [qin|jan]
emperor combo qin|jan
emperor strike qin|jan
```

`status` reports Qin-xi and Jan-xi separately, including their current
warnings, your Growing Opportunity stacks, and whether the server has
granted Opportunistic Strike. A warning includes its direction, origin,
and remaining time when available.

`dodge` follows one warning, keeps a safe position when possible, and
uses the ground mesh when it needs to move. Stay within range of your
selected boss to earn Growing Opportunity. Both bosses contribute to
the same stack counter. The result reports the actual movement and
the stack increase or strike grant observed from the server.

`combo` follows successive warnings and uses Opportunistic Strike on
the chosen boss as soon as the grant appears. You can also use
`strike` while the grant is active. `strike_landed` requires a
server-confirmed hit on the chosen boss.

Two ordinary characters tested the encounter on an isolated 5.4.8 realm
in 10-player Normal. The console started the construct waves, and both
bosses became attackable. The paladin kept safe positions for several
arcs, walked out of Stomp range, earned the temporary strike, and landed
it on Qin-xi. An earlier late move returned the Stomp damage and an
unconfirmed dodge result. The fixture preset earlier encounters, adjusted
combat stats, and used administrator placement before the fight.

## Garalon's Pheromones and legs

`garalon status` shows the visible Pheromone carriers, Pungency stacks
and duration, Pheromone Trails, and the state of each leg. The body GUID
is available for a normal pull after the encounter opens.

```text
garalon status
garalon handoff ALLY
garalon aim LEG
garalon break SPELL_ID [LEG]
garalon wait-repair LEG
```

Supply the other party member's name or GUID for `handoff`. Run it as
either the carrier or the intended receiver. WoWCli walks into range
for the server's periodic transfer and confirms both aura changes.
Keep other players clear of the handoff.

The legs are `front-right`, `front-left`, `back-left`, and `back-right`.
You can also use a leg GUID. `aim` walks toward the chosen leg and
waits for its Weak Points aura. `break` casts one known damage spell.
A hit and a broken leg have separate results. `wait-repair` waits for
a previously broken leg to become attackable again.

Two ordinary party members tested the encounter on an isolated 5.4.8
realm in 10-player Normal. They verified handoffs initiated by the
recipient and by the carrier in separate runs. They identified all
four legs, obtained the front-left Weak Points aura, broke that leg,
and observed the same leg become attackable after Mend Leg.
The fixture preset earlier encounters, adjusted Garalon's initial
spawn and combat stats, and used administrator placement before the
pull.

## Wind Lord Mel'jarak's spears, prisons, and resin

`meljarak status` shows weapon racks, nearby adds, spear control,
Amber Prisons and their visible party members, personal debuffs, and
the positions of resin pools and Wind Bombs.

```text
meljarak status
meljarak take-spear [RACK_GUID]
meljarak spear ADD_GUID
meljarak free ALLY_OR_PRISON_GUID
meljarak clear-resin X,Y,Z
```

Actions accept `timeout=SECONDS`. `take-spear` walks to the nearest
available rack unless a GUID is supplied. A ready result confirms the
extra-action aura. For `spear`, choose an add GUID from the status output.
The result confirms that the spear aura stays on the target through a
brief interval in which Watchful Eye can clear it during combat. `control_limits` shows the encounter's limit for
its observed aura and difficulty. `speared_count` counts visible
Impaling Spear auras. Include other crowd-control effects when
coordinating the raid's total.

WoWCli matches each prison to a visible trapped party member. If the
server omits the creator, the prison must be next to exactly one
visible trapped player for the client to resolve it.

Use the trapped party member's name or GUID, or the prison's GUID, with
`free`. Rescue is confirmed when the prison despawns, the ally loses
the prison aura, and the rescuer gains Amber Residue. A trapped player
or a player with residue has to wait for another party member to act.

With Corrosive Resin, choose a reachable destination away from the
group, existing pools, and bombs. The selected route is where the new
pools will drop. `clear-resin` stops when the aura clears or the
destination is reached. The result reports the remaining stacks if the
route ends with the aura active, including when an Amber-Trapper
reapplies it during movement.

Two ordinary party members tested these actions on an isolated 5.4.8
realm in 10-player Normal. They took a spear from a native rack,
controlled a Battle-Mender, identified the same prison from both
clients, and confirmed the escape and the rescuer's Amber Residue.
They moved to clear five resin stacks and observed five new pools.
The fixture preset earlier encounters, adjusted combat stats, and
used administrator placement before the pull.

## Amber-Shaper Un'sok's Mutated Construct

`unsok status` reports the encounter phase it can see, the character's
incoming Reshape Life, mutation, Willpower, health, Break Free
availability, Amber Explosion casts, and nearby Burning Amber.

```text
unsok status
unsok swap [timeout=35]
unsok strike [boss|monstrosity|GUID]
unsok interrupt
unsok struggle
unsok consume
unsok break-free
```

In phase one, run `unsok swap` on both tanks just after the pull, before
Amber Scalpel. The current tank uses the cast to walk out to about
34 yards on a complete navigation path. This gives the construct time
to gain Willpower before a melee hit can trigger Destroy Will. The
other tank stays in taunt range. If needed, that tank taunts as soon
as the transformation lands. Within 25 yards, the client tries earlier
during the last 1.25 seconds of the channel. Use `unsok status` to
check `boss_target_guid` and visible teammates in `party`.

The transformed player receives `construct_ready` after gaining
Willpower. The other player receives `tank_swap_confirmed` after the
taunt hits, the boss targets them, and their teammate survives with
positive Willpower. `tank_held` means the player kept the boss without
using a taunt. If the target dies, `ally_dead` can include a successful
cast receipt.

Use `strike` for Amber Strike. Its result distinguishes a hit from a
confirmed Destabilize aura. `interrupt` waits for the Amber
Monstrosity's explosion cast and strikes to interrupt it. `struggle`
waits for the explosion cast on your own construct and uses Struggle
for Control. Both commands check the server's cast outcome. Struggle
for Control briefly stuns the construct. Resume other actions after
the stun ends.

`consume` walks into range of nearby Burning Amber when needed and
observes the pool despawn and the construct gain a buff or Willpower.
The result includes the previous and current Willpower when observed.
`break-free` verifies the character survives and loses the mutation.
The server permits it at 20 percent health or lower in the first two
phases. All actions accept `timeout=SECONDS`.

Two ordinary characters verified the construct actions in an isolated
5.4.8 10-player Normal instance. The fixture preset the earlier
encounters, adjusted combat stats, applied the native transformation
aura, and set up a Living Amber, a Monstrosity, and the health
threshold. The ordinary character applied Destabilize, interrupted
both explosion casts, consumed the pool left by the Living Amber,
and broke free. Willpower rose from 83 to 99 after the pool was
consumed.

Two separate 10-player Normal checks reversed the roles of a
Protection warrior and a Protection paladin. The fixture preset the
four preceding bosses and adjusted combat stats. Both tanks used
`swap` during the natural opening phase. In each check the transformed
tank received 99 Willpower, and both clients and an independent observer
confirmed the new boss target. A control run in melee range recorded a
successful taunt and a dead teammate.

## Grand Empress Shek'zeer's fields and resin traps

`shekzeer status` shows the boss's observed energy and target, party
members with Eyes of the Empress or Cry of Terror, and the positions of
fields, resin, traps, and royal guards.

```text
shekzeer status
shekzeer shelter [FIELD_GUID]
shekzeer pickup [POOL_GUID]
shekzeer merge ALLY
shekzeer deposit [RESIN_GUID]
shekzeer lure GUARD_GUID [TRAP_GUID]
```

`shelter` walks a character affected by Cry of Terror into a visible
Dissonance Field and verifies that the character reached the field
while still carrying the debuff. A field's health and corruption
appear in the status output.

Use `pickup` to walk onto a Sticky Resin pool. Two carriers can use
`merge ALLY`, where `ALLY` is the other party member's name or GUID,
to form Bubbling Resin. Both players lose their carrying aura when
the new resin appears. Use `deposit` with additional resin to build
its stacks until the Amber Trap becomes active.

`lure` moves past a trap while the specified guard is targeting you.
The result checks the guard's Trapped aura near the trap. All actions
accept `timeout=SECONDS`.

Two ordinary group members tested the commands in an isolated
5.4.8 10-player Normal instance. In the encounter they observed Eyes
of the Empress, both fields, and the retreat with royal guards. The
fixture also placed native encounter objects and applied the Cry of
Terror aura for a controlled comparison. The same Cry damaged a
nearby ally before entering the field and after leaving. No damage
from that Cry was recorded during 4.4 seconds inside while the aura
was active. The pair picked up and merged resin, armed the trap, and
lured a Reaver until the server applied the Trapped aura.

## Blade Lord Ta'yak's spread, shared strike, and storm

`tayak status` reports the visible boss phase, the active storm end,
the Unseen Strike target, visible party debuffs, and observed tornadoes.

```text
tayak status
tayak spread
tayak stack timeout=45
tayak cross timeout=90
```

`spread` finds a walkable position at least ten yards from visible
party members to limit Wind Step splash. It stops if an Unseen Strike
mark appears or a Tempest Slash tornado approaches the route.

`stack` waits for a party member to be marked by Unseen Strike. The
marked player holds position while other players close in. The result
is `strike_shared` once the server reports Ta'yak's strike damage to
the local player and at least one visible teammate. Marks and hits
from the instructors are ignored even when the spell ID matches.

`cross` walks the storm hall in short steps and uses storm tornado
trajectories to avoid occupied lanes. If a tornado catches the character,
the command waits for the server to release the passenger and then
replans. An observed reversal returns `storm_reversed` during a crossing.
Run `cross` again to follow the storm to the new end. The client can
use the winds and tornado trajectories while Ta'yak is out of sight.
It reports `storm_crossed` only within seven yards of the destination
with the boss present there and a storm aura active. If the server
does not release a passenger, `vehicle_release_unconfirmed` includes
the vehicle entry.

Two ordinary characters tested these commands in an isolated 5.4.8
10-player Normal instance. The fixture set the intro event to SPECIAL,
cleared the instructors, raised player health, reduced creature damage,
and advanced the boss to the two storm thresholds. The characters
spread beyond ten yards and observed the self-applied Wind Step bleed.
An independent client confirmed both endpoints in the same storm.

During natural Unseen Strike attempts both players were alive when
the instance changed to FAIL after the mark appeared. The clients
reported `strike_unconfirmed`. For a separate check, the fixture made
Ta'yak cast the mark (123017) and cone attack (122994) directly. Both
clients observed the group stack and the same two damage events.

## Immerseus's split phase

In Siege of Orgrimmar, `immerseus status` shows the encounter phase,
corruption, and visible puddles. Each puddle includes its entry, health,
position, distance to the boss, and purification state.

```text
immerseus status
immerseus damage SPELL_ID [GUID]
immerseus heal SPELL_ID [GUID]
immerseus wait-reform timeout=90
```

Use a damage spell on Sha Puddles (`71603`) and a healing spell on
Contaminated Puddles (`71604`). Use spell IDs known by the current character.
When you omit the GUID, the client selects the nearest eligible puddle of
that type. Move into spell range using the positions in `immerseus status`.
Each command faces the target and casts once. The result shows which impact
the server reported, and `purified` requires the server's
Purified aura after the heal. The status also shows personal Sha Residue
and Purified Residue. `wait-reform` reports the corruption change from the
server when Immerseus reforms.

On an isolated 10-player normal 5.4.8 realm, an ordinary priest triggered
a split with 20 puddles, purified one with Flash Heal, and destroyed one
with Smite. The server then reformed Immerseus at 98 corruption, down
from 100. The fixture saved the defenders as defeated and adjusted boss,
puddle, and character health for solo testing.

## Check cooldown modifiers

Use `cooldown-modifiers` to request current category adjustments from the
realm. Filter by category with `cooldown-modifiers category=1176`, or use
`cooldown-modifiers spell=8690` with the local Spell and SpellCategories
tables. The filter uses the cooldown category, which can differ from the
spell's charge category.

In `cooldown_modifiers`, negative `adjustment_ms` shortens recovery and
positive values extend it. A received empty list means no matching adjustment.
A timeout gives `unconfirmed` and a null list. These adjustments describe
how a new cooldown is calculated. Use `cooldowns` for running timers.

On an isolated build 18414 realm the fixture applied Hasty Hearth (83944).
Both filters showed a reduction of 900000 ms for category 1176. Blink
(category 44) was unaffected. Removing the aura restored the empty result.

## Check spell and item cooldowns

Use `cooldowns` to see active cooldowns for the current character. Use
`cooldowns spell=59544` or `cooldowns item=6948` to filter the report. The
`history_received` field confirms receipt of the realm's login snapshot.
`observed` includes the spell and shared category timers, in milliseconds,
along with the item ID when reported. The `on_hold` field identifies a
cooldown that is waiting for a server event.

After your character releases a spell, `estimated_spells` shows the
individual and category timers for that spell from the extracted tables.
For example, `cooldowns spell=6552` tracks Pummel through category 88.
These estimates skip charge-based abilities, item casts and triggered
spells with no sequence. Look up [spell charges](#check-skill-charges)
separately. A talent, aura or encounter rule can change the true duration.
An estimate alone never blocks a manual request. The [starter rotation](gameplay/rotations.md)
can wait or choose a different spell. Explicit timer updates, clears
and login history take priority.

The `estimated_global_cooldowns` list uses the same spell start events
as `combat-state`. In a spell query it shows only the matching start
recovery category. Its `spell_id` identifies the spell that started the
timer. For example, `cooldowns spell=35395` can show Blessing of Kings
(20217) in category 133. Item queries exclude these global timers.

With the extracted tables, `cooldowns spell=ID` also checks timers started
by other spells in the same category. `spell_id` stays set to the requested
spell. `shared_from_spell_id` identifies the spell that started the timer.
Only the category duration carries over. An unfiltered query still lists
the original timer once. A skill with no category data keeps its direct
timer checks.

```text
cast-confirm 469
cooldowns spell=6673
cast-confirm 6673
```

On an isolated realm, Commanding Shout (469) put Battle Shout (6673)
on shared cooldown 1261. Before relogging, the query showed an estimate
of 58 seconds and the realm rejected Battle Shout with `NOT_READY`.
After relogging, the realm reported about 31 seconds remaining.
`cast-confirm` returned `cooldown` with a null `cast_sequence`.
Battle Shout executed once the category timer expired.

On an isolated 18414 realm, Pummel's estimated category timer counted
down from a 15-second base and expired. Divine Shield (642) first showed
a 300-second individual estimate. After relogging the server supplied
the remaining time and an early recast returned `cooldown`.

Equipping an item with a usable effect can produce `item_equip_cooldown`.
Run `cooldowns item=55814` or filter by the reported spell ID.
The realm sends the item's GUID and spell ID. The 30-second estimate comes
from `Player::ApplyEquipCooldown` on this build. Look for `source=equip`
in `estimated_items`. The estimate never blocks item use. A server timer
takes priority, and a successful use replaces the equip estimate.

On an isolated 5.4.8 realm, equipping Magnetite Mirror (55814) showed about
29 seconds remaining in both `cooldowns item=55814` and `cooldowns spell=91351`.
An immediate use returned `NOT_READY`. Once the estimate expired, the item
worked and the report switched to its 90-second use cooldown and 15-second
category cooldown.

After a confirmed item cast, `estimated_items` tracks the base duration
from the extracted client data. `use-item-confirm` may include that estimate
if the ensuing request times out. When a cooldown for the requested spell
or item is confirmed by the realm, `cast-confirm` and `use-item-confirm`
return `cooldown` with the observed timer and an empty cast sequence.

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

## Select a unit and aim a spell

- `select-nearest ENTRY` selects the nearest visible matching creature
  or game object. Check `target-state` before taking an action.
- `attack-stop` requests an end to melee auto-attacks and returns immediately.
  Use `attack-stop wait=2` to wait up to two seconds for a new stop for
  your character and its observed target. Read `attack_stop_result` for
  `stopped` or `unconfirmed`. The server can stay silent when you are
  already idle. A creature can keep attacking you after you stop swinging.
- `cast-on SPELL_ID ENTRY [range=R] [min=M] [go=1]` approaches a matching
  unit, faces it and casts. The default approach range is 20 yards.
  Use `min=8` for an ability that needs a gap or `go=1` for a game object.
- `cast-at SPELL_ID X,Y,Z` aims a ground spell at world coordinates.
- `probe-attack ENTRY at=X,Y,Z [seconds=S]` approaches the matching unit
  closest to the given point and **starts a real melee attack**. It counts
  hits and damage for five seconds by default, then requests a stop.
- `react SECONDS map=KEY:SPELL,... [until=COND]` casts in response to new
  chat lines. Matching ignores case and treats underscores in a key as
  spaces. Use a distinctive scripted prompt in a trusted setting because
  a player message can also trigger the cast.

## Fight one specific creature

First find the intended creature with `nearby 100 kind=unit entry=40421`.
Substitute the GUID from that row in the second command.

```text
nearby 100 kind=unit entry=40421
kill 40421 guid=17379564568895815683 timeout=45
```

The GUID can be decimal or hexadecimal. The entry and GUID must refer to
the same visible creature. The command makes a single attempt, stops if the
target disappears or the player dies, and never picks another attacker or
a replacement of the same entry. Omit `count` or use `count=1`. You can
still request `loot=1` or `nopet=1`. Omit `guid` for ordinary multi-target
combat and corpse recovery.

Read `kill_result` to decide what to do next.

| Status | Observation |
| --- | --- |
| `dead` | The client observed the target die during this attempt. |
| `already_dead`, `gone` | The target was already dead or disappeared. Check nearby units again. |
| `target_mismatch`, `position_unknown` | Check the entry, GUID and observed location before retrying. |
| `tapped`, `not_attackable`, `too_strong` | The target is claimed, unavailable or excluded by careful mode. |
| `goal_met` | The requested quest or stop condition was already satisfied. |
| `yielded`, `evade` | The target yielded or the fight could no longer progress. |
| `died`, `character_unavailable` | Check the player and recover before retrying. |
| `timed_out` | The action budget expired. The matching `combat_timeout` also includes the GUID. |

`kills` counts deaths observed by this command. More than one party member
can observe the same death. `killer_guid` comes from a new party kill record
for this target, or is null when no matching record was observed. Check
quest objectives separately for credit.

Temporary creatures may disappear immediately after death. Both automatic
and GUID-targeted combat count the death if a fresh kill event identifies
that GUID during the fight on the same map. The client skips looting a
vanished body. Loss of visibility alone gives no credit.

On the local realm, two temporary Bonepicker Felfeeders (5983) vanished
before a final health check. A targeted attempt returned `dead` with the
monk's GUID, and automatic selection stopped at one kill on the other.
Retrying either GUID returned `gone` with zero kills.

In a local Ruby Sanctum group, two characters targeted the same Charscale
Invoker among several with entry `40417`. Both reported `dead` with the
same `killer_guid`. The approaching player stopped over 100 yards away
while another Invoker remained alive. Retrying the dead GUID returned
`already_dead` with zero kills and no killer.

## Check the result of automatic combat

```text
kill 3098 count=2 quest=25126 loot=1 timeout=50
quest-journal 25126
kill 3098 quest=25126 until=obj:25126:0:2 timeout=10
kill 3098 quest=25126 loot=1 timeout=70
```

Read `kill_result` at the end of a command. Automatic selection returns
`goal_met`, `stopped` or `timed_out`. For `goal_met`, `reason` identifies
the first satisfied rule in this order.

| Reason | Meaning |
| --- | --- |
| `count` | This command reached `count=N`. With no quest, the default is one. |
| `condition` | `until=` is true, including when the command started. |
| `quest_complete` or `quest_rewarded` | The quest can be turned in or has already been rewarded. |
| `quest_credit` | The objective for this creature entry reached its required count. |

`kills` is local to this command. It includes `confirmed_deaths` and
`quest_only_credits`. The latter covers a matching opponent that yielded
or vanished while the quest advanced. Killing an unrelated attacker
does not increase the count. The last counted target has a
`last_target_guid` and `last_outcome`. Its `killer_guid` is present only
when a fresh kill event identified the killer during that fight.

When resuming a quest after login, use `kill ENTRY quest=Q`. The client
queries the quest definition if needed, then reads the storage slot
of the matching creature objective. `objective_id` identifies the step.
`credit_source` is `quest_log` for restored counters or `quest_credit`
when a newer notification leads the log. `quest_credit.count` and
`quest_credit.required` refer to the quest across sessions. A missing
or ambiguous objective leaves the log estimate unavailable. An item
with the same numeric ID cannot provide a creature counter.

For quest 25132 on the isolated realm a hunter reached 7/7 on
objective 265588 while item 4859 was still 0/1. After a fresh login,
`kill 3102 quest=25132` read 7/7 from the log and stopped at zero
new kills. The same command with a visible unit GUID also stopped
without starting combat. The quest remained incomplete.

On interruption, read the partial totals and `reason` before resuming.
`optional=1` allows the script to continue after a stop. The result
still identifies the interruption. For one selected GUID, see
[the individual outcomes](#fight-one-specific-creature).

In the Valley of Trials the first command advanced quest 25126 from
0/6 to 2/6. The existing condition stopped the next attempt at zero
kills. Four further kills completed the quest. A separate run with
one target and a goal of two reported `timed_out`, one confirmed
death and the correct killer after nine seconds.

## Bound an automatic fight

Use `kill ENTRY count=1 timeout=SECONDS` to give the whole operation a time
budget, including pursuit, waiting, corpse recovery and optional looting.
`collect ITEM count=N from=ENTRY timeout=SECONDS` uses the same budget.
`stuck=SECONDS` separately controls how long to wait without local progress.

When choosing a target automatically, the character normally rests if
health falls below 60% between fights. Recovery ends at 90% health, on
attack or after 45 seconds by default. Set `rest=SECONDS` to cap each
pause for one command. Repeated searches for the same pull share
one pause. For example, `kill 25482 rest=3 timeout=30` allows
up to three seconds of recovery within a 30-second total budget.
`rest=0` skips the pause, even at low health.

The same option works with `collect ITEM count=N from=ENTRY`.
Specific targets (`guid=`), careful pulls (`careful=1`) and object
collection (`go=`) use their own behavior and reject this option.

`combat_rest` reports health, maximum health, the recovery target and
the per-pause limit. If the overall deadline expires while resting,
`combat_timeout` includes `phase: resting`, `health`, `max_health` and
`resume_health`. Check these values before deciding whether to wait,
heal or try another action.

At the deadline the client stops its active swing and ranged auto-repeat,
emits `combat_timeout` with the command, target entry, confirmed kill count
and time budget, and returns to the interactive session. The character can
still be in combat or need resurrection. Use `state`, `combat-state` or
`pvp-status` to check the current situation before choosing the next action.

In an isolated 5.4.8 Alterac Valley match, both factions used `kill` to
defeat the opposing captain. A four-second attempt against Drek'Thar
returned in 4.12 seconds while the character was releasing its spirit.
The client stopped attacking and accepted another command. A one-second
`collect from=` on the same ghost returned in 1.12 seconds. The test GM
positioned and equipped the ordinary player characters. The realm reduced
captain health and retained Drek'Thar's original health.

## Check skill charges

Run `spell-charges` to see recovering charges. Filter a skill with
`spell-charges spell=109132` or query a known category with
`spell-charges category=1365`. The realm's charge snapshot and clear
messages work with no extracted tables. The tables provide spell-to-category
mappings, base charge counts, and the recovery interval.

Each row shows consumed charges and the time until the next charge returns.
`source` identifies data from the realm and estimates based on successful
casts or locally timed recovery. With category data available, `available`
shows remaining charges against the base maximum. When the realm reports
multiple consumed charges and the recovery interval is unavailable, the
client knows the first timer and waits for the realm to clear the category.

## Monk Roll

Use `cast-confirm 109132` to cast Roll. It also works through `cast` and
the spell's action bar slot. Face the intended direction before casting.
When the realm applies the Roll aura, WoWCli follows the traversable ground
ahead using the realm's run speed and the local navigation mesh. It stops
when the aura ends or when it reaches the end of the forward path.

The `roll_movement` event reports the client's movement, including
`distance_yards`, `start`, `end`, and the reason it stopped. With no usable
forward path the outcome is `blocked`. Use `spell-charges spell=109132` to
inspect the separate charge outcome.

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
