# Check a spell before casting

Use `spell-info SPELL_ID [NAME_OR_GUID]` to compare a spell with your
current form, gear, resources and a visible target. It sends no cast.
Start with the effective spell if there is a replacement. Check
[equipment](../combat-state.md#check-spell-equipment), then the target's
range and the requirements below. Use [rotation-preview](rotations.md)
to inspect the starter rotation's choice.

## Inspect a spell and its range

```text
spell-info 19750
spell-info 19750 @focus
spell-info 35395 @target
```

Look up any spell ID in the local build 18414 tables. `spell_info`
includes the raw description (which can contain tooltip placeholders),
schools, passive flag, base cast time and base duration in milliseconds.
A duration of -1 is indefinite. `known` is null until the spellbook
arrives. Learned spells also include the [cost estimate](../combat-state.md#check-a-spells-resource-cost)
and [cooldown snapshot](../combat-state.md#check-spell-and-item-cooldowns).

When `override` is present, read its spell ID, name and cooldowns for the
action currently expected from this spell. `override_source` identifies a
learned specialization, talent or class replacement. `override_aura_id`
identifies a further action-bar change. The base description stays visible.
The preview needs the character's current spellbook, local
`SpecializationSpells.dbc`, `Talent.dbc` and the linked spell tables.

Pass a teammate's name, visible unit GUID or [unit reference](../combat-state.md#use-a-unit-reference)
for a distance estimate in yards. `range` shows the base limits from
`SpellRange.dbc`. The `target` section compares 3D distance with the
stationary limits after combat reach. Check `target.status` for
`too_close`, `in_range` or `too_far`. If the two estimates disagree,
`depends_on_reaction` tells you to read the friendly and hostile
results separately. A self check or range ID 1 yields `not_checked`.
Missing position or range information yields `unknown`.

Distance alone cannot establish target eligibility, line of sight,
movement tolerance or talent adjustments. Use [cast-confirm](../combat-state.md#confirm-a-cast)
for the realm's decision. On an isolated 18414 realm, Crusader Strike
failed at 9.06 yards and hit at 2.65. Flash of Light had 40 yards of
base range and 3 yards of combined reach. It failed at 52 yards and
43.5 yards, and succeeded at 42 yards.

## Check materials and tools

```text
spell-info 73624
spell-info 3508
craft 3508 preview=1
```

Read `item_requirements` for one ordinary cast, including on a replacement
spell. `materials` lists consumable items and `tools` lists specific items
that must be present. Check `in_bags`, `equipped`, `total_needed` and
`missing_count` on each row. Bank contents do not count. `tool_categories`
lists categories such as Blacksmith Hammer separately. The tested realm
checks explicit tool IDs and can allow a cast without the listed category.

A status of `met` or `unmet` refers to these item counts. `none` means no
specific materials or tools, `unknown` means the inventory is incomplete,
and `unavailable` flags missing data. A null `missing_count` is unresolved.
Realms can waive reagents for particular auras or item casts. Check the
cast result for `REAGENTS` and `TOTEMS` on a refusal.

A direct cast can consume worn gear when `may_consume_equipped` is true.
To avoid spending it, use the [craft preview](../professions.md#preview-a-batch)
and `craft` for supported recipes. That command counts consumable materials
only in bags. Check which copy you are moving before unequipping it.

On an isolated realm, spell 73624 reported missing Elementium Bar (52186),
then missing Jeweler's Kit (20815). With both materials and the kit present,
the spell consumed six bars and one Ocean Sapphire. The monocle appeared
in the bags and the kit remained.

## Check the casting area

```text
item-info 45067
spell-info 61810
location
```

An item can have a use spell even if it is absent from your spellbook.
For Egg Basket, look up spell 61810. Its `area_requirements` lists nine
places across two linked `AreaGroup.dbc` rows. Check `areas` for names and
IDs. A replacement spell has its own check under `override`.

- `met` identifies a matching `zone` or `terrain_area` in `matched_by`.
- `unmet` means both observed IDs lie outside the group. Expect
  `INCORRECT_AREA` if the cast reaches the area check.
- `none` means the spell has no area group. Other limits such as a holiday,
  instance, target, or cooldown can still prevent the cast.
- `unknown` means the location does not yet establish a match or mismatch.
  `unavailable` indicates missing or invalid spell or area group data.

The zone uses the same source as [location](../travel/locations.md). The terrain
estimate can differ from an indoor subarea. The ritual for quest 25428 also
accepts subarea 4861. Use the realm response to confirm the cast.

On an isolated realm, the equipped basket first reported `NOT_READY`.
After the equip cooldown it returned `INCORRECT_AREA` in Northshire and
executed in Goldshire. The same preview matched Razor Hill on the second
group row. Spell 73772 with an explicit self target failed the area check
in Valley of Trials and succeeded in the Durotar zone.

## Check facing and position

```text
spell-info 3044 @focus
face-target @focus
spell-info 3044 @focus
cast-confirm 3044 @focus
```

Check `target.facing` alongside the range. The query leaves the character
in place. `turn_radians` is the shortest signed turn toward the target.
Positive turns are counterclockwise viewed from above. The facing estimate
uses the two horizontal half-circles and the latest movement information.
When positions coincide, the direction is unknown. A self check skips it.

| Reason | What to do |
| --- | --- |
| `UNIT_NOT_INFRONT` | Turn toward the target. Check `must_face_target` and `facing_target`. |
| `NOT_BEHIND` | Move behind the target, then face it. Check `required_position` and `target_facing_caster`. |
| `NOT_INFRONT` | Move into the target's front half-circle. |

`SpellCastingRequirements.dbc` describes the usual facing check.
Some skills have additional realm rules. Treat moving targets as estimates.
On an isolated realm, Arcane Shot at 16 yards failed with
`UNIT_NOT_INFRONT` and hit after turning. Backstab failed with `NOT_BEHIND`
even while facing the dummy. Crossing to the other side and turning
back allowed Backstab to hit.

## Find a forge or other spell focus

```text
spell-focus 2657
spell-focus 2538
```

The first command looks for a forge for Smelt Copper. The second looks
for a cooking fire for Charred Wolf Meat. It is fine to inspect a spell
you have not learned. The query checks visible objects without moving,
crafting or using materials. It can request object descriptions from the
realm. `focus.id` matches `required_focus_id` in a failed cast.

Read `spell_focus.status`. For `too_far`, inspect the suggested
`approach` command and its destination. Run that command to move, then
repeat the check. `in_range` means at least one visible match lies
strictly inside its 3D radius. Check [recipe materials](../professions.md)
before crafting. `not_visible` means no visible match, `unknown` means
missing observations, `not_required` means no focus requirement, and
`data_unavailable` indicates missing spell data. Special realm exceptions
such as cooking with Pierre may also permit a cast.

On an isolated realm at Goldshire, the visible objects included four
anvils, six fires and one forge. At 29.455 yards Smelt Copper reported
`REQUIRES_SPELL_FOCUS` with ID 3. After following the suggested path,
the same forge was 4.614 yards away, inside its 10-yard radius.
`craft 2657` added one Copper Bar (2840) to the bags.

## Check control effects before casting

```text
control-state limit=0
spell-info 6673
spell-info 6552
spell-info 59752
```

Read `control_requirements` for the requested spell and, when present,
`override.control_requirements` for its replacement. `active` shows the
caster's observed flags and any Polymorph identified from an aura.
`sensitive_to` decodes the spell's `prevention_mask`. A spell can be
sensitive to silence, pacification, Polymorph or a combination. Check
`usable_while` for exceptions during stun, confusion or fear.

| Status | Interpretation |
| --- | --- |
| `met` | The observed control checks pass. Also check resources, cooldowns and other requirements. |
| `unmet` | A control effect is expected to prevent the cast. Read `reason`. |
| `unknown` | The character state is missing or immunity may remove the effect. |
| `unavailable` | The necessary client data could not be read. |

The fields use build 18414 Spell, SpellMisc and SpellCategories data.
`ignores_control` indicates a spell exception. `dispel_on_immunity`
indicates that granting immunity can remove an aura. The realm can
apply additional rules for the underlying aura. Use `cast-confirm`
to verify an actual attempt. An [active mover](auras.md#wait-for-movement-control)
can still be silenced.

On an isolated realm, Silence (15487) prevented Battle Shout (6673)
until the effect ended. With Hand of Protection (1022), the realm
rejected Recklessness (1719) with `PACIFIED`. Hammer of Justice (853),
Fear (5782) and Polymorph (118) blocked the same spell with `STUNNED`,
`FLEEING` and `CONFUSED` respectively. Every Man for Himself (59752)
passed the control check during Fear and restored movement early.

## Check aura requirements

Use `spell-info 111240 @target` to check Dispatch. Read
`aura_requirements` on the spell or its replacement. Each check names
the caster or target, a state bit or aura ID, and whether it must be
present (`required`) or absent. `observed` is the visible condition.
`met` includes a matching active effect such as Blindside
(`override_aura_id=121153`). The overall status is `met`, `unmet`,
`none` for no restrictions, `unknown` for missing observations, or
`unavailable` for missing local data. Supply the target explicitly.
An absent aura needs a full aura snapshot. The client uses base
`SpellAuraRestrictions.dbc` rows and the realm's unit state bits.

On an isolated realm, a healthy dummy caused Kill Shot and Dispatch
to fail with `TARGET_AURASTATE`. With Blindside, Dispatch passed that
check. Facing away still failed. After turning, one cast executed but
was dodged and another listed the dummy in `hits`. Check the cast result
and its hit list separately. For Power Word: Shield, the target check
changed from `unmet` to `met` when Weakened Soul (6788) disappeared.

For a focused view of buffs and debuffs, see [aura filters and waits](auras.md).

## Check stance and stealth

```text
spell-info 1833 @target
cast-confirm 1784
spell-info 1833 @target
```

Read `form_requirements.current` for the form in the latest player
update. ID 0 means no form. `forms` names the explicit matches and
`excluded` lists forms that block the spell. An explicit match takes
precedence over `forbids_shapeshift`. Some stances count as normal form
for spells that permit it. Read `allows_normal_form` to check this case.

| What to check | Meaning |
| --- | --- |
| `status=unmet` | Read `reason` for `requires_form`, `excluded_form`, `shapeshifted` or `requires_stealth`. |
| `requires_stealth` | Check for a live `stealth_aura_id` or a matching `override_aura_id`. |
| `status=met` | The observed form and stealth conditions pass. Other checks can still fail. |
| `none`, `unknown`, `unavailable` | No restriction, missing observation, or missing local data, respectively. |

The check uses `SpellShapeshift.dbc`, `SpellShapeshiftForm.dbc` and
linked spell tables. It checks active effect slots and spell families
for exceptions. A local 18414 test returned `ONLY_SHAPESHIFT` for Cheap
Shot outside Stealth. Both Stealth (1784) and Shadow Dance (51713)
allowed the cast. The dummy was immune to the stun. For a monk, Jab
(100780) and the replacement (108557) both accepted Serpent Stance (20).
