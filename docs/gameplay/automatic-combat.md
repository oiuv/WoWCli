# Automatic combat

[Combat state](../combat-state.md) · [Preview a rotation](rotations.md) · [Collect quest items](quest-items.md#collect-quest-objects)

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

## Rest between fights

Run `rest full=.8 max=12` to wait up to 12 seconds for 80% health.
The fraction must be greater than zero and at most 1. The default is
95% with a 90-second wait under the default settings. Use `max=0`
for an immediate check. The command stays in place even when dead.

Read `rest_result.status` before the next pull.

| Status | What happened |
| --- | --- |
| `ready` | Health met the target at the first check. |
| `recovered` | Health reached the target while waiting. |
| `timed_out` | The time limit expired below the target. |
| `in_combat` or `recent_hit` | Combat, an attacker or a recent melee hit interrupted the rest. |
| `dead` or `unavailable` | The character is dead or the client lacks health data. |

Compare `initial_health` with `health`, `max_health` and `resume_health`.
The target rounds up to a whole point and follows changes to maximum
health. `elapsed_seconds` measures the client wait. With the optional
`HEADLESS_EAT=1` setting, `food_requested` identifies a food item the
client tried to use below 70% health. Check actual health for the result.

The separate `rest=` option on `kill` and `collect` limits each automatic
pause [during a fight](#bound-an-automatic-fight).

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

## Automatic combat and spell requirements

Use [`rotation-preview`](rotations.md) to see which spell the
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
[Preview the rotation](rotations.md) for the current reason.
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
[`spell-cost`](spell-costs.md#check-a-spells-resource-cost) before casting. When short,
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

Rogues require positive [combo points](spell-costs.md#check-combo-points) from their own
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
