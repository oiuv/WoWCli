# Equipment upgrades

Run `upgrade-options ITEM_GUID|EQUIPMENT_SLOT` to see the item's base and current item levels, upgrade rank, next rank and currency cost. `inventory-state` lists GUIDs for items in your bags. `npc-services` identifies nearby upgrade NPCs with the `item_upgrade` flag.

```text
upgrade-options chest
upgrade-item 68980 chest
upgrade-options chest
```

The example uses Voidbinder Sturzah in Stormwind. Replace `68980` with the entry of your faction's item upgrader. The upgrade command walks into interaction range. It applies the next rank for that exact item. Use `upgrade=UPGRADE_ID` to select a specific available next rank.

The preview uses the realm item template, the item's current modifier and the extracted 18414 `ItemUpgrade.db2`, `RulesetItemUpgrade.db2` and `CurrencyTypes.dbc`. A paid upgrade shows both the spendable points and the raw cost recorded in the table. For example, 250 Valor Points have a raw cost of 25000.

`upgrade_result` reports `upgraded` after the realm accepts the request, the item modifier changes and any currency debit arrives. An insufficient observed balance produces `insufficient_currency` without spending points. If the result is `unconfirmed`, inspect the item and currency balance before retrying.

## Live verification

At Voidbinder Sturzah on an isolated build 18414 realm, a regular level-90 priest upgraded the same chest piece from item level 489 to 493 while wearing it and from 493 to 497 while carrying it. Each upgrade spent 250 Valor Points. The client also identified a PvP item with no available upgrade, prevented a skipped rank, and reported insufficient Valor for a separate item. An ordinary logout and login confirmed the maximum rank, 200 remaining Valor Points, and the preserved gems and socket bonus.
