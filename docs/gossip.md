# NPC conversations

Use a normal `--cmd play --interactive` session. Find NPC entries with
`nearby RADIUS kind=unit`. Use `kind=go` to find game objects.

For a portal, chest or door, use `nearby 15 kind=go entry=181576`.
Each game object includes the numeric `go_type`, `go_state`, raw `go_flags`
and an `interaction_blocks` list. Check the same GUID again after an event
to see if its flags changed.

| Flag | Reported value | Meaning |
| --- | --- | --- |
| 0x01 | `in_use` | The object is busy. |
| 0x02 | `locked` | Opening it may require a key, spell or event. |
| 0x04 | `condition` | An interaction condition is active. |
| 0x10 | `not_selectable` | The object cannot be selected. |

An empty list only means these four flags are clear. Range, quest progress
and other server checks can still prevent the interaction. On a local
Naxxramas run, the Construct Quarter portal changed from `0x10` to `0`
on the same GUID when the test fixture completed the encounter. The central
orb showed `0x24` with a wing unfinished and `0x20` with all four complete.

## Conversation commands

| Command | Effect |
| --- | --- |
| `talk ENTRY [option=TEXT] [go=1]` | Approach and open the conversation. With an option, select by text substring. Use `go=1` for a game object. |
| `use-go ENTRY [loot=1] [quest=ID]` | Approach and use a game object. Request loot with `loot=1` or check a quest's progress with `quest=ID`. |
| `gossip-open ENTRY [go=1]` | Approach the visible NPC and open its conversation. Add `go=1` to use a visible game object. |
| `gossip-menu` | Read the current conversation, including the greeting, options, and any listed quests. |
| `gossip-choose ID\|text="TEXT" [revision=N] [code="TEXT"]` | Select an option by ID or unique text. Supply the code when the option is marked as coded. |

Use the `revision` from the observed menu when selecting by ID in a script.
The client rejects the choice if another menu arrived in the meantime.
Option rows include the server's quoted cost in copper and its confirmation prompt.

The `gossip_open` and `gossip_choose` results report the observed response.
A `menu` result carries the new menu. A `window` result identifies the
quest or service window opened by the server. The server can close the
conversation or send a point of interest. A result can include both a
point of interest and a new menu. A class trainer can return a
[reset quote](talents.md#reset-at-a-class-trainer) with the type and price
under `gossip_choose.quote`. Use `respec-confirm` to accept the charge.
`gossip-menu` reports an empty current
menu after the server closes it. `unconfirmed` means no recognized response
arrived during the wait.

The `gossip_menu`, `gossip_point`, and `gossip_closed` events report the
corresponding native updates. A point has an in-game name, map ID, and
two-dimensional world coordinates.

## Build 18414 protocol

`SMSG_GOSSIP_MESSAGE` supplies the menu, options, and quest titles.
`SMSG_GOSSIP_COMPLETE` closes the menu, and `SMSG_GOSSIP_POI` supplies the
map point. `CMSG_NPC_TEXT_QUERY` resolves the greeting's text ID to
BroadcastText IDs using `SMSG_NPC_TEXT_UPDATE`. WoWCli reads the greeting
variants from extracted `BroadcastText.db2` when available and requests
missing records using `CMSG_REQUEST_HOTFIX` and `SMSG_DB_REPLY`. The greeting
rows include the text source.

## Live check

In Darkshire, an ordinary character read a Watcher's greeting from
the realm and opened the engineering trainer window by selecting
"Train me." The client rejected an option request with an old revision.

In Stormwind, the character asked a city patroller for a profession
trainer and chose Alchemy from the submenu. The realm returned both a
directions dialogue and a map point for Stormwind Alchemy & Herbalism
at approximately (-8979.49, 763.87) on map 0. The client displayed the
colored Battle Pet Trainer option as ordinary terminal text.
