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

## Live check

On build 18414, a level 5 paladin showed eighteen locked choices. A level 20
warrior learned Double Time (talent 16035, spell 103827). The client confirmed
the realm's updated selection and found the spell in the spellbook. A repeated
request returned `already_selected`, and a different choice in the same tier was
unavailable. The selected talent and spell were still present after login.
