# Equipment transmogrification

`transmog-state SLOT` shows the equipped item, the current appearance override, and the display ID. Use `transmog-options SLOT` to list compatible appearance sources and the fee for changing that item. `npc-services` identifies nearby appearance services with the `transmog` flag.

```text
transmog-state chest
transmog-options chest
transmog-item 54442 chest SOURCE_GUID
transmog-remove 54442 chest
```

The example uses Warpweaver Hashom in Stormwind. Use the `selector` from `transmog-options` as `SOURCE_GUID`. The target must be equipped. A source can be carried or worn, and the realm can bind a source item used for its appearance. Restoring the original appearance is free.

For an unlocked void storage, run `void-storage-list 54442` to read the stored items and add their appearances to `transmog-options`. Pass the returned selector, such as `void:703710`, to `transmog-item`. The CLI refreshes the vault at the service before applying a stored appearance.

Each `transmog-item` changes one slot. The fee is calculated from the realm item template and the extracted 18414 price tables. The CLI verifies that the player can pay before sending the request. A `transmog_result` of `applied` confirms the modifier, the visible entry and the wallet debit. `removed` confirms the original appearance. After an `unconfirmed` result, run `transmog-state` before retrying.

## Preview and apply several slots

Use `transmog-set NPC_ENTRY SLOT=SOURCE [SLOT=SOURCE ...]` to see the
combined fee and planned appearance for every slot. A source can be an item
GUID, `void:GUID` from a freshly listed vault, or `original` to restore that slot.

```text
transmog-set 54442 chest=SOURCE_GUID feet=original
transmog-set 54442 chest=SOURCE_GUID feet=original confirm=1
```

With `confirm=1` the client checks the entire selection and the wallet, then
applies each slot at the NPC. It stops on the first unconfirmed or failed slot.
The result identifies confirmed changes, known charges and slots still to do.
Check `transmog-state` before retrying an unconfirmed slot.

## Save a named appearance plan

Start play with `--transmog-profiles FILE` and reuse the same SQLite file on
later logins. Plans belong to a character on the selected realm.

```text
transmog-profile save city chest=SOURCE_GUID legs=original
transmog-profile list
transmog-profile apply city 54442
transmog-profile apply city 54442 confirm=1
```

Use a name without spaces. A saved plan remembers the selected item instances,
which must still be available when applying it. List the vault first for a
`void:GUID` preview. Applying uses the same full-set preflight and per-slot
receipts as `transmog-set`. Use `show NAME`, `delete NAME` or repeat `save` with
`replace=1` to inspect, delete or replace a plan.

## Live verification

At Warpweaver Hashom on an isolated build 18414 realm, an ordinary level-90 priest applied one appearance from inventory and another from preloaded, unlocked void storage. Each application matched the quoted and observed 308824-copper fee. Separate logins confirmed the two appearances and then the original appearance after restoration. The vault source remained available and the equipped item's gems and socket bonus persisted throughout.
