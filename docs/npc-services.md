# NPC services

Start a player session with `python -m wowcli --cmd play --interactive`.

Use `npc-services [RADIUS]` to find visible trainers and flight masters. Use
`trainer-list NPC_ENTRY` to approach a trainer and read the trainer's current spell
list. Prices are reported in copper. Spell state 0 means already known, 1 means
available, and 2 means unavailable. Names come from local `Spell.dbc` when present.

## Live check

Reached Goldshire using the extracted navigation data and found Smith Argus using
`npc-services`. The realm returned 250 training entries, including requirements,
prices and trained state.
