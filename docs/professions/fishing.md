# Fishing

Learn Fishing from a trainer, stand at the water's edge, and face the water.
Run `fish` in an interactive session to cast once. WoWCli waits for the
current character's bobber to signal a bite, reels it in, and verifies
the catch against the carried inventory.

| Command | Effect |
| --- | --- |
| `fish [timeout=SECONDS]` | Make one attempt. The default wait for a bite is 30 seconds. |
| `fish-state` | Read the current or most recent attempt, including its status, spell ID, and bobber position when known. |

The `fishing_bite` event identifies the bobber. The `fish_result` event
reports `caught` with the item IDs and quantities when the catch enters
the bags. A `cast_rejected` result includes the realm's failure code.
If the loot window stays open with `loot_pending`, use `loot-state` and
`loot-take LOOT_GUID SLOT` after making room in the bags. See the
[loot guide](../items/loot.md) for window and slot details.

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
