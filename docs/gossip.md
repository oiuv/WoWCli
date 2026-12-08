# NPC conversations

Use a normal `--cmd play --interactive` session. Find NPC entries with
`nearby RADIUS kind=unit`. Use `kind=go` to find game objects.

| Command | Effect |
| --- | --- |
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
point of interest and a new menu. `gossip-menu` reports an empty current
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
