# Spell costs and cooldowns

[Combat state](../combat-state.md) · [Spell details and range](spell-info.md) · [Cast a spell](casting.md#confirm-a-cast)

## Check a spell's resource cost

Run `spell-cost 3044` for a known spell. This read-only command returns
`spell_cost` with `status=estimated`, the resource, its zero-based slot,
`current`, `maximum`, `base_cost`, flat adjustment, multiplier and final
`cost`. Values use the same units as `state.power_slots` (300 raw rage
means 30 displayed rage). If the slot has not been observed, `current`
and `sufficient` are null. Resource sufficiency alone cannot confirm a cast.

The player's resource slots combine object fields and direct power
updates in arrival order. This keeps `state`, `spell-cost`,
`rotation-preview` and automatic combat on the same observations.
`combat-state.power_by_type` shows the last direct update for each
power type. Use `ChrClassesXPowerTypes.dbc` for the class mappings.
Without this table the client can still place warrior rage and monk Chi.

In an isolated test, a warrior's raw rage field stayed at 528 while a
newer update reported 239. Heroic Strike needed 300 and the realm
rejected it with `NO_POWER`. After merging updates, the rotation skipped
the attack at 247. At 538 the spell hit and left 238 rage units.
The next automatic test against a creature with 1,953 health used
Heroic Strike followed by Execute, with no cast failures.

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
An estimate alone never blocks a manual request. The [starter rotation](rotations.md)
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
