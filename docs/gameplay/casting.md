# Casting and interrupts

[Combat state](../combat-state.md) · [Spell costs and cooldowns](spell-costs.md) · [Misses and immunity](../combat-state.md#check-for-a-miss-after-launch)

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
| `@focus` | Your [saved unit](group-combat.md#keep-a-focus) |
| `@focustarget` | The unit your focus has selected |
| `@leader` | Your active group leader |
| `@tank`, `@healer` | The [only member assigned that role](group-combat.md#target-a-party-slot-or-role), possibly yourself |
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

## Select a unit and aim a spell

- `select-nearest ENTRY` selects the nearest visible matching creature
  or game object. Check `target-state` before taking an action.
- `attack-stop` requests an end to melee auto-attacks and returns immediately.
  Use `attack-stop wait=2` to wait up to two seconds for a new stop for
  your character and its observed target. Read `attack_stop_result` for
  `stopped` or `unconfirmed`. The server can stay silent when you are
  already idle. A creature can keep attacking you after you stop swinging.
- [`cast-on SPELL_ID ENTRY`](#approach-a-spell-target) approaches a matching
  unit or game object, faces it and checks the cast result.
- `cast-at SPELL_ID X,Y,Z` aims a ground spell at world coordinates.
- `probe-attack ENTRY at=X,Y,Z [seconds=S]` approaches the matching unit
  closest to the given point and **starts a real melee attack**. It counts
  hits and damage for five seconds by default, then requests a stop.
- `react SECONDS map=KEY:SPELL,... [until=COND]` casts in response to new
  chat lines. Matching ignores case and treats underscores in a key as
  spaces. Use a distinctive scripted prompt in a trusted setting because
  a player message can also trigger the cast.

## Check a creature's reaction

Use `nearby 60 reaction=hostile` to find nearby hostile creatures, or
select a unit and run `target-state` to see its reaction. The filter
looks at the creature's reaction toward your own character, including
when you're scanning from your focus.

```text
nearby 60 reaction=neutral
nearby 60 reaction=friendly
target NAME_OR_GUID
target-state
```

The `reaction` object shows `toward_you` and `from_you`.
Each direction includes a source and a reputation rank when available.
The result uses faction templates, reputation flags and forced reactions
received from the realm. An at-war faction can react differently to you
than you do to it. Use `reaction=unknown` to find creatures without a
classified reaction.

`attack_restrictions` lists the unit's observed flags for standard
attacks. Range, visibility and the realm's spell rules still apply. Units
controlled by another player use the realm's player rules and have an
unknown PvE reaction here.

On an isolated 18414 realm, the same creature reactions appeared
in the scan and in target state. Young wolves were neutral, Defias
Cutpurses were hostile, and Marshal Dughan was friendly. In Booty
Bay, the vendor Grizzlowe changed from friendly to neutral after
the player set the faction at war and reconnected.

## Cast while moving

`cast-move` starts a checked move of up to 20 yards on foot and casts a spell
during the move. It uses the same straight path checks as
[`step`](../travel/movement-forces.md#step-without-turning). Use a
unit reference or `at=X,Y,Z` for a ground spell. The move keeps your
current facing.

```text
face-target @target
cast-move 116 left 16 @target preview=1
cast-confirm 108839 @self
cast-move 116 left 16 @target
```

In this Mage example, the Ice Floes talent lets Frostbolt continue
while strafing. Keep the target in spell range and leave enough distance
to move through the cast. The realm applies its usual spell and
movement rules. Preview checks the route and any reported cooldown
without moving or casting.

Read `cast_move_result` for the spell outcome and the separate
`movement` result. `confirmed_while_moving` means the realm
confirmed execution after horizontal movement and before the move
ended. For a channel, `channel.observed_while_moving` reports whether
the channel stayed active after a movement update. Use `cast-state` to
follow a channel that is still running.

On an isolated 18414 realm, Frostbolt returned `MOVING` without
Ice Floes and hit the selected kobold after about 14 yards of
strafing with Ice Floes active. A Restoration Shaman used
Spiritwalker's Grace to cast Healing Wave on themselves and place
Healing Rain on the ground while strafing. An Affliction Warlock
with Kil'jaeden's Cunning kept Malefic Grasp active while moving
and completed the channel with all four damage ticks.

## Approach a spell target

Use `nearby` to identify a unit, then pass its entry and optional GUID.
Replace `GUID` with the chosen row's full GUID.

```text
nearby 60 kind=unit entry=17131
cast-on 1130 17131 guid=GUID range=15 timeout=20
auras GUID spell=1130
```

- `range=` defaults to 20 yards. `min=8` prefers a target at least
  eight yards away for a spell such as Charge. `go=1` selects a game
  object. Use [cast-confirm](#confirm-a-cast) to cast without walking.
- `aura=ID` selects a unit showing that aura. `without-aura=ID` requires
  a complete list for that unit. The client checks again after walking.
  `fresh=1` skips targets with a confirmed execution in this session
  for this spell and entry.
- `timeout=` covers the entire command, including travel and retries.
  `wait=` limits the wait for each spell result to eight seconds by
  default. A shorter overall timeout still applies.

After selecting a target, the client keeps that GUID on range, facing
and line-of-sight retries. The `cast_on_result` event lists each attempt,
its distance and cast sequence. Check `cast.hits` and `cast.misses` for
an `executed` spell. A `rejected` spell includes the realm's reason.
`timed_out` after sending leaves the result unknown. Check the target's
auras or quest credit before sending another request. A missing target
can stop the command before any cast.

On an isolated 18414 realm, an orc hunter marked a selected Talbuk
Thorngrazer while a second one stood closer. Arcane Shot first returned
`OUT_OF_RANGE` at 63.84 yards, then hit the same GUID at 31.93 yards.
A paladin cast Herb Gathering on two selected Peacebloom nodes and
looted four Peacebloom in total.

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

## Confirm a cast

Use `cast-confirm SPELL_ID [GUID|at=X,Y,Z] [timeout=SECONDS]` to wait for the realm's result.
For a completed cast with a tracked cast bar, `pushback_ms` is the
sum of the delay packets the realm sent for that cast.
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

The `next-spell` filter waits through other activity from the same caster
and responds once to a matching spell. Separate multiple spell IDs with
commas. The default watch is eight seconds. Specify `wait=` to set a
different limit.

```text
interrupt auto @focus next-spell=20822,20823 wait=10
```

`auto` chooses a learned direct interrupt after the matching cast is
observed. It checks cooldowns and nominal range, and prefers a spell
whose range can be verified. If none is ready, `no_ready_interrupt`
lists the candidates and their cooldown or range status. You can still
choose an explicit spell ID and let the realm evaluate its range.
`ignored_spell_ids` records the other spells the next-spell watch saw.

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

On a local build 18414 realm, a PvE creature cast Fireball followed
by Frostbolt. A mage kept a different creature selected and watched the
caster through its focus. The watch skipped Fireball and selected
Counterspell for Frostbolt. A nearby warrior received the same interrupt
log. The mage then waited for another Fireball while Counterspell was
still on cooldown. The client reported the blocked ability without
sending a second cast.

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
