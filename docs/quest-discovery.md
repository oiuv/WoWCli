# Quest discovery and navigation

Start `python -m wowcli --cmd play --interactive`. Use `quest-nearby [RADIUS]` to find NPCs
and world objects offering quests or expecting a turn-in. `quest-list NPC_ENTRY` approaches
the NPC and opens its quest dialog. Some scripted quests are accepted automatically when
this dialog opens.

Use `quest-info QUEST_ID` to read the quest text, objective IDs and current counts, and
rewards. NPC and world object names come from server template replies. Item objective names
come from local `Item-sparse.db2` when it is available. `creature-info ENTRY` and
`object-info ENTRY` provide template details independently.

For an active quest, `quest-poi QUEST_ID` reads its map markers. `quest-go QUEST_ID
[OBJECTIVE_INDEX]` uses local `mmaps` to walk to the nearest matching marker on the current
map. Use the objective index from the marker reply. Omitting it selects the turn-in marker.
Use the normal `accept`, `kill`, `collect`, and `turnin` gameplay verbs for quest actions.

When `data/dbc/AreaTrigger.dbc` is available, normal walking reports entering and leaving
area triggers to the realm. A quest POI indicates the area to explore. Walk through the
actual trigger and check the quest log for progress.

## Live check

An ordinary level 1 paladin found Marshal McBride with `quest-nearby`. Opening his dialog
started *Beating Them Back!* (28762). The quest reply identified Blackrock Battle Worg
(49871) and the objective count of six. After defeating six worgs, the test resumed from
the saved quest log in another session, used `quest-go` to walk to the server's turn-in
marker, and received the reward. The character reached level 3.

On the 5.4.8 test realm, a level 4 paladin walked into trigger 197 while exploring
The Fargodeep Mine (62). The realm marked the objective complete, and the quest was
still complete after the character logged in again.
