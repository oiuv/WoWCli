# Item set bonuses

## Find the bonus thresholds

```text
item-info 16730
item-info 19682
```

The realm supplies the item's set ID. `item_set` is null for unrelated
items. A nonzero ID survives a missing local table (`data_unavailable`)
or a missing row (`not_found`). With `ItemSet.dbc`, read the listed
`item_ids`, the number of pieces and spell ID for each bonus, and any
skill requirement. Some sets list only a selection of items. Membership
comes from the item itself. A bonus definition gives the threshold.
Check your equipment separately for the current piece count.

On a local realm both 16730 and 16731 belonged to set 189 with bonuses
at two, four, six and eight pieces. Bloodvine Vest (19682) linked to set
421 with Tailoring 300 required for the bonus. Gladiator's Emblem (102481)
linked to set 1203 and Snowball (17202) had no set.

For an offline lookup, run `python -m wowcli data lookup item 16730`,
then `python -m wowcli data lookup item-set 189` from the project root.

## Check equipped pieces

```text
set-bonuses
set-bonuses 189
character-stats
```

Use `set-bonuses` for every set you are wearing or supply one set ID
to inspect its progress even with zero equipped pieces. In the
`set_bonuses` event, each row in `sets` counts the equipped instances
and lists their slot, GUID, entry and name. Broken gear still counts
on this realm. Items in the backpack do not.

`missing_pieces` is the shortfall for each bonus. `eligible` checks the
piece count and any required skill rank, including skill modifiers.
`spell_known` checks the character's current spellbook.
`aura_observed` reports a matching spell in the current aura list.
Passive modifiers may have no visible aura. A proc may use a different
spell. Use `character-stats` or the [combat log](../combat-state.md)
to check its effect.

With set 189 on the isolated realm, equipping the second piece added
spell 29092 and the fourth added 30770. Removing and replacing the
boots took Strength from 356 to 328 and back to 356. The boots supplied
8 Strength and spell 30770 accounted for the other 20. The passive
bonus appeared in the spellbook without a visible aura. A second
character wore all three Bloodvine pieces. That character had Tailoring
rank 0, so the bonus requiring rank 300 remained ineligible.

Use [gear sets](../equipment.md#gear-sets) to save and switch outfits.

## Preview a single replacement

Read each slot's `comparison[].set_changes` in [item-info](../equipment.md#inspect-an-item).
Each affected set gives its piece count `before` and `after`. The
`gained_spell_ids` and `lost_spell_ids` include only bonuses crossing
a threshold with the current skill requirement met. A null spell list
means the definition was unavailable. An empty list means no change.
If another slot is still loading, the whole `set_changes` field can
be null. Try again once `inventory-state` shows your items.

This projection assumes a single-slot replacement. Moving an exact
equipped GUID between slots preserves the counts. A template ID
represents another copy. The realm still checks equip restrictions
and may also move other gear, such as an off-hand item.

With four Valor pieces equipped, `item-info 40` predicted the loss of
30770. Equipping the ordinary boots removed the spell. Switching back
to 16734 restored it. Switching a second character between 43 and 19684
changed the Bloodvine count without gaining or losing a bonus, as the
character lacked Tailoring.

## Preview a saved outfit

```text
gear-set-use Valor preview=1
gear-set-use Valor
set-bonuses 189
character-stats
```

Use the name or index of a [saved outfit](../equipment.md#gear-sets).
Read `gear_set_use.set_changes` for the projected final counts. Ignored
slots retain the current items. Slots saved empty remove their items.
Moving pieces between slots without changing the count has no effect.
The preview can query item templates without sending a swap request.

On the isolated realm, a warrior switched between two saved outfits
that differed only in the boots. The preview predicted the gain, loss
and return of 30770 as Valor went from three pieces to four, back to
three and up to four again. Strength was 372 with Chromatic Boots and
380 with Boots of Valor. Each swap changed only the feet slot.
