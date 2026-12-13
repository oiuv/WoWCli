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

## Deliver a letter to a capital

On map 0, turn in The Battle For The Ebon Hold (13166) to Highlord Darion
Mograine (31084). Accept the letter for your faction. Use the capital
portal while the letter quest is `complete` in your log. Re-export
[`travel-portals.json`](../travel.md) from your realm's world dump
to include both portals.

### Alliance

```text
accept 31084 13188
quest-journal 13188
travel-route 0 -9143.58,375.103,90.6907
travel-to 0 -9143.58,375.103,90.6907
quest-turnins 13188
```

### Horde

```text
accept 31084 13189
quest-journal 13189
travel-route 1 1321.81,-4383.19,26.23
travel-to 1 1321.81,-4383.19,26.23
quest-turnins 13189
```

The routes end at the city entrances. To continue on foot on the
tested realm, use the destination for your faction. Check the result
after each walk. If a city event produces `teleported`, check
`quest-turnins` again and resume from the new position if the contact
is still out of view.

| City | Walk | Ask for the reward | Collect |
| --- | --- | --- | --- |
| Stormwind | `goto-path -8363.06,232.236,157.073 range=3 timeout=265` | `quest-offer 29611 13188` | `quest-claim 13188` |
| Orgrimmar | `goto-path 1669.58,-4343.08,28.4461 range=3 timeout=265` | `quest-offer 39605 13189` | `quest-claim 13189` |

The Alliance portal uses object
193053 and spells 58420 → 58421. The Horde leg uses 193052 and spells
58418 → 58419. The planner checks the quest phase, faction, spell effects
and destination. If a direct route reports `quest_required`, compare
`quest_status` with `blocked_leg.allowed_quest_states`. A visible portal
alone does not establish eligibility. Use `death-gate` for a regular
return trip.

## Live check

On an isolated 18414 realm, a level 55 death knight on map 609 received
`not_learned` and stayed in place. A warrior received `not_death_knight`.
The test fixture supplied a second ordinary death knight with the level and
spell for the travel checks. The character made two round trips, one from
Stormwind on map 0 and one from Durotar on map 1. Both landed at
`2359.64,-5662.41,382.28` on map 0. Both returned to the original
coordinates after normal cooldowns. An early retry with a server-reported
cooldown sent no new cast.

On the isolated 18414 realm, the fixture set up two ordinary death
knights through the objectives of quest 13166. Both turned it in to
Mograine, checked that travel was blocked without the letter and
accepted their own follow-up. Both walked to the portal. Stormwind
returned `same_map` and Orgrimmar returned `cross_map`. Both matched the
coordinates above. After delivering the letters and using Death Gate
to return, both previews reported `quest_required` with `rewarded`.

## Build 18414

The summoned game object is entry 190942, type 22. WoWCli checks
`GAMEOBJECT_FIELD_CREATED_BY`, sends the ordinary game object use
request, and matches spells 52751 and 53822 to the caster. The
realm chooses the destination. Its death knight script saves a recall
position outside area 4281 and reuses that position in Ebon Hold.

For the local pads inside Acherus, see
[floor transfers](../travel.md#acherus-in-the-eastern-plaguelands).
From any of the four upper wings, [return to the roof](acherus.md)
using a flying mount. The [Icecrown Death Gates](world-portals.md#icecrown-death-gates) are
separate quest destinations.
