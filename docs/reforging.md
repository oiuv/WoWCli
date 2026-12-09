# Equipment reforging

Use `reforge-options ITEM_GUID|EQUIPMENT_SLOT` to see the secondary stats on a worn or carried item and the possible conversions. Use `inventory-state` to find an item GUID and `npc-services` to find a nearby NPC whose `reforge` flag is true.

```text
reforge-options chest
reforge-item 46180 chest crit haste
reforge-remove 46180 chest
```

The example uses Ithurian Whitespire in Stormwind. Replace `46180` with the entry of your own faction's reforger. WoWCli walks into interaction range before sending the request.

Stat names are `spirit`, `dodge`, `parry`, `hit`, `crit`, `haste`, `expertise`, and `mastery`. The `ItemReforge.dbc` from build 18414 supplies the conversion rules. `reforge-options` uses the realm's item template and the item's random property. For upgraded or challenge-scaled items, use the stat pair and conversion fraction in the preview. Replacing an existing reforge requires restoring the item first.

`reforge_result` reports `reforged` after the realm accepts the request, the selected item's modifier changes, and the wallet debit arrives. Restoring the original stats reports `removed` after the modifier clears. A negative realm reply is `rejected`. If confirmation times out, the result is `unconfirmed`. Run `reforge-options` to check the item before retrying.

## Live verification

On an isolated build 18414 realm, an ordinary level-90 priest used Ithurian Whitespire to reforge a socketed chest piece from crit to haste. WoWCli observed the reforge modifier and a debit of 308824 copper. The realm rejected an attempt to add the item's existing mastery. A fresh login confirmed the reforge, and a second login after the free restore confirmed the original modifier state. The gems and socket bonus persisted throughout.
