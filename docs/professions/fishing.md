# Fishing

Learn Fishing from a trainer, stand at the water's edge, and face the water.
Run `fish` in an interactive session to cast once. WoWCli waits for the
current character's bobber to signal a bite, reels it in, and verifies
the catch against the carried inventory.

| Command | Effect |
| --- | --- |
| `fish-pools [RADIUS]` | List visible fishing schools, nearest first. The default search radius is 80 yards. |
| `fish [pool=GUID [preview=1]] [timeout=SECONDS]` | Make one attempt. With a pool, face that school and verify the catch came from it. The default wait for a bite is 30 seconds. |
| `fish-state` | Read the current or most recent attempt, including its status, spell ID, and bobber position when known. |
| `fish-tackle [lure=ITEM_GUID [preview=1] [replace=1]]` | Inspect tackle or apply a carried lure to the equipped pole. |

The `fishing_bite` event identifies the bobber. The `fish_result` event
reports `caught` with the item IDs and quantities when the catch enters
the bags. A `cast_rejected` result includes the realm's failure code.
If the loot window stays open with `loot_pending`, use `loot-state` and
`loot-take LOOT_GUID SLOT` after making room in the bags. See the
[loot guide](../items/loot.md) for window and slot details.

## Choose and apply a lure

Run `fish-tackle` to see your base and effective Fishing skill, fishing
poles in your bags, the equipped pole's durability and its temporary enhancement. Each
carried lure shows its item GUID, quantity, bonus and skill requirement.

```text
fish-tackle
equip-from POLE_GUID to=main-hand
fish-tackle lure=ITEM_GUID preview=1
fish-tackle lure=ITEM_GUID
fish-tackle lure=ITEM_GUID preview=1 replace=1
fish-tackle lure=ITEM_GUID replace=1
```

Replace `ITEM_GUID` with a lure's GUID from the list. A current temporary
enhancement requires `replace=1` to switch or refresh it. The preview
shows the expected effective rank after removing the current lure's
bonus and adding the selected lure. Item requirements are checked
against your current effective skill. The client reports `pole_broken`
when the equipped pole has no durability left.

A successful application reports the equipped pole's temporary enchant,
the consumed item or charge, and your observed Fishing skill. Use
`enchant-cancel-temp main-hand confirm=1` to remove the temporary effect.

## Fish from a school

Stand on the shore within ordinary casting distance of a visible school.
Use `fish-pools` to read its name, GUID, position, horizontal distance
and the effective radius reported by the realm. Copy a GUID from that list.

```text
fish-pools
fish pool=GUID preview=1
fish pool=GUID timeout=30
```

`ready` in a preview means the school is visible and within possible
casting range. The preview leaves the character facing and standing as
before. The realm chooses the bobber's exact position during a normal cast.
If it lands outside the requested school, `missed_pool` leaves the line
unreeled. Move closer to the shore or try from a better angle if casts miss.
If the school disappears, refresh `fish-pools` before choosing another GUID.

When the realm opens the loot window, WoWCli checks its source before
collecting. A successful targeted catch reports the same GUID in `pool.guid`
and `loot_source_guid`. If a different source opens, `different_loot_source`
leaves that loot available for inspection with `loot-state` or dismissal
with `loot-close`.

## Build 18414 protocol

The game object update identifies the bobber and its owner. The realm
signals the bite through `SMSG_GAMEOBJECT_CUSTOM_ANIM`. The client uses
`CMSG_GAMEOBJ_USE` once for that bobber and collects the fishing loot
through the normal loot window.

## Live check

An ordinary level 5 character learned Fishing from Arnold Leland in
Stormwind and cast from the canal dock. The realm sent the bite signal
and opened a personal fishing loot window. The carried inventory gained
one Raw Brilliant Smallfish (item 6291), and the loot window closed.

On 2026-12-15, an ordinary character previewed two overlapping schools
without turning or casting. A missed cast ended without reeling. When
the realm opened the other school's loot window, WoWCli reported the
different source and left the loot available for inspection. Fishing
from the selected Firefin Snapper School yielded an Iron Bound Trunk
(item 21150). The item was still in the bag after reconnecting.

A separate ordinary character fished near the Zuuldaia Ruins. A broken pole
returned `pole_broken` without spending the lure. With an intact pole,
Shiny Bauble raised effective Fishing from 30 to 55. Nightcrawlers then
replaced it and raised effective Fishing to 80. Refreshing the same
enchantment consumed one further lure and preserved the bonus. The
character caught two items. Removing the temporary enchantment restored
the new base skill of 31.
