# NPC services

Start a player session with `python -m wowcli --cmd play --interactive`.

Use `npc-services [RADIUS]` to find visible trainers and flight masters. Use
`trainer-list NPC_ENTRY` to approach a trainer and read the trainer's current spell
list. Prices are reported in copper. Spell state 0 means already known, 1 means
available, and 2 means unavailable. Names come from local `Spell.dbc` when present.

Use `taxi-list NPC_ENTRY` to approach a flight master and read the current node and
the character's known nodes. Visiting a new flight master may unlock its node. Local
`TaxiNodes.dbc` supplies names and positions.

Use `taxi-take NPC_ENTRY NODE_ID` for a direct flight to a known node. The `taxi_take`
event reports the start result. A result code of 8 means the realm accepted the flight.
Wait for `state` to report `on_taxi=false` at the destination to verify arrival.

## Live check

Reached Goldshire using the extracted navigation data and found Smith Argus using
`npc-services`. The realm returned 250 training entries, including requirements,
prices and trained state.

Verified flights between Stormwind and Goldshire in both directions. The client sent the
spline completion acknowledgment and the realm cleared the flight state at each
destination. Both sessions logged out normally.
