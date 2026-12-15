# Teammates in combat

[Groups and ready checks](group.md) · [Casting and interrupts](casting.md) · [Auras and dispels](auras.md)

## Target a party slot or role

```text
group-combat
target-state @party1
assist @tank
heal 19750 @tank
follow-member @healer range=4
```

Check `group_references` on each visible, online member. The paladin
example casts Flash of Light on the tank while keeping the tank's target
selected. The [direct healing guide](healing.md) explains the effective
healing and overheal result. Use `help @tank` to list the commands that accept
[unit references](casting.md#use-a-unit-reference).

- `@party1` through `@party4` follow the active party roster, skipping
  yourself. Offline and distant members keep their slots. Filtering
  `group-combat` leaves the numbering intact. Roster changes can move
  members to new slots. Use a GUID or a [focus](#keep-a-focus) for
  repeat actions on the same character.
- `@tank` and `@healer` use the assignments in `group-state`, including
  your own. A role must have a single member with a single combat duty.
  When two tanks are assigned, use the intended tank's name or GUID.
  Role references also work in a raid. Numbered party slots are disabled
  there.
- Commands stop if the referenced member is offline or outside your
  view. A visible player can still be behind an obstacle. Check the cast
  result for `LINE_OF_SIGHT`.

On an isolated 18414 realm a three-player party confirmed the assist,
heal and follow examples. Selecting a second tank blocked the ambiguous
cast. In a raid the single tank reference still worked. Back in the
party, when the first teammate moved to a different map, the second
remained `@party2`.

## Follow a teammate

```text
follow-member Kargan
follow-member Kargan range=4 seconds=12
```

The first command walks within four yards of a visible group member
and stops. It allows up to 30 seconds to reach the member. Add `seconds`
to track the same member throughout a time window, even if the member
starts walking after you arrive. A full player GUID also works.

Read `follow_member` for the final positions, distance and number of
walks. `arrived` confirms a one-time approach. `followed` means the
member was within range when the interval ended. The command stops on
combat, loss of visibility, a group change or a map transfer.
`no_path` reports the ground route problem. Ships, taxis and flying
require separate travel commands.

On a build 18414 test realm the follower closed a 35.11-yard gap to
3.67 yards. During a 12-second follow the other player moved another
22 yards. Both clients' final positions put them 3.76 yards apart.
Leaving the party during a second follow returned `group_changed`.

## Assist a teammate

```text
target-state Kargan
assist Kargan
target-state
target clear
```

`target-state` reads your selection without changing it. Supply a
group member's name or a visible unit's GUID to inspect its selection.
The `target_state` event includes the target's GUID, visibility, distance,
health and its own `target_guid` when observed. A hidden target can have
a known GUID without a visible unit.

`assist Kargan` selects Kargan's visible target once. Alternatively,
run `target Kargan` followed by `assist`. Use `target self` to select
your character. When a target or focus points to you, its position follows
`state` and the distance is zero whenever your position is known.
These commands leave attacks and spells to you.

`target_result` reports `selected` or `cleared` after the realm updates
your selection. Check `target-state` after `unconfirmed`. An unchanged
selection, missing teammate or missing target sends no selection request.

On an isolated build 18414 realm, two ordinary group members selected
the same NPC using both forms of `assist`. After the first member cleared
their target, the second kept the NPC selected and received `no_target`.
Both stayed out of combat.

In a live check with both target and focus set to self, `step back 4`
and a subsequent transfer to Stormwind kept both positions aligned with
`state` and both distances at zero.

A realm `break_target` or `clear_target` notice can refer to any nearby
unit. When it matches your selection, the client requests a clear and
emits `target_break` with the unit GUID and reason. Check `target-state`
for `no_target` to confirm that the realm cleared the selection. Its
`last_break` records the last matching notice on this map. An unrelated
selection and your saved focus are left alone.

In an isolated two-player test, a forced deselection spell cleared
both players' selections while preserving their focus. Boarding a
Wyrmrest Skytalon cleared the observer's selection only when it was
the rider. Selecting the observer's own character survived boarding.

## Keep a focus

Save a teammate while you select someone else. For example, a paladin
who knows Flash of Light can keep healing the same warrior while
watching the warrior's selection.

```text
target Neryth
focus @target
target self
focus
target-state @focus
cast-confirm 19750 @focus
focus clear
```

Use `focus NAME_OR_GUID` to set a visible unit directly. `focus` reads it
without changing your selection. `@focustarget` follows that unit's
current target. Check `help @focus` for compatible commands.

The client stores one GUID locally. If a new choice fails, `focus_state`
keeps the previous focus. Check for `status=set` before acting on a new
choice. When the unit leaves view, `focus` reports `not_visible` and
references cannot be used until it returns. A world transfer or a new
login clears the focus. The spell camera used by
[`nearby ... from=focus`](../travel/locations.md#scout-with-a-spell) is independent.

On a build 18414 test realm, a paladin kept herself selected and healed
the warrior with `@focus`. Healing `@focustarget` first hit the paladin,
then the warrior after he changed his selection.

## Check the group in combat

```text
group-combat
group-combat injured range=40
```

The first command reads the active party or raid from the local roster.
`group_combat.members` includes roles, subgroup, online state and visibility.
Visible online members also show current health, missing health, distance
in yards, combat state and selected target GUID. Use
[`group-member`](#check-a-distant-member) to request details outside your view.

The second command lists living, injured members within 40 yards, including
your own character, starting with the lowest health percentage. Distance
is measured in three dimensions. A nearby unit may still be behind an
obstacle. Use [`cast-confirm`](casting.md#confirm-a-cast) to check
the outcome of a heal.

`recent` totals effective damage and healing in the last five seconds
from the client's retained combat log. `damage_sources` lists the GUIDs
that dealt that damage. A source might have changed targets since the
hit. Use `combat-log GUID` for individual events.

On an isolated build 18414 realm, two grouped duelists both saw 164 damage,
82 effective healing and 82 missing health on the paladin. A separate
6,559-point overheal contributed zero. The five-second totals expired
and the group view cleared on leaving the party.

## Warrior spell reflection

```text
spell-reflect
spell-reflect personal preview=1
spell-reflect personal wait=6
spell-reflect group wait=8 watch=@tank
combat-log all type=reflect
```

`personal` uses Spell Reflection (23920). `group` uses Mass Spell Reflection
(114028). Without an argument, the command shows learned spells, visible
reflection auras and recent reflections for the party. The cast result
lists recipients whose new auras arrived from the realm. Setting `wait`
also waits for a reflected spell on one of those recipients. For group
reflection, specify `watch=NAME_OR_GUID` to wait for a particular teammate.

The combat log preserves the original caster as `source_guid` and the
unit that reflected the spell as `target_guid`. The reflected result in
the launch packet describes the return to the original caster. Any damage
after the spell travels appears in the ordinary damage log.

On an isolated build 18414 realm, a warrior reflected a creature's
Frostbolt with the personal spell. In a party test, Mass Spell Reflection
applied to both warriors. Watching the teammate returned the creature's
Fireball reflection on that teammate.

## Pull enemies with a Death Knight

`death-grip` pulls one NPC toward you. `gorefiends-grasp` pulls nearby
enemies toward the selected anchor. The anchor can be yourself, a visible
teammate or a visible NPC. Omitting the anchor uses your own position.

Use `nearby 35 kind=unit` to find a GUID. For an external target or anchor,
face it before casting. The preview checks range, facing when client data is
available, and cooldown. The area preview estimates a 20-yard radius with
each NPC's combat reach. The realm determines faction, line of sight and
immunity when it processes the cast.

```text
death-grip 17379391365750568889 preview=1
face-target 17379391365750568889
death-grip 17379391365750568889
gorefiends-grasp preview=1
gorefiends-grasp self
gorefiends-grasp @tank preview=1
```

The `grip_result` event retains the original `cast` reply. In the group
result, `targets` reports individual observed NPC results and
`landed_count` counts confirmed arrivals. A `landed` result includes
the start, destination, travel duration and confirmed position from server
movement. `movement_started` means the jump was observed while arrival
was still unconfirmed. `movement_unconfirmed` means the hit arrived without
usable movement evidence. `immune` reports an explicit spell miss from the
realm. Use the [threat commands](taunt.md) to inspect aggro.

On an isolated build 18414 realm, a Death Knight pulled one creature with
Death Grip. One self-centered Gorefiend's Grasp confirmed three creatures
landing and returned an explicit grip immunity for a fourth. The same
result was confirmed with a teammate as the anchor using `@tank`.

## Link a teammate with Symbiosis

A druid who has learned Symbiosis can link a teammate with an active
specialization. Both characters need to be in the same party or raid.
Use `symbiosis` by itself to read the observed link from either character.

```text
symbiosis @party1 preview=1
symbiosis @party1
symbiosis
spell-info 110309
```

The link result reports `linked` when both auras show a borrowed spell.
`borrowed_spell_id` comes from the realm's aura amount. The name is
available with extracted client data. `link_unconfirmed` retains either
side that was observed. While linked, the druid uses the normal
`cast-confirm 110309` command with the borrowed spell's required target.
Check `spell-info 110309` for the active replacement and its targeting
requirements. The state command reports `not_observed` when no aura
baseline has arrived for your character.

Run `aura-cancel 110309` as the druid to end the link while staying
in the party. On an isolated build 18414 realm, a Guardian druid and a
Protection paladin observed Consecration and Barkskin respectively. The
druid cast Consecration. Both clients observed removal when leaving the
group and when the druid canceled the aura. The paladin's Barkskin cast
received no realm reply. See [waiting for server fixes](../../FEATURES.md#等待服务端修复).

## Find harmful effects on teammates

```text
group-combat harmful
group-combat range=40 dispel=disease
group-combat injured dispel=poison
```

`dispel=TYPE` implies `harmful`. Each matching member has a
`harmful_auras` list with the same spell and duration fields as
[`auras`](auras.md). Read `group_references` and the spell ID
before acting. For example, if the only healer has Frost Fever, a paladin
can try `dispel 4987 @healer if-aura=55095` and check the
[dispel result](auras.md#confirm-a-dispel-or-spell-steal).
The filter describes the effect. It cannot guarantee a successful cast.

Check `aura_scan` before interpreting an empty result. `examined` counts
visible online members passing the health and range filters. `unavailable`
lists roster GUIDs offline or out of view. `without_baseline` lists scanned
members whose full aura list has not arrived. `unknown_dispel_count`
counts effects whose type could not be checked when filtering by type.

On an isolated build 18414 realm, three clients saw Frost Fever on
the same paladin during a duel. A poison filter returned no match.
After Cleanse removed Frost Fever, all three disease scans were empty.

## Check a distant member

Run `group-state` to find a name or GUID, then `group-member NAME_OR_GUID`.
This requests a fresh record for one member of the current group, even on
another map. The `group_member` result reports `online`, `offline`,
`group_changed` or `unconfirmed`. An offline result omits health and position.

Online replies include health, raw power, level, status flags, area ID,
approximate signed world coordinates, phase IDs and pet details when present.
This packet has no map ID. `aura_updates` contains only reported slot changes,
with spell ID zero for removal. An empty list cannot establish that a player
has no buffs. Incremental `party_stats` events still arrive separately.

On an isolated build 18414 realm, two parties compared remote values with
their own character state. A player in Stormwind followed a teammate's
location into Elwynn Forest and Dalaran, then observed logout and login.
The other party saw the hunter's boar with the same GUID and 104981 health
as the owner's `combat-pet` result.
