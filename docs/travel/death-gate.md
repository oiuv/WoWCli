# Death Gate

A death knight who has learned spell 50977 can use `death-gate` to
visit Acherus. Once the spell is ready again, cast it in Ebon Hold to
return near the departure point. Check the spellbook first. A newly
created death knight on the Scarlet Enclave map can still lack the spell.

```text
spellbook 50977
death-gate
location
cooldowns spell=50977
```

The command casts the spell, finds a new Death Gate created by this
character within five yards and uses it once. Stay still while casting.
`death-gate timeout=25` sets the default time budget in seconds for
casting, finding the gate and confirming arrival together.

## Read the result

- `death_gate.status` is `arrived` after the two gate effects hit this
  character and a new server teleport arrives. Check `arrival.map_id`,
  `arrival.position` and `arrival.kind` for the observed landing.
- `destination` is `acherus` for the configured landing in Ebon Hold.
  It is `departure` for a return within five yards of the most recent
  departure seen by this command during the same session. A different
  or unknown landing is `other`. After a reconnect, check the coordinates.
- `not_death_knight`, `not_learned`, `dead` and a server-reported
  `cooldown` prevent a cast. For a rejected cast, check `cast.reason_name`.
- `gate_unconfirmed`, `gate_blocked` and `out_of_range` mean the client
  did not use a gate. It ignores existing gates and other players' gates.
  `arrival_unconfirmed` means it used a gate but could not verify the
  full transfer. Check `location` before retrying.

## Live check

On an isolated 18414 realm, a level 55 death knight on map 609 received
`not_learned` and stayed in place. A warrior received `not_death_knight`.
The test fixture supplied a second ordinary death knight with the level and
spell for the travel checks. The character made two round trips, one from
Stormwind on map 0 and one from Durotar on map 1. Both landed at
`2359.64,-5662.41,382.28` on map 0. Both returned to the original
coordinates after normal cooldowns. An early retry with a server-reported
cooldown sent no new cast.

## Build 18414

The summoned game object is entry 190942, type 22. WoWCli checks
`GAMEOBJECT_FIELD_CREATED_BY`, sends the ordinary game object use
request, and matches spells 52751 and 53822 to the caster. The
realm chooses the destination. Its death knight script saves a recall
position outside area 4281 and reuses that position in Ebon Hold.

For the local pads inside Acherus, see
[floor transfers](../travel.md#acherus-in-the-eastern-plaguelands).
The [Icecrown Death Gates](../travel.md#icecrown-death-gates) are
separate quest destinations.
