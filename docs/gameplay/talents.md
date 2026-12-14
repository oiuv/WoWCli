# Character talents

In an interactive play session, enter `talents` to see the active talent group, its
specialization, the selected talent IDs, and the unlocked tiers reported by the realm.
Each group also includes the glyph IDs in slot order. A zero represents an empty slot.

The choice list uses `Talent.dbc` and `Spell.dbc` from the extracted 18414 client.
Its entries include a talent ID, a spell ID, tier and column numbers starting at 1, and
the current choice status. Specialization names come from `ChrSpecialization.dbc`.

Enter `talent-learn TALENT_ID` with the ID of an available choice. For example, a warrior
can select Double Time with `talent-learn 16035` when the first tier is open and available.
Read the `talent_learn` event for the outcome. The client reports `learned` after the
realm sends a talent update containing the requested ID. A repeated selection returns
`already_selected`. A request without a confirming update returns `unconfirmed`.

With no local `Talent.dbc`, the realm's talent groups and selected IDs remain visible.
Extract the table before using `talent-learn`.

## Change one talent

Run `talent-unlearn` with a selected talent ID from the active group.
Inspect `talent_unlearn.material` for the required item, quantity and
carried count. Only add `confirm=1` when ready to spend that item.

```text
talent-unlearn 16035
talent-unlearn 16035 confirm=1
talents
talent-learn 15774
```

In this warrior example, wait for `unlearned` and check that 15774 is
available before learning it. The client confirms removal when a fresh
update preserves the other talents in the same group and the material
count decreases. If the result is `unconfirmed`, recheck `talents` and
`inventory-state` before retrying.

On the isolated realm a warrior and a paladin each changed one first-tier
talent for one Tome of the Clear Mind. Both kept their second-tier talent
and glyphs after relogging. Repeating the removal returned `not_selected`.
Another warrior without a tome received `missing_material` and kept both
talents.

## Learn a glyph

Use `glyphs` to inspect the active group's six slots, the character's
`known` glyph spells and the teaching `items` in carried bags. The realm
supplies slot order and unlocks. Slot numbers start at 0 and match the
order of `glyph_ids` in `talents`. An empty socket has `glyph_id: null`.

For example, a warrior carrying a Glyph of Long Charge can learn it with
the item ID, then find the resulting spell in the list.

```text
glyphs
glyph-learn 43397
glyphs
```

The `glyph_learn_result` reports `learned` only after a book update and
a decrease in the carried count. Check both before retrying an
`unconfirmed` result. A blocked item reports `wrong_class`,
`level_required` or `already_known` without using the item. Learning
a glyph leaves the active slots unchanged.

Use build 18414 `GlyphSlot.dbc`, `GlyphProperties.dbc`, `SpellEffect.dbc`,
`Spell.dbc` and `Item-sparse.db2` in the active data directory.

On an isolated 18414 realm, a warrior learned Long Charge (spell 58278)
and Gushing Wound (58279). A paladin learned Double Jeopardy (55003).
After relogging, both characters retained the spells and one copy of
item 43397 each. The warrior had tried to learn a duplicate and the
paladin had tried to learn the warrior's glyph.

## Apply or clear a glyph

Use the `spell_id` from `glyphs.known` to apply a learned glyph. Omit
the slot to choose the first unlocked, empty slot of the right type.
To use a specific slot, pass its number from `glyphs.slots`.

```text
glyph-apply 58279 0
glyph-apply 58278
glyph-clear 1
```

Check `glyph_clear_result.material` before confirming. Clearing uses the
character's current removal spell and the material from `SpellReagents.db2`.
Use `confirm=1` only when you intend to spend it.

```text
glyph-clear 1 confirm=1
glyph-apply 58389 1
glyphs
```

`glyph_apply_result` reports `applied` when the realm confirms the new
glyph on the same talent group. `slot_occupied` leaves the old glyph
intact. A removal needs both an empty slot and a decrease in the required
material to report `cleared`. Check the slots and bags after `unconfirmed`
before trying again.

On the isolated realm a warrior applied a minor glyph to slot 0 and a
major glyph to slot 1. Previewing the cost kept all six Tomes of the Clear
Mind. Clearing slot 1 left five, and repeating it returned `already_empty`.
After a relog the warrior retained Gushing Wound and Mortal Strike, and
a paladin retained Double Jeopardy in slot 3.

## Combat and loot specialization

| Command | Effect |
| --- | --- |
| `specializations` | List the class's specialization IDs, names, roles, and descriptions. Show the combat and loot specializations reported by the realm. |
| `spec-select ID_OR_NAME` | Choose a combat specialization for an unassigned talent group once the character reaches level 10. |
| `spec-switch primary\|secondary\|0\|1` | Switch to an unlocked group and wait for its action bar. |
| `loot-spec [current\|ID_OR_NAME]` | View the personal loot setting, pin one specialization, or follow the active combat specialization with `current`. |

WoWCli uses `ChrSpecialization.dbc` to match the character's class,
specialization ID and server tab. The combat selection sends the tab via
`CMSG_SET_PRIMARY_TALENT_TREE` and reports `selected` when the realm's
`SMSG_TALENTS_INFO` shows the requested specialization. The result also
lists newly observed spells. An existing combat specialization requires a
trainer reset before choosing a different one. A repeated choice reports
`already_selected`.

The loot preference sends the specialization ID through
`CMSG_SET_LOOT_SPECIALIZATION` and confirms the realm's own character field.
The `loot_spec` event distinguishes the fixed preference from the effective
specialization when the loot setting follows combat. The `spec [TAB]`
command still accepts the original zero-based tab.

## Switch talent groups

Read `specializations.groups` first. A character with just one group
receives `group_locked` when requesting the second. Visit the class
trainer and use [gossip](gossip.md) to inspect the dual specialization
option and its price. Selecting the option spends the fee. Check for a
second group before switching.

```text
specializations
spec-switch secondary
talents
spec-select 73
talent-learn 16035
action-bar 99
action-set 99 23922
spec-switch primary
action-bar 99
spec-switch secondary
action-bar 99
```

This example sets up a warrior's empty secondary group as Protection.
Use `primary` or `0` for the first group and `secondary` or `1` for the
second. Check that the button is free before assigning Shield Slam.
The `spec_switch` event reports `switched` when both the requested talent
group and a fresh action bar arrive. Check `learned_spell_ids` and
`removed_spell_ids` for changes to the spellbook. These lists can be
empty when two groups share abilities. Repeating the active group returns
`already_active`. After an `unconfirmed` response, inspect
`specializations` and `action-bar` before issuing another switch.

On the isolated realm a warrior switched between Arms and Protection,
and a paladin switched between Retribution and Holy. Both characters
kept their group-specific talents and glyphs. Button 99 and its spell
matched the active group after each switch and after logging back in.

## Reset at a class trainer

Open [the trainer's menu](gossip.md) with `gossip-open NPC_ENTRY`. Pick
the option to reset either talents or the class specialization. Check the
returned `respec_quote` for the trainer, group, previous choices, `kind`
and `cost_copper`. Selecting this option only requests a quote.

For example, a warrior at trainer 914 saw option 1 for talents. Use the
option ID and revision from the current menu. This example assumes
revision 1 and a quote of 10,000 copper.

```text
gossip-open 914
gossip-choose 1 revision=1
respec-confirm talents 10000
talents
```

For a specialization reset use `respec-confirm specialization COST_COPPER`
after selecting that option. The client requires an exact match. A wrong
type or price returns `quote_mismatch` without sending a reset. Opening a
new conversation, changing talents or switching groups invalidates the
previous quote. A submitted quote cannot be reused. If confirmation is
uncertain, inspect `talents` and `state` before requesting a new price.

The `respec_result` reports `reset` after observing the expected active
group and the quoted charge. On the isolated realm the warrior cleared
two talents and kept Arms. A paladin cleared Retribution and kept both
talents. The glyphs and secondary groups survived both operations.
Each trainer charged one gold and quoted five for a repeat. The client
returned `already_empty` and spent nothing on that second request.

On this realm the repeat price for a specialization reset returned to
one gold after login, even with the same trainer, group and specialization.
Always use the current quote.

## Live check

On build 18414, a level 5 paladin showed eighteen locked choices. A level 20
warrior learned Double Time (talent 16035, spell 103827). The client confirmed
the realm's updated selection and found the spell in the spellbook. A repeated
request returned `already_selected`, and a different choice in the same tier was
unavailable. The selected talent and spell were still present after login.

## Live specialization check

A level 20 warrior chose Arms from an unassigned group. The realm
confirmed specialization 71, added five observed spells including Mortal
Strike, and kept the Double Time talent selected. Repeating Arms returned
the existing selection. Trying Fury reported that a trainer reset was
required.

The same warrior set personal loot to Protection while remaining Arms.
Both choices and Mortal Strike persisted after reconnecting. The warrior
then set loot to follow the current combat specialization. A final
reconnect showed Arms and the restored current-mode loot preference.
