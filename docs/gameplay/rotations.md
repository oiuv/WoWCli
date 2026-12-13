# Preview the starter rotation

Use `rotation-preview [NAME_OR_GUID]` to inspect the next spell choice
at the current distance. Omit the argument to read your current target.
You can inspect a different visible unit without selecting it.

```text
rotation-preview
rotation-preview @focus
rotation-preview @target
```

The `rotation_preview` event contains the target GUID, distance in yards,
class ID, `selected_spell_id` and an ordered `actions` list. Each entry
shows the learned button (`requested_spell_id`), its effective `spell_id`
and the action kind. A replacement appears once even if both buttons are
learned. `request_sent` is always false. The command leaves movement,
attacks, cooldowns and target selection alone.

| Status | How to read it |
| --- | --- |
| `selected` | The first eligible spell has status `selected`. Later alternatives are `eligible`. |
| `none` | No spell passed the checks or the character has no learned starter spell. Regular attacks may still work. |
| `waiting` | Loss of control, an active cast or a delay between casts pauses the rotation. Read `remaining_ms` when known. |
| `unavailable` | Check the player, target and position before retrying. |

For `waiting`, check `reason` for `stunned`, `fleeing` or `confused`.
A change of movement control can reach the client before the unit flags.
In that interval the reason can be `movement_locked`. Inspect
[control-state](auras.md#wait-for-movement-control) and preview again
once the unit recovers. Automatic combat keeps the target under observation
and waits before approaching, attacking or starting a rotation spell.
The usual combat timeout and stop conditions still apply.

Silence and pacification can leave other actions available. Look for
`silenced` or `pacified` on each skipped action. With the extracted
tables, the same [control checks](spell-info.md#check-control-effects-before-casting)
apply to the effective spell, Battle Shout and Charge. Automatic combat
defers normal attacks while pacified and starts them when the flag
clears. Without spell data, the realm decides whether a spell can run.

A skipped spell shows the first reason it failed the rotation's checks.
For example, use `combo-points` for `combo_points`, `spell-cost` for
`resource` and [spell-info](spell-info.md) for `equipment`. The `caster_state` and
`target_state` checks use the realm's latest aura states. Timed skips
include a remaining duration when available.

When switching from manual casts to automatic combat, the preview also
checks [timers](../combat-state.md#check-spell-and-item-cooldowns)
for that spell and its shared category. `cooldown` uses an observed timer,
including those received at login. `estimated_cooldown` uses a local
estimate from a confirmed cast. `spell_delay` is the rotation's own
delay. The rotation can choose a different action during these waits.
You can still manually try a spell when only an estimate exists.

A `global_cooldown` skip applies to spells sharing a start recovery
category with a recent cast. Use `cooldowns spell=35395` to see which
spell started the delay. Other categories stay eligible. Durations
are estimates from the spell start and base duration. Haste and other
modifiers can change the realm's timing.

The [starter rotation](../combat-state.md#automatic-combat-and-spell-requirements)
runs after approach, facing, warrior Charge and starting normal attacks.
Moving into range or generating a resource can change the choice. Check
hostility and line of sight separately. Use [combat events](../combat-state.md)
for actual outcomes.

## Let a melee swing land first

When `opening_swing` appears, the first normal attack could finish the
creature. Compare `target_health` with `main_hand_min` from the
[character sheet](../combat-state.md#character-sheet). Automatic combat
waits one normal update (`wait_ticks=1`, about 250 ms) after starting the
swing. If the creature survives, the rotation checks its spells again.
`selected_spell_id` still identifies the first eligible spell at preview time.

Armor, a missed hit or a swing still on cooldown can keep the target alive.
Only the first melee attack against a creature in this fight gets the wait.
Ranged classes, player targets and manual casts keep their usual timing.

On the isolated realm a paladin used Crusader Strike in each of four
fights against 42-health worgs. With the wait, four fresh worgs fell to
normal attacks. A warrior with enough rage for Heroic Strike also saved
it in three fights. Against creatures with 1,815 health the paladin cast
Crusader Strike twice and the warrior used Heroic Strike twice and Execute.

## Check Charge before a warrior pull

For warriors that know Charge, `rotation-preview @target` includes
`charge_range`. It is a range check for the approach, separate from
`selected_spell_id`. A warrior can still need to wait for control or
cooldown recovery before using an in-range Charge.

Compare `distance` with `min_distance` (inclusive) and
`max_distance_exclusive`. Both use three-dimensional center distance
and include `combined_reach` for the two units. The automatic opener
uses the same check as [spell-info](spell-info.md) and skips Charge
at either end of the range, leaving Battle Shout and walking available.

On the isolated realm, a warrior facing a boar had 2.127 yards of
combined reach. At 9 yards the previous opener received `TOO_CLOSE`.
The updated opener walked at 9 and 28 yards and successfully charged at
26 yards. All three choices matched the preview.

## Local checks

When a paladin started combat immediately after Blessing of Kings
(20217), Crusader Strike and Exorcism previously failed with `NOT_READY`.
With the category check, they ran 1.638 and 3.250 seconds after the
blessing. A warrior used Heroic Strike only 871 ms after Battle Shout.
Heroic Strike was outside the shout's global cooldown.

After manually using Commanding Shout, a warrior charged once from
13 yards and finished the fight without trying Battle Shout. A second
fight after relogging began with 27 seconds left on that shared timer.
Both ended without cast failures. A paladin used Exorcism manually,
started another fight, used Crusader Strike three times, then landed
Exorcism again 15.384 seconds after the first cast.

With Hand of Protection active, a paladin skipped Crusader Strike
(35395) and Judgment (20271). The preview selected Exorcism (879),
which killed the target. A warrior under the same effect used Battle
Shout, skipped Charge, walked 10.5 yards and started attacking when
the effect expired. Heroic Strike and Execute followed. During Silence
the warrior skipped Thunder Clap but still checked rage for Heroic Strike.

On an isolated realm, Polymorph (118) produced `waiting` with
`confused` and an empty action list. When it expired, the preview
evaluated the learned spells again. In a separate duel a warrior
selected Heroic Strike (78) against a Windroc, then received Fear
(5782) and previewed `waiting` with `fleeing`. Starting a fight
against that same Windroc during Fear yielded one confirmed kill
after control returned. Heroic Strike executed without a cast failure.

A rogue and a monk each previewed a nearby Windroc by target, focus
and GUID. The first spell in each fight matched the preview, Mutilate
(1329) and the monk's replacement for Jab (100780 → 108557).
During a duel the rogue kept the opponent selected at 2.5 yards while
inspecting a separate focus 16 yards away. Mutilate showed
`out_of_range` for the focus. After Mutilate generated combo points on
the opponent, the preview selected Envenom (32645). Casting the learned
button (2098) confirmed that replacement.
