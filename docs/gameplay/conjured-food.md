# Conjured food and Refreshment Tables

Run these commands in a [persistent play session](../../README.md#interactive-gameplay).

## Conjure food

A mage who knows Conjure Refreshment can make food for their current level.
Use the existing inventory and recovery commands to see or eat it.

```text
conjure-refreshment preview=1
conjure-refreshment
refreshments
eat ITEM_ID
```

## Share food with a table

A mage who knows Conjure Refreshment Table can place one. Teammates can
list nearby tables and take a serving while standing within five yards.
Copy the table GUID from the placement result or the list.

```text
refreshment-table place
refreshment-table
refreshment-table take TABLE_GUID preview=1
refreshment-table take TABLE_GUID
```

The table's food depends on the mage's level. Check
[`refreshments`](../items/bags.md#recovery-food-and-drink) for the food's
required level and whether it restores health, mana or both.

`conjure_refreshment_result` and `refreshment_table_result` report
`received` after the expected item count increases in your bags, with the
before, after and received quantities. Table placement reports
`table_placed` when the new object appears. A preview sends no action.
Add `timeout=SECONDS` to set the action's observation window. The default
is 15 seconds. `item_unconfirmed` and `table_unconfirmed` mean the expected
update did not arrive before the window closed.

## Live check

On a local build 18414 realm, ordinary level 74 and 90 mages each conjured
20 portions of their personal food and placed their respective tables.
A party member took 20 portions from each table. Eating a Mana Bun reduced
the portion count by one and activated both health and mana recovery.
The interaction check rejected a nearby player outside the party.
