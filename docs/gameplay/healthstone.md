# Healthstones and Soulwells

Run these commands in a [persistent play session](../../README.md#interactive-gameplay).

## Make a Healthstone

Run `healthstone` to see your carried stone, its remaining charges, learned
spells, and visible Soulwells. A warlock who knows Create Healthstone can make
a stone or refill a partly used one with `healthstone create`.

```text
healthstone
healthstone create preview=1
healthstone create
use-item 5512 self
```

## Share a Soulwell

A warlock who knows Create Soulwell places the well directly. Party and raid
members use their own sessions to find the well GUID and take or refill a
stone. Stand within five yards of the well.

```text
healthstone place-well
healthstone
healthstone take WELL_GUID preview=1
healthstone take WELL_GUID
```

Copy `well.guid` from the placement result or a GUID from the `wells` list.
The list includes the owner, group access, and distance.

The `healthstone_result` event reports `well_placed` when the new object
appears, `created` when a stone reaches your bags, and `refilled` when the
same stone has more charges. `already_full` skips the interaction to save a
use of the well. `preview=1` checks whether the action is ready without
sending it. Add `timeout=SECONDS` to set the observation window. The default
is 15 seconds. `well_unconfirmed` and `item_unconfirmed` mean the expected
update did not arrive before the window closed.

## Live check

On a local 5.4.8 realm, an ordinary warlock created a three-charge Healthstone
and placed a Soulwell. An ordinary priest in the party took a stone, used it
once, and refilled the same item from two charges to three. A nearby player
outside the group received an access denial, and a player carrying a full
stone skipped the interaction.
