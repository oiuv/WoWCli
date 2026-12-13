# Cross-map travel

[All guides](README.md#travel) · [Plan a route](#plan-a-route) · [Dungeon and raid routes](instances/README.md) · [Live checks](#live-check)

| Goal | Start here |
| --- | --- |
| Get your bearings | [Location](travel/locations.md) · [Facing](#face-a-direction-or-wait-for-travel) · [Coordinate conversion](travel/locations.md#convert-a-guides-coordinates) |
| Move on foot | [Walk](#walk-to-coordinates) · [Strafe or back up](travel/movement-forces.md#step-without-turning) · [Jump](travel/movement-forces.md#jump-on-foot) · [Swim](#open-water-movement) · [Walk on water](#walk-on-water) |
| Change zones | [Local portal](#walk-through-a-local-portal) · [NPC dialogue](#dialogue-teleports) · [Capital cities](#capitals-and-pandaria) · [Return home](npc-services.md#hearthstone) |
| Fly or board | [Flying mount](npc-services.md#flying-mounts) · [Start indoors](travel/indoor-takeoff.md) · [Flight master](npc-services.md#flight-masters) · [Ships and zeppelins](#taking-a-scheduled-transport) · [Tram](#deeprun-tram) |
| Reach a quest area | [Acherus](#acherus-floor-transfers) · [Wandering Isle](#leaving-the-wandering-isle) · [Gilneas](#gilneas-gunship) · [Deepholm](#the-maelstrom-to-deepholm) · [Isle of Thunder](#the-isle-of-thunder) |

## Prepare portal data

Export area triggers, fixed clickable portals, and supported dialogue routes from an offline 18414
`world.sql` or a ZIP containing it. Use world data that matches your realm.

```powershell
python -m wowcli data travel-portals "C:\path\world-database.zip" --output data/travel-portals.json
```

Put `travel-portals.json` beside `dbc/` in the active WoWCli data directory.
The export provides destination coordinates and the positions of fixed portal
objects. `AreaTrigger.dbc` provides trigger geometry and `SpellEffect.dbc`
identifies teleport effects with a database destination. Ground movement uses
the extracted `mmaps/`. Re-export an existing bundle to add the latest portal
objects and dialogue routes.

## Plan a route

`travel-route MAP_ID [X,Y,Z|checkpoint|window|throne]` returns a route without moving. It prefers fewer
map crossings, then a shorter estimated trip. The estimate includes ground
approaches and, for scheduled transports, the wait and ride. `travel-to MAP_ID [X,Y,Z|checkpoint|window|throne]`
follows the route and recalculates after each leg. Give X, Y and Z as one
comma-separated argument to walk to a point on the destination map.
Inside the [Bastion of Twilight](#bastion-of-twilight-checkpoints), use
`671 checkpoint` to select the last unlocked boss room. In Blackrock Mountain,
`409 window` picks the [Molten Core window](#molten-core-window).
Inside Icecrown Citadel, `631 throne` routes to [the Frozen Throne](#the-frozen-throne).
For a destination on the current map, the planner compares the estimated
walk to trips on supported local transports, including the estimated wait.
A route that stays on the current map can combine walking and a sailing.
An on-map request without coordinates completes at the current position.
For same-map trips with mesh data, the planner ranks possible approaches
by straight-line distance first. It checks actual paths in that order
and skips approaches that can no longer improve the trip.

```text
travel-route 530
travel-to 530 timeout=180
```

A route can combine walking through a trigger with clicking a portal. The
client approaches the portal and uses it when the expected object is visible
within five yards. Fixed portals use a single cross-map spell destination
or a verified same-map device. Re-export the portal data after updating
WoWCli to pick up newly supported devices.

The overall timeout defaults to at least 600 seconds and can grow with
scheduled transport legs. `timeout=SECONDS` sets the time allowed for the
whole trip. `timed_out` means the trip used that time, and completed legs
remain in `travel_result` along with the current map and position. If the
character dies during the final walk, the result is `character_unavailable`.
If the walk fails because there is no path, it is `destination_unreachable`.
The client can try other routes when an entrance is unreachable. A clickable
leg has `kind=gameobject` and includes the object entry and spawn ID. The
realm applies its usual level, quest, group and instance-entry rules.

A run speed above zero does not guarantee freedom of movement. `state`
reports `rooted` from the current mover's server updates. If a walk
stalls for 30 seconds and the mover is still rooted, the trip reports
`movement_locked` and leaves that entrance eligible for the next attempt.
A shorter trip deadline can produce `timed_out` with `rooted=true`.
Use `combat-state` to check active auras and retry after the root clears.
Brief roots can clear during the walk without a retry.

If the server returns a transfer abort for the attempted destination,
`travel-to` ends that leg with `transfer_aborted`. The leg's `transfer_abort`
includes `map_id`, `reason`, `reason_code`, and the optional server `argument`
(`null` if absent). The session also emits a `transfer_aborted` event.
When no arrival or rejection is observed before the confirmation window
ends, the leg reports `portal_unconfirmed` if the trip still has time left.

The realm can also send a `game_error` event. It includes `error_code`,
`argument1` and `argument2` with `null` for absent arguments. A fresh
instance error during a cross-map attempt ends the trip and appears in
the leg's `game_error`. The packet has no map ID. Other error codes and
messages seen before the attempt do not end the wait.

| Code | Travel status |
| --- | --- |
| 459 | `level_required` |
| 460 | `raid_group_required` |
| 462 | `access_requirements_unmet` |

An `area_trigger_denied` event identifies the refused entrance by
`trigger_id`. This build may omit the final `entered` bit, in which case
the value is null. A fresh refusal for the exact trigger ends the wait
with `area_trigger_denied`. If a more specific game error or transfer
abort has also arrived, the leg keeps its specific status and includes
`trigger_denial`. Check the event stream for notices arriving later.

In this realm's `HandleAreaTriggerOpcode`, the explicit trigger refusal
is sent when a Finder group tries to leave one dungeon for another map
and entry fails. A level 58 character matched into Lower Blackrock Spire
walked into Blackwing Lair's entrance. The same leg recorded a transfer
abort (map 469, reason 20, argument 9) and a refusal for trigger 3726 with
no trailing bit. The character stayed on map 229. The reason code alone
cannot identify a missing level requirement. Ordinary attempts at the
Siege of Orgrimmar gate produced error 460 without a trigger refusal,
and converting to a raid allowed the next attempt to reach map 1136.

For `raid_group_required`, form a group, have its leader run `raid`, then
check `group-state` for `raid=true`. At the Siege of Orgrimmar entrance
on the local realm, both solo and party attempts returned 460 within a
second. Four level-90 characters entered after forming raids. A level-89
member received a separate transfer abort (reason 20). The 459 and 462
cases were checked with packet tests.

If you are still standing inside a cross-map entrance after a rejection,
repeat `travel-to` when ready. The client walks out along a short mesh
path and checks for a transfer or a fresh refusal. If neither arrives,
it walks back in. A missing exit path gives `trigger_exit_unreachable`.
The command never resends an entry event while standing still.

At trigger 9245, a second party attempt returned 460 again after walking
out. After raid conversion, all four characters entered map 1136 on
request, including the member who retried after reaching level 90.
Offline tests cover realms that require a walk back into the entrance.

An isolated realm test exhausted short time limits before an area trigger,
while approaching an NPC, and during a walk after a confirmed teleport in
Shadowfang Keep. The character resumed from the reported position and reached
the destination. A locked Throne of the Tides teleporter returned `timed_out`
with a short limit and `portal_unconfirmed` after its confirmation window
with a longer limit.

Ordinary characters on an isolated realm confirmed `expansion_required`
with argument `3` at Well of Eternity and `map_not_allowed` at End Time
with the heroic entrance temporarily disabled. A permitted character then
entered Well of Eternity successfully.

## Face a direction or wait for travel

- `face RADIANS` turns the character to an absolute orientation.
- [`jump`](travel/movement-forces.md#jump-on-foot) jumps in place.
  Preview a forward jump with `jump forward preview=1`.
- [`movement-force`](travel/movement-forces.md) reports a sustained push or pull.
  Use `movement-force wait-gone=5` to wait for a removal.
- [Instant knockbacks](travel/movement-forces.md#instant-knockbacks) move
  the character automatically. Check `knockback_movement` for the landing.
- `wait-map MAP_ID [timeout=SECONDS]` waits for the expected map after
  a crossing or teleport. It starts no movement and defaults to 120 seconds.
- `hold X,Y,Z seconds=S [fight=1] [entries=A,B] [radius=R] [until=COND]`
  walks to a spot and stays nearby until time runs out or the condition
  matches. Fighting is enabled by default. Use `fight=0` for a passive wait.
- `leave-camp [entries=A,B] [radius=R] [dist=D]` checks for hostiles
  within 30 yards by default. If it finds any, it tries to move 35 yards
  away and deal with pursuers.

## Approach one visible creature or object

```text
nearby 95 kind=unit entry=10556 aura=17743
goto-npc 10556 guid=GUID range=3 wait=0
nearby 60 kind=go entry=171938
goto-go 171938 guid=GUID range=3 wait=0
```

Replace `GUID` with the full decimal or hexadecimal ID of the selected
row. See [aura filters](travel/locations.md#find-a-unit-by-aura) to find
sleeping peons. With a GUID the client waits for that individual only.
A missing target stops the step without walking to a spawn hint or a
different object with the same entry. `wait=0` checks the current view
once. Omit the GUID for the ordinary nearest match and location hints.

`wait=S` limits the initial search. `timeout=S` (default 300) covers
preparation, searching and walking, including detours. If the total
budget expires first, the error includes `timeout` and the requested
entry and GUID. A shorter search for an absent GUID returns `not-visible`.
The next command starts with its own budget.

In the Valley of Trials, both a missing object and an absent NPC GUID
with `wait=4 timeout=0.4` stopped in about 0.51 seconds including local
session overhead. With `wait=0.2 timeout=4`, the NPC lookup returned
`not-visible` in 0.31 seconds. The character stayed in place in all three
cases, then reached a specific cactus and returned to NPC 9796.

Read `goto_object_result` for the actual GUID, map, character and target
positions, distance and `within_range`. Recheck the target if its state
can change during the walk. Approaching does not use an item or open loot.

Two local characters chose the second closest match. They reached the
requested peon at 2.295 yards and the requested cactus at 2.546 yards.
Both stayed in place for a missing GUID.

## Walk to coordinates

If you have a guide's zone percentages, [convert the pin to world coordinates](travel/locations.md#convert-a-guides-coordinates) first.

To check a direct walking route before moving, use the same point and
range with `preview=1`. This reads local navigation data without initiating
movement, combat, pet calls or corpse recovery.

```text
goto-path 2383.7,-5645.17,421.484 map=0 range=0.7 preview=1
goto-path 2383.7,-5645.17,421.484 map=0 range=0.7
```

From the Heart of Acherus this example leads to the pad down to the hall.
A preview reports `in_range`, `route_available` or `no_path`. When a
mesh path exists, `path_length` measures it in yards, `path_end` gives
the final mesh waypoint and `gap` measures the distance from that point
to the requested coordinates. A partial path can still be useful when
its endpoint satisfies `range`. The preview covers the direct ground
path. Use `travel-route` for portals or other travel legs. Gate crossings
with special ground links may become available during the actual walk.

`goto-path 3738.64,3567.67,298.52 map=571 range=0.3 timeout=15` walks
toward a point at the Borean Tundra tower. Walking into a portal can take you
to a different floor, even on the same map. The client stops following the
old path when the server transfers the character.

A realm update to walking speed produces `walk_speed_changed` with the
movement counter and speed in yards per second. Check the current
`walk_speed_yards_per_second` in `state`. The client acknowledges walk,
run, backward run and swim changes in arrival order, including changes
received before the first player position.

In an isolated check, a monk walked the Durotar route below at a reduced
pace, then returned at the normal pace. Previews reported 1.5 and 2.5
yards per second. A second player measured 1.48 and 2.51, respectively.
A separate backward speed change from 4.5 to 2.25 left walking speed at
2.5. All speed settings were restored.

Add `walk=1` to move at the character's walking speed for one ground
route. A preview reports `mode=walk` and the initial `yards_per_second`.
The default pace is running. Use this option on foot, separately from
`swim=1`, flight or vehicle controls.

```text
goto-path 1191,-4302,21.4 map=1 range=0.5 walk=1 preview=1
goto-path 1191,-4302,21.4 map=1 range=0.5 walk=1
goto-path 1177,-4302,21.32 map=1 range=0.5
```

On the isolated 18414 realm a hunter followed the steps above from
`1177,-4302,21.32` in Durotar. A warrior observed no movement during
preview. On the outbound trip the warrior received the walking flag
and measured 2.47 yards per second. The flag cleared at the stop and
the return run measured 6.95 yards per second.

Read `goto_result.status` before sending the next movement command.

- `no_path` stops an ordinary ground walk before an unsupported segment.
  Check `reason` and any `path_end` and `gap`. When the mesh or helper is
  unavailable, check the [navigation setup](../README.md#prepare-navigation-data).
- `arrived` means the walk reached its requested range.
- `teleported` includes the new server `arrival`. Plan again from the landing.
- `transfer_pending` means the new map has been announced. Wait for the
  character to appear there before using the coordinates.
- `interrupted` means the walk ended without a confirmed arrival.

The event also includes `from_map_id`, `destination`, `map_id` and `position`.
A timeout or a wrong starting map still produces a stuck error.

A transfer clears the previous trigger history. For example, after leaving
Un'Goro through 5462 and returning to Kalimdor by another route, the first
step at the Hatchery (6215) can only trigger areas at the new location.

### Resume walking after fear

When the realm revokes [movement control](gameplay/auras.md#wait-for-movement-control),
a path walk pauses. After control returns the client computes a new route
from the latest observed position. Time spent without control counts
toward `timeout` but pauses the no-progress check set by `stuck`.
If the deadline expires during the pause, `goto-path` reports
`movement-control-timeout` with the distance still to go. In an
[interactive session](session-recovery.md), wait for control and retry.

```text
control-state wait-mover=12
goto-path -9441,69,57.7 map=0 range=1.5 timeout=30
```

Short actions such as `step`, `jump` and `water-walk` return
`movement_locked` and `movement_sent: false` when started without
control. Choose a fresh direction or landing point after regaining it.

In an isolated duel, Fear interrupted a 37-yard walk with `stuck=2`.
Control changed from `revoked` to `pending` to `active`. The walk
finished in 14.74 seconds, 1.23 yards from the intended point.
The server and client final positions agreed within 0.001 yard.

## Walk through a local portal

Re-export `travel-portals.json` to add local area triggers. Give the map
and destination coordinates, even on the current map. From Darnassus near
the portal, preview the trip to Rut'theran Village, take it, then
walk back through the village portal.

```text
travel-route 1 8380.56,998.536,29.1294
travel-to 1 8380.56,998.536,29.1294
travel-to 1 9946.25,2612.97,1316.49
```

The planner checks the entrance volume when the walkable floor is below
its center. A successful leg requires a fresh `same_map` transfer near
the expected exit. The exporter skips any of the following entrances
when the realm binds a custom area trigger script to it.

| Passage | Map | First destination | Return destination |
| --- | ---: | --- | --- |
| Darnassus to Rut'theran Village | 1 | `8380.56,998.536,29.1294` | `9946.25,2612.97,1316.49` |
| Stormwind Mage Tower | 0 | `-9015.76,874.94,148.62` | `-9018.56,887.664,29.63` |
| Garm's Rise to K3 | 571 | `6153.08,-1074.07,403.478` | `6313.44,-1762.44,457.645` |
| Badlands dock to cliff | 0 | `-6547.88,-4443.24,332.079` | `-6519.82,-4608.52,28.4842` |
| Bleak Hollow | 1064 | `7257.04,5055.65,76.1677` | `6904.85,5503.34,3.43991` |
| Firelands Forgeworks | 1 | `5036.41,-2045.99,1368.39` | `5029.45,-2029.36,1148.97` |
| The Inner Spire | 1 | `3946.9,-2811.49,618.747` | `4309.55,-3278.11,1035.11` |
| The Crucible of Flame | 1 | `4679.1,-3675.53,696.452` | `4653.99,-3688.44,955.265` |

On the isolated 18414 realm, four characters verified all 16 directions
from starting positions set near the respective entrances. For Bleak
Hollow, a Horde character was sent back to Pandaria before accepting
The Storm Gathers (32680). After turning in Thunder Calls (32678) and
accepting 32680, both directions worked. Alliance uses 32681.

From Rut'theran Village, `travel-to 530 -4029.93,-11572.2,-138.296`
also took an Alliance character through trigger 542, walked across
Darnassus, and used portal 207995 to reach the Exodar. The two arrivals
were reported as `same_map` and `cross_map`, in that order.

### One-way passages

Start near the appropriate entrance. Use `travel-route MAP X,Y,Z` to
preview the approach and `travel-to MAP X,Y,Z` to follow it. Multiple
entrances can lead to the same point. Look for `trigger_id` in the plan.

| Map | Entrance | Trigger | Landing |
| ---: | --- | ---: | --- |
| 530 | Socrethar's Seat | 4523 | `4773.76,3451.27,105.15` |
| 530 | Invasion Point returns | 4561, 4562 | `-3278.63,2831.31,123.01` |
| 534 | Hyjal human camp | 4311 | `4954,-1886.2,1326` |
| 534 | Hyjal orc camp | 4312 | `5499.96,-2756.8,1488.96` |
| 534 | Hyjal night elf camp | 4313 | `5163.02,-3428.31,1627.61` |
| 1 | The Hatchery | 6215 | `4566.25,-2585.61,829.51` |
| 0 | Ebon Hold west | 5128 | `2472.67,-5530.10,420.642` |
| 0 | Ebon Hold south | 5130 | `2397.37,-5581.06,420.643` |
| 0 | Ebon Hold north | 5132 | `2522.45,-5605.7,420.642` |
| 0 | Ebon Hold east | 5134 | `2448.02,-5655.82,420.643` |
| 0 | Ebon Hold lower floor | 5135, 5136 | `2435.77,-5610.34,366.82` |
| 0 | Ebon Hold west landing | 5137 | `2472.9,-5530.64,420.643` |
| 0 | Ebon Hold to the ground | 5138 | `2415.16,-5733.04,153.922` |

On the isolated 18414 realm, four characters confirmed all 15 entrances.
The Hyjal camp tests started inside the raid. Ebon Hold on map 0 is
separate from the starter zone on map 609. For the roof, use the
[balcony and flying mount route](travel/acherus.md).
The ground planner omits the return triggers 5127, 5129, 5131 and 5133. The last reachable points on the
tested mesh were about 15 yards from the trigger centers, outside their
four-yard radii. Sampling the static collision model at 1.5 and 1.125
yards placed all four volumes in a space disconnected from both the
halls and the exterior. See [the floor transfers](#acherus-in-the-eastern-plaguelands)
for the working route between the hall and the Heart of Acherus.

On an isolated 18414 realm, four characters tried these returns from
their matching wing landings. The last mesh waypoints fell 15.03–15.18
yards short. The straight extensions intersected the static model
`Deathknightnecropolis_Flyable.wmo` more than 14 yards from the trigger
centers. An older client's straight-line fallback activated two returns
through this obstruction. That result did not establish a walkable route.
Both preview and execution now report `no_path` on all four routes and
leave the characters in place. Each character also completed a short walk
and return within its wing. Two continued to pad 29589 and observed
`teleported` at the hall landing at Z=377.021.

A separate offline check of all 24,583 triangles of the placed model
found the nearest surfaces 14.08–14.29 yards from the trigger centers.
On a 0.425-yard grid with 0.75 yards of spherical clearance, the four
centers shared a volume separated from the exterior, the four wing
landings and the top of the hold. This is a collision estimate. No
flight into that space has been verified.

## Dalaran well

Near the well in Dalaran, preview the shortcut to the sewers and take it.

```text
travel-route 571 5794,562,629.3
travel-to 571 5794,562,629.3 timeout=30
```

Look for trigger `5273` and `movement=jump`. The approach point is on
the rim. The client walks there using `mmaps/`, checks the opening and
shaft floor using `vmaps/`, then jumps. If the trajectory or landing
cannot be verified it returns `jump_clearance_unconfirmed`.
A fresh transfer to the sewers confirms arrival.

On an isolated 18414 realm two characters approached from opposite
sides and reached the sewer landing. A separate 0.01-second attempt
expired without leaving the starting point.

## Naxxanar

Re-export `travel-portals.json` to use the three pairs of pads on map 571.
Give the landing coordinates to `travel-route` or `travel-to`. These examples
start near each pair, with the two upper portals sharing the same platform.

| Passage | Up | Down |
| --- | --- | --- |
| Ground to lower floor | `travel-to 571 3734.47,3563.81,290.806` | `travel-to 571 3801.91,3587.51,49.309` |
| Breaking Through (11898) | `travel-to 571 3744.32,3567.88,341.6` | `travel-to 571 3737.85,3559.91,298.52` |
| Last Rites (12019) | `travel-to 571 3688.66,3577.32,473.338` | `travel-to 571 3737.85,3559.91,298.52` |

The upper entrances are only 1.7 yards apart. The approach checks for
the neighboring trigger and turns before it if needed. On the isolated
18414 realm, trigger 5340 with only quest 11898 active sent two transfers,
first to Z=341.58 and then to Z=473.338. Use the 341.6 landing for 11898.
Its route uses trigger 5341. All six directions were verified, including
the two upper round trips with the respective quests in progress.

## Voltarus

From the ground entrance in Zul'Drak, preview and take the route to
the top floor. The last command returns to the ground.

```text
travel-route 571 6173.23,-2028.86,455.793
travel-to 571 6173.23,-2028.86,455.793
travel-to 571 6179.99,-2023.06,245.26
```

The trip up uses triggers 5051 and 5079, with a walk between them.
The trip down uses 5080 and 5061. These two return pads use
`movement=enter_then_leave`. If entering leaves you on the platform,
the client finds a walkable point outside the pad and steps off to
trigger the transfer. Each leg needs a fresh arrival on its target floor.

Two characters completed the ground-to-top round trip on the isolated
18414 realm. Two others tested the pairs separately.

## Acherus floor transfers

Re-export `travel-portals.json` to include the two pads on map 609.
Give a destination on the other floor to `travel-to`. The following
commands preview and follow a route from the Death Knight starting
platform to Siouxsie, then return to the upper floor.

```text
travel-route 609 2379.4,-5648.5,382.6
travel-to 609 2379.4,-5648.5,382.6
travel-to 609 2355.84,-5664.77,426.03
```

A `proximity` leg walks to a visible pad caster. The server triggers
the teleport when the character enters range. The client checks the
new arrival against the spell destination before walking onward.
The upper pad uses spell 54725 and the lower one uses 54699.
The planner can still walk directly between points on the same floor.

On an isolated build 18414 realm, two Alliance and one Horde level 55
Death Knights each traveled in both directions. An independent observer
confirmed all six endpoints. A separate trip to Instructor Razuvious
stayed on the upper floor.

### Scourge Gryphons to Death's Breach

Re-export the same file with the gryphon spawns and spell clicks. Keep
`SpellEffect.dbc` and `TaxiPathNode.dbc` in `dbc/` to resolve the flight
path and landing. From the upper floor, travel to Salanar and back with

```text
travel-route 609 2351.8,-5701.3,154
travel-to 609 2351.8,-5701.3,154
travel-to 609 2355.84,-5664.77,426.03
```

The outbound route walks onto the pad, approaches a gryphon and takes
flight 1053 to the ground. Quest 12657 must be complete or rewarded.
The return uses flight 1054 and the lower pad. Only Death Knights can
use the return gryphon. `travel-route` includes the `taxi_path_id` and
the applicable `required_quest_id` or `required_class_id` on the `taxi_ride`
leg. A known missing requirement stops `travel-to` before the first walk.
Look for `quest_required` or `class_required` and inspect `blocked_leg`.
When completion history is missing, the live interaction remains authoritative.

WoWCli checks the new flight spline, landing and end of taxi movement
before continuing on foot. A click without a flight returns
`flight_unconfirmed`. An explicit refusal returns `flight_rejected`.

On the isolated realm, a Horde character with the quest ready to turn
in and an Alliance character with the reward collected both made the
round trip. A separate observer checked their positions after each
direction. A fresh Death Knight and a warrior stayed in place when
the quest and class restrictions applied.

### Acherus in the Eastern Plaguelands

Death knights can [use Death Gate](travel/death-gate.md) to visit the hold
and return to their original departure point. For the letters to Stormwind
and Orgrimmar, use the [capital portals](travel/death-gate.md#deliver-a-letter-to-a-capital).
The pads below move between floors inside the hold.

On map 0, start in the lower hall. Re-export `travel-portals.json`
with the two Eastern Plaguelands spawns, then preview the climb,
take the pad to the Heart of Acherus and return to the hall.

```text
travel-route 0 2418.67,-5621.41,420.644
travel-to 0 2418.67,-5621.41,420.644
travel-to 0 2402.15,-5633.74,377.021
```

The upward `proximity` leg uses unit `29588` and spell `54744`.
The downward leg uses unit `29589` and spell `54746`. The planner
keeps these pads separate from the ones on map 609.

On the isolated 18414 realm, two characters made round trips in
opposite directions. Two others walked from the west and south
landing points of triggers `5128` and `5130` to the upper pad.
All six transfers matched the server's same-map arrival coordinates.

## Blackwing Lair

Re-export `travel-portals.json` to include the Orb of Command in Blackrock
Mountain. The realm requires the reward for Blackhand's Command (quest
7761) before the orb teleports a character. Form a group and have its
leader run `raid` to convert it to a raid.

```text
travel-route 469
travel-to 469 timeout=30
travel-to 0 timeout=30
```

The first command previews the route. The second approaches the visible
orb, clicks it, and waits for the realm to confirm arrival in Blackwing Lair.
From the entrance, the last command walks through the raid's exit.
If the orb sends no transfer or rejection, the attempt reports
`portal_unconfirmed` after the confirmation window.

Two ordinary characters formed a raid on an isolated 5.4.8 realm and
approached the orb through `travel-to 469`. The character without the
quest reward stayed outside and received `portal_unconfirmed`. The
other character arrived at the expected Blackwing Lair entrance, then
returned to Blackrock Mountain through the native exit with
`travel-to 0`. The fixture set both starting positions and one quest
reward state. After returning, the attuned character logged out. The
unattuned character was in combat when the realm refused logout.

## Ruby Sanctum

Use [Halion's Twilight Portals](combat-state.md#halion-in-the-ruby-sanctum)
to change realms during the encounter. Check the available direction with
`halion status`.

## Sunwell Plateau

Kalecgos's [Spectral Rifts](combat-state.md#kalecgoss-spectral-rift)
appear temporarily during combat. Use `kalecgos status` and
`kalecgos enter` in the arena.

## Shadowmoon Valley Legion Teleporter

Re-export `travel-portals.json` to include the Legion Teleporter. Near
the teleporter, use the command for your faction after claiming the
reward for Gaining Access.

| Faction | Quest ID | Command |
| --- | --- | --- |
| Alliance | 10589 | `travel-to 530 -2832.71,1950.02,201.25` |
| Horde | 10604 | `travel-to 530 -2742.77,2727,124.81` |

Use `travel-route` with the same destination to preview the trigger,
the required quest, and the expected landing. When `quest-journal`
shows `rewarded_bit=false` for that quest, the leg returns
`quest_required`. If the quest bit is unavailable, the client waits
for the realm's decision at the trigger. The client stops in the
trigger before the realm casts the spell, then confirms the landing
from the realm's same-map position update.

On an isolated 5.4.8 realm, ordinary Alliance and Horde characters
walked into the same trigger and arrived at their respective
destinations. The fixture placed the characters near the trigger,
disabled nearby creature spawns, and set the two quest reward states.
An unrewarded character received `quest_required` before moving.
Another unrewarded character with no local quest mapping reached
the trigger and stayed there without a teleport.

## Dialogue teleports

A leg with `kind=gossip` identifies its NPC or object, spawn ID and the
menu choices in the path. `travel-to` approaches the source, opens its
conversation, and checks the current menu before each selection. It follows
free, uncoded options with a single fixed destination. The realm checks
the usual quest, faction and instance requirements.

If the option is missing, the leg reports `gossip_option_unavailable` and the
planner can try another route. After the final choice, the client waits for
the realm's map transfer or an explicit abort for the attempted map. A
confirmed transfer returns the observed position.
Use [NPC conversations](gossip.md) to choose a paid or coded option manually.

The exporter recognises SmartAI actions that teleport the player directly
or cast a spell with one compatible database destination. This includes
linked actions and submenus described by the realm's gossip tables.

On an isolated 5.4.8 realm, an ordinary character accepted The Mission and
used Sky Admiral Rogers's menu to arrive in the Jade Forest. The route
confirmed the map change after the realm also sent a local position
correction.

### Molten Core attunement

Re-export `travel-portals.json` to include the reward requirement for
Lothos Riftwaker (14387). For SmartAI dialogues the exporter recognizes
an option with a single positive `QUESTREWARDED` requirement on the
player. The live menu remains authoritative for other conditions.

Near Lothos in Blackrock Mountain use these commands to check the option.

```text
quest-journal 7848
travel-route 409 1080,-483,-108
```

In a local raid the planner reported `quest_required` before retrieving
the Core Fragment and again with the item in the bag at 1/1. The command
`turnin 14387 7848` unlocked the option. The route then listed menu 5750,
option 0, with `rewarded` in `quest_options`.

The realm did not confirm the transfer via this NPC. After relogging,
the player still had the reward. The spell packet for 25139 named the
player as target with no hits or misses. The character remained on map 0
and `travel-to` returned `portal_unconfirmed`.

### Molten Core window

Stand near Lothos Riftwaker in Blackrock Mountain on map 0. Use
`409 window` to choose the window even when his dialogue is available.
The normal planner can also pick this entrance. Check for
`trigger_id: 3528` and `movement: jump` in the plan.

```text
travel-route 409 window
travel-to 409 window timeout=20
state
```

The entrance is above the walking surface. WoWCli uses `mmaps/` to
approach it and `vmaps/` to check the opening and a landing on the sill.
`jump_clearance_unconfirmed` means the jump was withheld. Check the
extracted maps and your movement speed. `jump_interrupted` means the
character's movement changed before the jump finished. Check the live
position before retrying.

The realm decides admission. The crossing requires a fresh transfer to
map 409 within three yards of the expected entrance. Two members of a
local raid used the named and automatically planned routes. Both arrived
at `1091.89,-466.985,-105.084`, saw the same instance and walked on.
A solo level 90 character entered as well. At level 45 the same character
received `transfer_aborted` with code 20 and argument 9. Another player
observed the character on the sill, from which it was possible to walk
back to Lothos.

### To Ravenholdt

Re-export `travel-portals.json` to add Mostrasz's dialogue at the Vermillion
Redoubt. As a rogue eligible for To Ravenholdt, start near Corastrasza.
The journal should show quest 29934 as `incomplete` before the trip.

```text
accept 55488 29934
quest-journal 29934
travel-route 0 14.685211,-1463.118896,173.92
travel-to 0 14.685211,-1463.118896,173.92 timeout=45
quest-journal 29934
turnin 56375 29934
```

The route approaches Mostrasz (56314), checks menu 56314 for free option
0 and waits for a same-map teleport to Ravenholdt Manor. The two NPCs
named Mostrasz have different entries. Hand in the quest to 56375 at the
destination after the journal confirms credit.

On an isolated 5.4.8 realm a rogue with prerequisite 29802 already rewarded
started about 46 yards away. Before acceptance the planner and travel
command returned `quest_required` without moving. After acceptance the
realm confirmed the landing, the objective advanced from 0/1 to 1/1 and
the second Mostrasz granted the reward. After relogging and returning to
the start, the completed trip was no longer offered.

### Shattrath to Caverns of Time

Zephyr in Shattrath offers a teleport to the Caverns of Time at Revered
reputation with the Keepers of Time. Re-export `travel-portals.json` to
include this route. Near Zephyr, preview the route and then use it with
the existing travel commands.

```text
travel-route 1 -8167.18,-4766.80,33.96
travel-to 1
```

WoWCli checks the menu Zephyr sends before selecting the teleport. If the
option is unavailable, the leg reports `gossip_option_unavailable` and the
planner can try another available route.

On an isolated 5.4.8 realm, an ordinary character at Neutral saw no
teleport option and remained in Shattrath. A Revered character selected
Zephyr's option through `travel-to 1` and received the server-confirmed
arrival at the Caverns of Time. The fixture set the starting reputation
and positioned both characters near Zephyr.

### Ulduar checkpoints

Re-export `travel-portals.json` to include Ulduar's teleport pads. While
inside map 603, preview or follow a route to a checkpoint's coordinates:

```text
travel-route 603 131.248,-35.38,409.803
travel-to 603 131.248,-35.38,409.803
travel-to 603 -706.122,-92.60,429.876
```

The first destination is the Formation Grounds. The second
`travel-to` returns to the Expedition Base Camp. The route preview
shows destinations from the realm's data. During execution, WoWCli
opens the pad's current menu and uses the free option only if the
instance offers it. Missing choices report `gossip_option_unavailable`
on that leg. A successful leg records the server's same-map landing
near the requested checkpoint.
When a choice is absent, the current route skips the other choices that
the same pad did not offer and can continue on foot.

On an isolated 5.4.8 realm, an ordinary character walked through the
Ulduar entrance. The initial menu and the menu after the first colossus
offered only the Base Camp. A route to the locked Formation Grounds read
the menu once and left the character on foot. After the second colossus
was defeated, the server offered the Formation Grounds. The character
used the native pads to reach it and return to Base Camp. Both arrivals
were confirmed by server movement updates. The fixture allowed solo raid
entry, positioned the character and reduced the two colossi's health.

### End Time checkpoints

Re-export `travel-portals.json` to include the Time Transit Devices in
End Time (map 938). Use `gossip-open 209441 go=1` at the entrance
device to see which Dragonshrine the current instance offers. Give
`travel-to 938 X,Y,Z` the coordinates of an offered destination.
`travel-to 938 3711.59,-375.389,113.064` returns to the Entryway of Time
from a shrine's device.

| Menu option | Coordinates |
|---|---|
| Entryway of Time | `3711.59,-375.389,113.064` |
| Azure Dragonshrine | `2997.37,570.222,25.3074` |
| Emerald Dragonshrine | `2959.33,64.8018,11.46` |
| Obsidian Dragonshrine | `4343.33,1294.59,147.504` |
| Ruby Dragonshrine | `3833.33,1101.35,83.413` |
| Bronze Dragonshrine | `4042.71,-351.774,122.216` |

The devices share the instance's progression menu. Once a device has
shown its options, the current route can avoid unavailable choices
at the other devices. A route to a locked checkpoint can continue on
foot. The same-map landing is confirmed against the destination position.

An ordinary character entered heroic End Time through the native instance
entrance on an isolated 5.4.8 realm. This run offered Emerald Dragonshrine.
A route to the locked Bronze Dragonshrine read the entrance device once
and remained on foot. The character used the devices to reach Emerald
Dragonshrine and return to the Entryway of Time. The server confirmed both
same-map landings and saved the character at the entryway on logout.
The same client build also repeated the Ulduar gate and round trip.

### Well of Eternity checkpoints

Re-export `travel-portals.json` to include the Time Transit Devices in
Well of Eternity (map 939). Use `travel-route 939 X,Y,Z` to preview a leg
and `travel-to 939 X,Y,Z` to follow it. The entrance is offered immediately,
Azshara's Palace unlocks after Peroth'arn, and the Well unlocks after
Queen Azshara. The client reads the current menu before each teleport.

| Menu destination | Coordinates |
|---|---|
| Start | `3219.32,-4995.56,194.1` |
| Azshara's Palace | `3490.91,-5005.29,197.63` |
| Well of Eternity | `3062.74,-5564.3,18.13` |

The live check used ordinary characters on an isolated realm with the End
Time achievement and three instance states: fresh, Peroth'arn defeated,
and Queen Azshara defeated. It verified the three menu states, unavailable
options, and confirmed arrivals from Start to the Palace to the Well and
back to Start.

### Deadmines checkpoints

Re-export `travel-portals.json` to include the Goblin Teleporters in
Deadmines (map 36). Use `travel-route 36 X,Y,Z` to preview the route and
`travel-to 36 X,Y,Z` to follow it. Interact while out of combat. After
Glubtok, the menu offers the entrance. It also offers the deepest checkpoint
unlocked by Helix Gearbreaker, Foe Reaper 5000, or Admiral Ripsnarl. When a
later checkpoint unlocks, it replaces the previous one in the current menu.

| Destination | Unlock | Coordinates |
| --- | --- | --- |
| Entrance | Glubtok | `-64.1528,-385.99,53.192` |
| The Mast Room | Helix Gearbreaker | `-305.321,-491.292,49.232` |
| The Foundry | Foe Reaper 5000 | `-201.096,-606.05,19.3022` |
| Ironclad Cove | Admiral Ripsnarl | `-129.915,-788.898,17.3409` |

Ordinary characters on an isolated realm used fresh and prepared instance
saves to verify all five menus across normal and heroic difficulty. They
completed three round trips from the entrance and confirmed that a replaced
checkpoint remained unavailable. The test disabled creature aggro to keep
the characters out of combat while checking travel.

### Throne of the Tides teleporters

Re-export `travel-portals.json` to include the two NPC teleporters in
Throne of the Tides (map 643). Defeat Lady Naz'jar to unlock travel in both
directions on normal and heroic difficulty. `travel-route 643 X,Y,Z` previews
a `spellclick` leg. `travel-to 643 X,Y,Z` walks to the nearby teleporter,
clicks it, and waits for the server to confirm the landing.

| Destination | Coordinates |
| --- | --- |
| Upper teleporter | `-14.72,796.57,808.12` |
| Lower teleporter | `-560.25,819.19,245.28` |

Before Lady Naz'jar is defeated, the server leaves the character at the
teleporter. The result is `portal_unconfirmed` because no teleport arrived.

Ordinary characters on an isolated realm walked from the instance entrance
to the lower teleporter. A fresh copy confirmed the locked interaction.
Prepared Lady Naz'jar saves confirmed both landings on normal and heroic.
Creature aggro was disabled to isolate the travel check.

### The Stonecore teleporters

After Slabhide is defeated, the two Stonecore teleporters connect the
entrance and the passage beyond the boss. Re-export `travel-portals.json`
to include both spawns on map 725. From inside the entrance, preview the
trip and use the same commands on normal or heroic difficulty.

```text
travel-route 725 1313.197,1236.351,246.957
travel-to 725 1313.197,1236.351,246.957
travel-to 725 853.575,999.710,317.326
```

The plan includes a `spellclick` leg. A fresh instance still shows the
teleporter, but the server ignores the click. WoWCli reports
`portal_unconfirmed` if no teleport arrives in the confirmation window.

Three ordinary characters entered from Deepholm on an isolated realm.
One tested the locked entrance. The other two used prepared normal and
heroic saves and received a same-map teleport in both directions. The
test disabled creature aggro to isolate navigation.

### Bastion of Twilight checkpoints

Inside the entrance hall on map 671, use `travel-route 671 checkpoint`
to preview the most advanced available landing without moving. Use
`travel-to 671 checkpoint` to walk to a visible Twilight Portal (51551)
and take it. An ordinary coordinate route inside the raid can use the
same shortcut. The four portals share a destination, which the realm
selects when you click.

| Last boss defeated | Encounter ID | Landing in AreaTrigger.dbc |
| --- | --- | --- |
| Halfus Wyrmbreaker | 1030 | 6437 |
| Theralion and Valiona | 1032 | 6442 |
| Ascendant Council | 1028 | 6626 |
| Cho'gall | 1029 | 6444 |

Read `checkpoint.source` to distinguish a lockout or a pending lock
warning from a defeat observed during this visit. A confirmed empty
mask gives `checkpoint_locked`. If there is no matching lockout or
observed kill, expect `checkpoint_unconfirmed`. A missing clickable
portal gives `portal_unavailable`. Check `legs[].arrival` when the
realm sends the player elsewhere (`unexpected_arrival`).

Four ordinary characters tested the entrance and all four landings in
10-player normal raids on an isolated realm. Each save included the
completed encounters, boss states and respawn timers. Omitting the
timers in a separate test let Valiona reset the encounter on load.
The lockout still listed the twins, and the client reported the
unexpected landing at Halfus.

### Firelands portals

Re-export `travel-portals.json` for map 720. Four NPCs share the name
*Circle of Thorns Portal*. Check the route's `entry`, `spawn_id` and
`kind` to see which one WoWCli will use. The two pairs unlock separately.

| Destination | Command | Unlock |
| --- | --- | --- |
| East of the entrance portal | `travel-to 720 362.498,-97.7795,78.3288` | Defeat Baleroc |
| Western portal | `travel-to 720 -359.944,206.012,52.32` | Defeat Baleroc |
| Upper platform | `travel-to 720 504.063416,476.256317,246.745483` | Complete the Circle of Thorns portal event |
| Lower platform | `travel-to 720 173.153091,283.155334,84.603622` | Complete the same event |

Use `travel-route 720 504.063416,476.256317,246.745483` to preview
the way up. With navigation data, WoWCli checks walking paths between
the portals. From the east it can take the `spellclick` portal west,
walk to the lower platform and use `gossip_hello` to reach the upper
platform. From the west it walks straight to the second pair. Clear
nearby enemies before travelling. The route does not fight for you.

Without Baleroc's defeat, the first pair accepts the click but no
teleport arrives. The result is `portal_unconfirmed`. Before the portal
event the second pair lacks the gossip flag. Look for `portal_locked`
on that leg and the spawn ID in `unavailable_portal_spawns`.

Four ordinary characters tested 10-player normal on an isolated realm
with neither, either or both unlocks. They verified the separate locks
and both round trips. One crossed back from the east and walked about
622 yards to the second pair. These tests used prepared raid saves.
After a Molten Lord killed the test characters, the observer raised
their health for the walking and event checks. Shannox's
Crystal Prison Trap (99837) stopped one character on the way. The
observer moved that character to the lower platform and cleared the
trap before the locked portal check.

### Dragon Soul teleporters

Re-export `travel-portals.json` for Dragon Soul (map 967). Use
`travel-route 967 X,Y,Z` to preview a route and `travel-to 967 X,Y,Z` to
follow it. A `gossip_hello` leg speaks to the named NPC and waits for the
server to confirm the immediate teleport. A visible portal whose gossip flag
is disabled reports `portal_locked` on its leg. The planner can then try a
different route. The realm controls which portals are available as bosses
and instance events are completed.

| Destination | Coordinates |
| --- | --- |
| Wyrmrest Base from the entrance | `-1810.5516,-2396.0664,45.6659` |
| Warlord Zon'ozz | `-1743.6478,-1835.1325,-220.509` |
| Wyrmrest Temple from Zon'ozz | `-1788.1086,-2374.2214,45.6464` |
| Yor'sahj the Unsleeping | `-1854.2331,-3068.6586,-178.339` |
| Wyrmrest Temple from Yor'sahj | `-1784.1575,-2413.6674,45.6492` |
| Wyrmrest Summit from Nethestrasz | `-1781.1884,-2375.1225,341.35` |
| Eye of Eternity | `13629.356,13612.099,123.485` |
| Wyrmrest Summit from the Eye | `-1811.4489,-2406.3552,340.79` |
| Wyrmrest Temple from the Summit, Skyfire, or Maelstrom | `-1768.1762,-2391.7094,45.6463` |
| Maelstrom | `-12109.2,12165.965,-2.7349` |
| Skyfire deck | `13444.9,-12133.299,151.136` |

Ordinary characters verified the locked entrance and all 13 portal spawns
on an isolated 10-player normal realm. The test used prepared raid saves,
placed characters near a few starting portals, and disabled creature aggro
to isolate travel. The route from the instance entrance to Wyrmrest Base took
about nine seconds. The return from Zon'ozz took about six seconds.

### Gate of the Setting Sun signal

Defeat Striker Ga'dok in the Gate of the Setting Sun (map 962) to unlock
Signal Flame. The `gate-signal` command walks to the flame and uses it.

```text
gate-signal status
gate-signal light
quest-journal 31363
```

`gate_signal_result` reports `lit` after the realm confirms the same-map
arrival at `1370.0,2283.6,402.328`. When Lighting the Way (31363) is
active, `quest.new_credit` records the increase observed for the flame
objective. The command reports `portal_unconfirmed` when the realm has
yet to confirm a transfer and `already_lit` if the flame is unavailable
for reuse. Add `timeout=SECONDS` to bound the point-to-point action.

On an isolated build 18414 realm, two ordinary characters approached the
flame from the same walkway. The fixture loaded separate saves from
before and after Ga'dok's defeat and gave both characters the active
quest. The first received no transfer or credit. The second received
the expected landing and changed the quest counter from 0/1 to 1/1.
The flame then reported `already_lit`, and the character walked away
from the landing with `goto-path`.

### Gate of the Setting Sun wall routes

Commander Ri'mok's defeat unlocks the two ropes down to the courtyard
in map 962. The courtyard's two return artillery launchers take players
back to the wall while the Raigonn encounter is idle. Re-export
`travel-portals.json` from the realm's world dump to include the four rides.

```text
travel-route 962 866,2316,296.264
travel-to 962 866,2316,296.264
travel-route 962 914,2304.87,364.797
travel-to 962 914,2304.87,364.797
```

The first destination is on the courtyard floor. The second is on the
wall near the western artillery landing. The route reports a
`vehicle_ride` leg with `trigger=spellclick` and a `vehicle_landing`
receipt once the character is off the vehicle and the forced movement
ends. The client then walks to the requested coordinates. An unavailable
ride can report `portal_locked` while the client looks for another route.

On an isolated build 18414 realm, an ordinary character rode both ropes
and both return launchers and continued walking after each landing.
A second ordinary character on a save before Ri'mok's defeat received
`portal_locked` for both ropes. The fixture supplied the encounter saves
and starting positions.

### Raigonn artillery

Defeat Ri'mok and engage Raigonn in the Gate of the Setting Sun.
`raigonn status` reports the carapace phase, visible targets, and which
courtyard artillery the realm currently marks as clickable.

```text
raigonn status
raigonn board
```

`raigonn board` approaches the nearest available artillery. Pass a GUID
from `raigonn status` to choose a particular launcher. `seated_on_weak_spot`
confirms the server transferred the character to the Weak Spot passenger
seat. `active_weak_spot_guid` identifies the target from the native
encounter frame, including while the unit is outside object visibility.
The server still applies spell facing rules in the passenger seat. For a
mage, `cast-confirm 1449` uses Arcane Explosion from the seat and reports
the weak spot in the spell's hit list when it connects. The phase changes
to `exposed` when the boss receives a Broken Carapace aura.

An ordinary mage on an isolated build 18414 realm pulled Raigonn, boarded
through `raigonn board`, and hit the weak spot with Arcane Explosion.
The client confirmed the passenger seat, the transition to `exposed`,
and the automatic exit when the weak spot died. The mage then defeated
Raigonn with normal combat commands and saw `defeated`. The fixture
loaded a save after Ri'mok and lowered encounter health and melee damage.

### Throne of Thunder Ji-Kun chamber exit

After defeating Ji-Kun in map 1098, walk through the Exit Chamber spell
area to leave the platform. Re-export `travel-portals.json` from the world
dump to include this route.

```text
nearby 40 kind=area-trigger entry=926
travel-route 1098 6095,4210,-6.303
travel-to 1098 6095,4210,-6.303
```

The nearby query identifies the active spell (141014), its caster, and
its position. The `spell_area` leg confirms a same-map server transfer at
`6099.95,4213.05,-6.35`, then resumes walking to the requested point. The
leg reports `portal_locked` when the exit area is absent near its entrance.

On an isolated build 18414 realm, two ordinary characters used the
same approach in separate 10-player normal raid saves. The post-kill
save showed the active spell area, confirmed the transfer, and
continued walking. The pre-kill save reported `portal_locked`. The
fixture supplied the raid saves and starting positions.

### Ji-Kun feather flight

In the Throne of Thunder, `jikun-wings status` lists nearby feathers,
remaining charges, and the active flight spell. `jikun-wings collect`
approaches the nearest usable feather. Pass a GUID from the status
output to choose one. The pickup is confirmed when the realm applies
the wings aura.

```text
jikun-wings status
jikun-wings collect
jikun-wings activate
fly-takeoff 6
fly-to 6117,4300,-25.2
fly-land
```

Encounter feathers grant Daedalian Wings. Each successful activation
uses one charge and authorizes flight for ten seconds. The post-encounter
feathers grant a reusable flight action with a one-minute flight aura.
The existing manual flight commands use the current floor and require
extracted model collision data for these flights.

On an isolated build 18414 realm, two ordinary characters collected
the feathers, activated each flight spell, took off, flew to a coordinate,
and landed. One used a post-kill raid save. The other killed a
fixture-placed egg with reduced health to obtain its native feather drop.
The combat wings went from four charges to three, then the flight aura
expired and the character continued on foot.

### Culling of Stratholme crate investigation

Enter map 595 and follow the road to Chromie at `1550.08,574.412,92.7899`.
```text
goto-path 1550.08,574.412,92.7899
gossip-open 26527
gossip-choose text="revealing the scourge plans"
culling-crates
```

Walk to each grain crate with `goto-path` and run `use-item 37888` beside it.
The spell selects the nearby crate helper. `culling-crates` reports the
server's count and whether the progress counter is displayed. The client
also emits `culling_crates` when the realm changes those fields.

| Grain crate | Coordinates |
| --- | --- |
| First | `1579.42,621.446,99.733` |
| Second | `1570.92,669.933,102.309` |
| Third | `1629.68,731.367,112.847` |
| Fourth | `1628.98,812.142,120.689` |
| Fifth | `1674.39,872.307,120.394` |

Re-export `travel-portals.json` to include Chromie's shortcut. Once the realm
reports five revealed crates, `travel-to 595 1810.29,1280.57,142.325` walks
back to Chromie and chooses her shortcut to the entrance of Stratholme.

An ordinary character on an isolated 5.4.8 realm entered through the native
portal, got the disruptor from Chromie, walked to all five crates, and took
the unlocked shortcut. The realm advanced the count from 0/5 to 5/5 and hid
the counter on completion. The fixture disabled unrelated creatures.

### Violet Hold event and return to the arena

At the lower-level Violet Hold entrance in Dalaran, use `travel-to 608`.
Inside, use these commands near Lieutenant Sinclari.

```text
violet-hold status
violet-hold start
violet-hold reenter
```

`start` walks into range, follows Sinclari's two confirmation menus and
waits for the realm to report a wave. `status` shows the last observed
wave, seal integrity percentage and whether the game's wave counter is
displayed. It also reads the main door's state when the object is visible.
The `violet_hold_progress` event carries changes to the wave and seal.

If you are outside the sealed door during the event, use `reenter`
beside Sinclari. It selects her return option and checks the same-map
teleport to the arena. Actions report their outcome in
`violet_hold_result`.

Once the event is active, `violet-hold status` lists the visible
Activation Crystals and their availability. Use `violet-hold crystal`
to approach the nearest selectable crystal. Use
`violet-hold crystal GUID` to choose a specific one from that list.

The activation result shows the defense system's reported spells,
whether the final lightning pulse was observed, and the target GUIDs
reported by the lightning casts. Activating a crystal prevents earning
Defenseless on that run.

On an isolated 5.4.8 realm, ordinary two-player groups completed this
sequence on normal and heroic difficulty. Both players entered from
Dalaran. The leader started the event, both clients read wave one and
100% seal integrity, and the player outside the closed door used
Sinclari to rejoin. The fixture placed the groups near the entrance
and disabled ordinary creature aggro.

In a separate heroic live check, an ordinary character walked to the
nearest crystal and received the defense cast sequence with no eligible
targets present. After three invaders spawned, selecting the crystal by
GUID produced a new defense system, the final pulse, and matching hit
GUIDs for all three invaders.

### Capitals and Pandaria

Re-export `travel-portals.json` for these routes. Supply coordinates to
select a landing on a continent with several destinations. For example,
in Stormwind an Alliance character can preview the journey, use the
portal to Paw'don Village, then return through the nearby portal.

```text
travel-route 870 -305.28,-1772.07,62.02
travel-to 870 -305.28,-1772.07,62.02
travel-to 0 -8998.14,861.254,29.6206
```

| From | Destination | Command |
| --- | --- | --- |
| Orgrimmar | Honeydew Village | `travel-to 870 3004.54,-543.62,248.15` |
| Honeydew Village | Orgrimmar | `travel-to 1 2025.91,-4705.53,28.3764` |
| Either faction's shrine | Dalaran | `travel-to 571 5807.75,588.24,661.93` |
| Darnassus | The Exodar | `travel-to 530 -4029.93,-11572.2,-138.296` |
| Stormwind or Orgrimmar | Tol Barad Peninsula | `travel-to 732` |

The planner uses your faction's portals, including the ones in the
Vale, Shattrath, Dalaran and Hellfire Peninsula. A force-cast leg checks
the actual arrival within three yards of the expected landing.

Stormwind's portal appears when **The King's Command** (29547) is
complete or rewarded. Sky Admiral Rogers can take you to the Jade Forest
after turn-in while **The Mission** (29548) is in progress. If both
routes are locked, check `quest_required` and `blocked_leg` before
walking. The portal reports `required_quest_id` and
`allowed_quest_states`. The conversation lists `quest_options`.

Four ordinary characters on an isolated realm used 32 portal spawns
across both factions. An Alliance character also verified the Stormwind
portal before and after turn-in and used Rogers's dialogue after accepting
The Mission. A second character with 29547 in progress stayed put for
both a map-only request and a request for the exact Paw'don landing.

### Cataclysm portals in Stormwind and Orgrimmar

Re-export `travel-portals.json` from the realm's world dump. Near the
portal ring, use the destination for your capital below. Replace
`travel-to` with `travel-route` for a preview. Coordinates also select
the correct gate when both ends are on the same continent.

| Destination | Stormwind (quest) | Orgrimmar (quest) |
| --- | --- | --- |
| Twilight Highlands | `travel-to 0 -4890.07,-6626.74,10.2846` (28716) | `travel-to 0 -4032.79,-6318.53,38.6954` (28717) |
| Uldum | `travel-to 1 -9443.31,-958.365,111.012` (28558) | `travel-to 1 -9443.31,-958.365,111.012` (28557) |
| Mount Hyjal | `travel-to 1 5534.08,-3624.69,1567.04` (25316) | `travel-to 1 5534.08,-3624.69,1567.04` (25316) |
| Deepholm | `travel-to 646 974.921,566.767,-47.5163` (27123) | `travel-to 646 995.808,471.879,-48.1177` (27123) |
| Vashj'ir | `travel-to 0 -6884.06,5963.37,-765.385` (14482) | `travel-to 0 -6561.97,6140.03,-671.06` (25924) |

Each gate requires the quest reward. If the route reports `quest_required`,
read `blocked_leg.required_quest_id` and `quest_status`. For `complete`,
turn the quest in. For example, the Alliance can use
`accept-go 206294 28716` at the Hero's Call Board and `turnin 29611 28716`
at the king. The Horde equivalents are `accept-go 206109 28717` and
`turnin 39605 28717` at the warchief.

The exporter verifies the visibility rule in `object_visibility_state`.
Vashj'ir uses realm-only spells 90244 and 90245, so the exporter checks
`spell_dbc` and `spelleffect_dbc` for a teleport to the database location.

On an isolated 18414 realm, two characters with the rewards preset
walked from the portal rings and confirmed all ten arrivals. Two more
characters accepted the Twilight Highlands quests, saw the gates remain
hidden at `complete`, turned the quests in and used the newly visible
portal. Their other four gates stayed locked.

### Return portals to Stormwind and Orgrimmar

Re-export `travel-portals.json` to include the return gates. The exporter
checks the realm's `spell_dbc` and `spelleffect_dbc` rows for spells
84505 and 84506. The character's faction determines which gate the client
can use. Give the city coordinates to select the exact landing.

| Starting area | Alliance to Stormwind | Horde to Orgrimmar |
| --- | --- | --- |
| Deepholm | 205272 | 205273 |
| Mount Hyjal | 209080 | 209081 |
| Hour of Twilight | — | 209081 |

```text
travel-to 0 -8208.25,429.244,118.11
travel-to 1 2049.2,-4376.8,98.8446
```

On the isolated 18414 realm, ordinary characters started within seven
yards of the gates and confirmed all five arrivals. The Horde gate on
Mount Hyjal gave a `same_map` arrival. The other four gave `cross_map`.
The Hour of Twilight test used heroic difficulty and a group leader with
achievement 6118 preset. Without it, the realm reported
`difficulty_not_available` with argument 2. The achievement requirement
came from the realm diagnostics and was absent from the client packet.

### Shado-Pan Garrison and Shan'ze Dao

Re-export `travel-portals.json` to include portals that make the
player cast another spell. The client checks the two spells against
`SpellEffect.dbc` and looks up the second spell's destination.
`spell_id` is the object's activation spell and `teleport_spell_id` is
the spell that moves the player. The client only clicks the portal.

| Starting point | Command | Activation → teleport |
| --- | --- | --- |
| Shado-Pan Garrison | `travel-to 870 3710.95,5413.29,87.4116` | 122727 → 122726 |
| Shan'ze Dao | `travel-to 870 1882.4,4295.92,147.134` | 122716 → 122717 |

On an isolated realm, an Alliance and a Horde character began about 16
yards from opposite portals. Both walked to the entrance and made the
round trip, confirming all four same-map landings.

### Icecrown Death Gates

From Scourgeholme or the Pit of Fiends, preview the available gate with
`travel-route 571 6383.45,229.092,397.031`. Use `travel-to` with the same
arguments to walk to the gate and take it. Re-export `travel-portals.json`
to load the phase rules. All three gates use spell `57897`.

| Quest progress on the local realm | Available portals |
| --- | --- |
| Turned in `13086`, with `13141` unstarted, in progress or ready to turn in | Jayde (`30852`) |
| Turned in `13141` | Munch (`30850`) and Mograine (`30841`) |

On an isolated realm, two ordinary characters with different prepared
quest histories each started near an invisible gate. Route previews
chose a gate in their own phase. Starting about 19 yards from each
usable gate, the two characters walked up and verified all three
landings. They also repeated the trips from the two hidden gates. The
walk to the active gate and the transfer took 67 and 88 seconds. Two
characters before either stage received `quest_required` and stayed in
place.

### The Sepulcher and Dalaran Crater

Re-export `travel-portals.json` to include the two spell-click portals.
Use these commands in order when starting near Dalar Dawnweaver.

```text
travel-to 0 294.061,377.439,-63.9923
travel-to 0 452.427,1465.43,125.141
```

The local realm applies detection aura `85320` if quest `27476` is
complete or rewarded, or if `27483` is incomplete or complete.
`travel-route` and `travel-to` report `quest_required` for a blocked
portal landing. In `blocked_leg.quest_options`, choose one group and
satisfy all the conditions in it. Other trips skip locked shortcuts.
A visible, clickable portal takes priority. If past rewards are unknown,
the client can approach the portal to check it.

On an isolated realm with prerequisite progress prepared, one Horde
character accepted `27476` and kept it complete without handing it in.
A second had already turned it in and accepted `27483`. They approached
from opposite sides and made round trips. Two characters without either
quest stayed at their starting positions and received the requirements.

### Siege of Orgrimmar

From the docks, use the one-way portal back to the Vault of Y'Shaarj.
Re-export `travel-portals.json` to include the portal. Preview and then
take the route with these commands.

```text
travel-route 1136 740.76,1146.38,356.07
travel-to 1136 740.76,1146.38,356.07
```

On a local realm, an Alliance character in 10-player normal and a Horde
character in 25-player normal started about 20 yards from object
`223664` on different sides. Both walked to spawn `539643` and received
the same-map landing for spell `149407`. The return is usable before
the forward portals open. An uncleared vault can still be dangerous.

To reach the docks from the vault, run `travel-to 1136 1440.35,-5016.03,12.09`.
The two portals (`73536`, spell `148032`) share the event after the Sha
of Pride encounter. The instance script can take 1.5 seconds to show
them. At the entrance, WoWCli allows up to two seconds within your
travel budget. If the portal is still hidden, an explicit trip to the
docks returns `portal_unavailable` with
`unlock_event=sha_of_pride_aftermath`. This identifies the event to
check. The client cannot read its completion state.

In an isolated 10-player normal save prepared with the event complete,
two characters took different spawns (`559525` and `559902`) and both
returned using the dock portal. In a separate 25-player normal save
before the event, the character stayed at the first entrance without
clicking or walking across the room to try the other one.

### Naxxramas return portals and orbs

In a cleared wing, use the landing in the central hub. Each of the four
wing portals and the return orb near Frostwyrm Lair lead there. From the
hub use the second destination for the orb to Frostwyrm Lair.

```text
travel-to 533 3005.74,-3434.27,304.196
travel-to 533 3498.22,-5349.36,144.969
```

For a visible first portal leading directly to the requested landing,
`travel-route` and `travel-to` report `portal_locked` with `blocked_leg`,
`go_flags` and [`interaction_blocks`](gossip.md) if the object is blocked.
The client checks the object again before clicking. In Naxxramas it also
stops with `in_combat` at a wing portal because the realm can clear the
selection lock when the fight starts.

The local realm tests used 10- and 25-player normal instances with prepared
progress. The fixture advanced three wings. Ordinary characters finished
the Four Horsemen fight with reduced boss health. Both runs checked the
combat stop, the military wing return and both directions of the central
orb. The same realm can leave wing portals unselectable after loading
completed saves. Use `nearby 15 kind=go` to check the current flags.

### Capital portals to the Blasted Lands

Stand near a capital portal labelled *Portal to Hellfire Peninsula*.
The first landing is on map 0 in the Blasted Lands. Include its coordinates
when starting on the same continent.

```text
travel-route 0 -11708.4,-3168,-5.07
travel-to 0 -11708.4,-3168,-5.07
```

Re-export the portal bundle to read the minimum level for spells 65728 and
65729 from the realm's `conditions` table. A simple minimum is shown as
`required_level`. If this route is selected for its landing and the character
is below the minimum, both commands return `level_required` with `level` and
`blocked_leg`. Other destinations skip the locked gates. With missing or
compound conditions, the server decides whether to allow the spell.

On the local realm all nine portals rejected direct use at level 57 (cast
failure 184) and teleported at level 58. The same characters then checked
both commands at every entrance. At 57 they stayed in place without a
click. At 58 all three same-map and six cross-map arrivals matched.

### Fixed portals on the same map

Use the destination coordinates, even when the entrance and exit have
the same map ID. The planner checks the walking approach and compares it
with the other routes. Each click still needs the matching spawn to be
visible in the character's phase.

| Start near | Run |
| --- | --- |
| Violet Citadel in Dalaran | `travel-to 571 5848.48,853.706,843.182` |
| The Purple Parlor or Wintergrasp Fortress | `travel-to 571 5819.26,829.774,680.22` |
| Surface Portal in Naz'anak, Icecrown | `travel-to 571 6203.87,2262.17,497.197` |
| Temple of Earth | `travel-to 646 2338.16,143.69,179.19` |
| Therazane's Throne | `travel-to 646 1076.78,537.665,-44.5984` |
| Bloodstone pair `203753` / `203752` | `travel-to 0 -11315.5,-3441.84,7.46792` or `travel-to 0 -11216.2,-3508.11,8.09556` |
| Bloodstone pair `203181` / `203180` | `travel-to 0 -11361.5,-2717,13.23` or `travel-to 0 -11457,-2633.3,3.84` |
| Garrosh'ar Point Gunship Portal `215834` | `travel-to 870 -668.426,-1482.39,130.3` |
| Honeydew Glade Gunship Portal `215766` | `travel-to 870 3139.04,-721.228,325` |

Four ordinary characters on a local realm verified the selected spawns and
server arrivals for all twelve entrances. The Dalaran, Deepholm and
Bloodstone round trips included walking from the landing to the next portal.

### Dalaran teleport crystals

Re-export the portal data and start with Archmage Celindra (`29156`)
at the Violet Gate. If she does not offer quest 12790, complete
*The Magical Kingdom of Dalaran* first. The isolated realm tests
used 12794 for Alliance and 12791 for Horde.

```text
accept 29156 12790
travel-route 571 5731.77,1014.64,174.48
travel-to 571 5731.77,1014.64,174.48
quest-journal 12790
travel-to 571 5807.75,588.063,660.939
quest-journal 12790
turnin 29156 12790
```

The first trip down grants the return flag. Check it with
`quest-journal 12845`. Both ground crystals use the same return
command. The portal leg includes `spawn_id`, `required_quest_id` and
`allowed_quest_states`. If the client knows the requirement is unmet,
`travel-to` stops with `quest_required` and the leg reports
`quest_status`. With no reward history yet, the server decides.

The downward crystal is usable during quest 12790 and after its reward.
If both objectives are complete, turn the quest in before going down
again. The return crystal reads the hidden reward for quest 12845.

Ordinary characters verified the two objective counters, the hidden flag,
quest hand-in, travel after the reward and both return spawns on a local
realm. Two other characters verified the initial locks.

### Nexus Portal in the Oculus

From the entrance on the first ring, run the following commands.

```text
travel-route 578 985.33,1057.04,359.97
travel-to 578 985.33,1057.04,359.97
```

The platform is close in a straight line. The walkable route follows the
ring to the Nexus Portal (`189985`). With navigation data installed,
WoWCli approaches the device, uses it and checks for a new same-map
teleport. Both normal and heroic tests on an isolated realm reached
the scripted landing, about 3.5 yards from spell 49305's database target.

### Halls of Origination transit devices

Re-export `travel-portals.json` to include the two menu devices and four
return devices in Halls of Origination (map 644). Run
`travel-route 644 X,Y,Z` to preview a trip and `travel-to 644 X,Y,Z` to
follow it. Both device types refuse to teleport players in combat.
When the server's combat flag is set at the device, the leg reports
`in_combat`. Retry once `state` shows `in_combat=false`.

| Destination | Required encounter | Coordinates |
| --- | --- | --- |
| Chamber of Prophecy | Temple Guardian Anhuur | `-536.372,193.001,80.238` |
| Tomb of the Earthrager | Earthrager Ptah | `-506.194,-337.028,162.363` |
| Vault of Lights | Anraphet | `-276.288,366.781,75.8439` |

The entrance and Chamber of Prophecy devices share the encounter-dependent
menu. WoWCli matches the live option text and confirms the server's teleport
position. A locked destination reports `gossip_option_unavailable` on the
shortcut leg. The entrance approach can detour around the exit trigger when
the direct mesh path crosses it.

Ordinary accounts verified the progress-dependent menu, both devices, and
all five available routes on an isolated 5.4.8 realm. The normal run used
staged boss states and the heroic run used a prepared save. The heroic
`travel-to` command entered the dungeon, walked to the device around the
exit trigger, and reached the Vault of Lights in about nine seconds.

Four other devices (`204979`) return to the Chamber of Prophecy without
a menu. Use `travel-to 644 -536.462,193.262,80.25` from either end of
the Tomb or Vault. For a trip between wings, give the final coordinates
from the table. The route can use the return device first and then the
Chamber's menu. Keep clear of enemies along the walking segments.

Ordinary characters tested the two directions between the Tomb and Vault
on isolated normal and heroic saves with the first three bosses marked
complete. All four return devices produced the expected same-map landing.
One approach ended in combat and another in death. The two far devices
were verified separately out of combat from 12 and 14 yards away.

### Karazhan shortcut to the Guardian's Library

Re-export `travel-portals.json` to include Berthold's shortcut. In
Karazhan, use the commands below to plan and take the route from the
entrance hall.

```text
travel-route 532 -11164.5,-1909.56,232.009
travel-to 532 -11164.5,-1909.56,232.009
```

Berthold adds the Guardian's Library option after the raid defeats Shade
of Aran. Before then, the leg reports `gossip_option_unavailable`.
When the option is available, WoWCli selects it and verifies the
realm's same-map landing in the library.

On an isolated 5.4.8 realm, an ordinary character entered through the
front portal, confirmed the missing option, defeated Shade of Aran and
used the unlocked shortcut from the entrance hall. The fixture relaxed
the raid group requirement, positioned the character near the boss and
reduced the boss's health.

### Black Temple checkpoint

Re-export `travel-portals.json` for Black Temple (map 564). Use
`travel-route 564 702.22,200.3,125.01` to preview the route and
`travel-to 564 702.22,200.3,125.01` to reach the Ashtongue Deathsworn.

The Spirit of Olum near the entrance offers the destination after High
Warlord Naj'entus and Supremus have both died. A locked shortcut reports
`gossip_option_unavailable` on the leg. The realm confirms an unlocked
trip with a same-map teleport packet.

An ordinary player account used the native raid entrance, checked the menu
before and between boss kills, and walked from the raid entrance to Olum
before taking the shortcut. The isolated realm reduced boss health and
disabled unrelated creatures. Seer Kanai was visible at the confirmed landing.

### Vortex Pinnacle slipstreams

Re-export `travel-portals.json` to include the slipstreams in The Vortex
Pinnacle (map 657). `travel-route 657 X,Y,Z` previews the route and
`travel-to 657 X,Y,Z` follows it.

| Route | Unlock | Arrival coordinates |
| --- | --- | --- |
| Ertan platform slipstream ride | Grand Vizier Ertan | `-906.08,-176.514,665.6` |
| Altairus platform slipstream ride | Altairus | `-1193.67,472.835,634.8` |
| Entrance shortcut after Ertan | Grand Vizier Ertan | `-906.08,-176.51,674.5` |
| Entrance shortcuts after Altairus | Altairus | `-1193.67,472.83,644.86` |

A `vehicle_ride` leg interacts with the stationary slipstream and confirms
arrival after the summoned carrier takes the passenger and sets them down.
A `gossip_hello` shortcut reports the position from the realm's teleport
packet, which places the character above the platform. The first entrance
source can use either teleport position depending on progress, so its plan
lists both possibilities. Routes include an entrance shortcut once its NPC
is visible to the client.

The planner compares walkable connections between the platforms. Each
entrance shortcut uses a walkable position within interaction range of
the floating NPC. The entrance shortcuts spawn when the bosses die in the
active instance. On the tested realm, reloading a saved instance leaves the
entrance summons absent.

Ordinary player accounts verified the boarding gates, both carrier landings,
and both entrance shortcuts on an isolated 5.4.8 realm. The normal-difficulty
check used a regular-player Ertan kill and a GM-triggered Altairus kill to
set up encounter progress. A single heroic `travel-to` command covered both
carriers and the walk between platforms with both bosses already unlocked.

### Shadowfang Keep checkpoints

Re-export `travel-portals.json` to include the Haunted Stable Hand in
Shadowfang Keep (map 33). Use `travel-route 33 X,Y,Z` to preview a route
and `travel-to 33 X,Y,Z` to follow it. Speak to the Stable Hand out of
combat. The menu offers a single checkpoint based on the deepest boss
progress.

| Menu destination | Unlock | Coordinates |
| --- | --- | --- |
| The Courtyard, lower landing | Baron Ashbury | `-224.482,2199.782,79.761` |
| Dining Hall | Baron Silverlaine | `-254.083,2283.067,74.9995` |
| The Courtyard, upper landing | Commander Springvale | `-249.633,2261.914,100.89` |
| Lower Observatory | Lord Walden | `-166.63,2180.783,129.255` |

Both Courtyard menus use the same text and option number. The plan includes
both coordinates in `possible_arrivals`. If the server sends the player to
the other Courtyard landing, `alternate_landing` identifies that leg and the
client plans the remainder from the confirmed position.

On an isolated realm, ordinary characters verified the locked menu and all
four landings using normal and heroic instance saves. A separate test
disabled other creature spawns in map 33 to isolate movement. Both Courtyard
alternates reached the requested coordinates after a single teleport and
about 40 seconds of travel, including the final walk.

### Icecrown Citadel checkpoints

Re-export `travel-portals.json` to include the Scourge Transporters in
Icecrown Citadel (map 631). Use `travel-route 631 X,Y,Z` to preview the
route, then `travel-to 631 X,Y,Z` to use it. The device offers its menu
according to the raid's progress and the pad you are using. WoWCli
matches the current free option by its numeric ID. For example,
`gossip-open 202242 go=1` opens the Light's Hammer device.

| Menu destination | Coordinates |
|---|---|
| Light's Hammer | `-17.0711,2211.47,30.0546` |
| Oratory of the Damned | `-503.62,2211.47,62.8235` |
| Rampart of Skulls | `-615.145,2211.47,199.972` |
| Deathbringer's Rise | `-549.131,2211.29,539.291` |
| Upper Spire | `4199.48,2769.32,351.372` |
| Sindragosa's Lair | `4356.58,2565.75,220.402` |

On the isolated 5.4.8 realm, an ordinary character walked into the raid.
The starting device offered no teleport until the character defeated
Lord Marrowgar. The character then travelled to the Oratory of the
Damned and back to Light's Hammer. After Lady Deathwhisper was defeated,
the character travelled directly to the Rampart of Skulls and to
Deathbringer's Rise, returning to Light's Hammer from each. The menus
omitted the current pad's destination. The fixture allowed solo entry,
positioned the character and reduced the two bosses' health and mana.

### Icecrown Citadel Spire passage

Re-export `travel-portals.json` to include the passage from Deathbringer's
Rise and its return entrance. With a destination on the other side of the
passage, the planner can include the walk-in portal in a same-map route.

```text
travel-to 631 4126.35,2769.23,350.963
travel-to 631 -482.01,2211.44,541.2
```

The entrance opens after Deathbringer Saurfang is defeated. If the realm
sends the character back to Deathbringer's Rise, `travel_result` reports
`destination_locked` with the confirmed return position and ends the route.

On the isolated 5.4.8 realm, an ordinary character confirmed the locked
return before the fight, started Saurfang's encounter through both of
Muradin's menus, defeated Saurfang and walked through the passage in both
directions. The logout save matched the return position. The fixture
allowed solo entry, set Muradin's phase, positioned the character for
the test and reduced the three bosses' health and mana.

### The Frozen Throne

Inside Icecrown Citadel, use the center pad in the Upper Spire. Re-export
`travel-portals.json` to pick up its trigger and spell script. The normal
player route walks onto the pad and checks the new same-map arrival.

```text
travel-route 631 throne
travel-to 631 throne
```

The pad unlocks after Professor Putricide, Blood-Queen Lana'thel and
Sindragosa. When the nearby pad (202223) still shows state 1, both
commands report `destination_locked` and list the three requirements.
That list describes the rule. It does not identify which bosses remain.
The transfer also requires being out of combat and no active Lich King
fight. A missing local export gives `portal_data_unavailable`.

On an isolated 18414 realm, two ordinary characters started 14 yards from
the pad in separate raid instances. One saw the lock and stayed in place.
The other instance had the three boss states preset and the approach
trigger activated. In both instances the pad flags were 49. The active
pad showed state 0. Trigger 5718 cast 70860 and the character arrived at
`529.302,-2124.49,840.857`, the spell script's landing. The static trigger
row alone would have placed the destination at Z 1050.

## Leaving the Wandering Isle

After completing New Allies (29800), accept A New Fate (31450) and bring your
neutral Pandaren close to the Spirit of Master Shang Xi. Then choose a faction
explicitly.

```text
faction-select alliance
faction-select horde
```

Run one of those commands. The alias `select-faction horde|alliance` makes
the same permanent choice. WoWCli opens the visible NPC's menu if needed,
selects the option that opens the faction prompt, and waits for the realm
to send the prompt before submitting your choice. It reports
`faction_selection_result` with the observed race, map, and arrival. Once the
realm confirms the choice, the character cannot use this command to switch
factions.

Already-aligned Pandaren still on the island can use `travel-to 0` for
Stormwind or `travel-to 1` for Orgrimmar, according to their faction.
Re-export `travel-portals.json` to include these routes. The exporter finds
Shang Xi's script binding and island spawns in the world dump. WoWCli
matches the exact native dialogue text and uses the option ID sent for
that interaction. A preview exposes the choice text and required race.

On an isolated 5.4.8 realm, two ordinary neutral Pandaren with the preceding
quest state chose different factions and arrived in Stormwind and Durotar. A
third character without A New Fate was refused before submitting a choice.
The same aligned characters were placed back on the island to verify both
scripted dialogue destinations separately. Both race selections were saved
after normal logout.

## Walk on water

Use `movement-effects` to check for `water_walking`. With an active effect
such as Water Walking (546), start on foot at a bank or on the surface.
Choose a point across the water on the same map. Supply X and Y only.

```text
water-walk X,Y preview=1
water-walk X,Y timeout=30
```

`water_walk_result` reports the planned endpoint, distance and speed.
Preview checks the straight line without sending movement. The route
uses water levels from `maps`, checks dry ground against the navigation
mesh and tests model collisions along the way. Use waypoints to turn.
A submerged character should [swim](#open-water-movement) to the surface
first. For a dry route, use `goto-path`.

`moved` means the client sent the route. Check `position` and
`moved_yards` after an interruption. If the effect disappears mid-route,
the client stops and reports `water_walking_lost`. Check `environment`
and swim if necessary.

### Cross an Elwynn lake

On an isolated realm the character started at `-9466,-159,59.293` on
map 0. Without the aura, preview succeeded and a real attempt stayed
put. After casting 546, `water-walk -9466,-83 timeout=25` covered 76
yards. A second player observed Z 57.631 near the middle, then Z 58.222
on the bank. Removing the effect during the return stopped movement
after 29.106 yards. Recasting 546 allowed the character to retrace those
29.106 yards to the bank.

## Open-water movement

Check [breath and fatigue](travel/environment.md) with `environment` during a dive.
Use `swim-to X,Y,Z [timeout=SECONDS]` when the character and destination
are both submerged. The client checks the direct segment against
`data/maps/` terrain and water levels and the static models in
`data/vmaps/`. Use separate waypoints to go around obstacles.

Each step uses the swim speed reported by the server, including changes
from effects such as Aquatic Form. Use `state` to read
`swim_speed_yards_per_second` and `swim_result` to read the outcome, the
requested coordinates and the resulting client position.

On an isolated 5.4.8 realm, ordinary characters swam to server-confirmed
points in Vashj'ir and off the Stormwind coast. The dive and diagonal ascent
used swim speeds reported by the realm. Testing covered the base speed
(4.72 yards per second), Aquatic Form (7.08) and Sea Legs (10.34). The
above-water destination returned `submerged_path_unavailable` while
the character stayed at the starting point.

## Scheduled transport data

Export the scheduled transports from world data for the same realm.

```powershell
python -m wowcli data travel-transports "C:\path\world-database.zip" --output data/travel-transports.json
```

Use the exported file with `dbc/TaxiPathNode.dbc` for ship routes and
`dbc/TransportAnimation.dbc` for the Deeprun Tram and local elevators
in the active data directory.
`transports` lists routes with stops on the current map. Give a transport entry
to inspect a specific route, for example `transports 20808` for Ratchet and
Booty Bay. The structured `transport_state` output includes the route period,
stop coordinates and dwell times.

The tested 18414 ship export yielded 25 routes with stops and three
[continuous patrols](#ships-without-scheduled-stops). Local tram and
elevator routes use separate animation data.

When the realm sends the matching transport, the observation includes its
reported position and route progress. Countdown fields estimate arrival and
departure from that sample. For the tram, this position is its animation
origin and the sampled progress identifies the stop. Until the object is
observed, the command shows the schedule with `observation.status=unobserved`.

## Taking a scheduled transport

Use the same transport bundle and ground navigation data as above.

| From | To | Command |
|---|---|---|
| Ratchet | Booty Bay | `transport-take 20808 0` |
| Booty Bay | Ratchet | `transport-take 20808 1` |
| Orgrimmar | Undercity | `transport-take 164871 0` |
| Undercity | Orgrimmar | `transport-take 164871 1` |
| Grom'Gol Base Camp | Orgrimmar | `transport-take 175080 1` |
| Orgrimmar | Grom'Gol Base Camp | `transport-take 175080 0` |
| Grom'Gol Base Camp | Undercity | `transport-take 176495 dock=19` |
| Undercity | Grom'Gol Base Camp | `transport-take 176495 dock=3` |
| Stormwind Harbor | Valiance Keep | `transport-take 190536 571` |
| Valiance Keep | Stormwind Harbor | `transport-take 190536 0` |
| Stormwind Harbor | Rut'theran Village | `transport-take 176310 1` |
| Rut'theran Village | Stormwind Harbor | `transport-take 176310 0` |
| Azuremyst Isle | Rut'theran Village | `transport-take 181646 1` |
| Rut'theran Village | Azuremyst Isle | `transport-take 181646 530` |
| Orgrimmar | Warsong Hold | `transport-take 186238 571` |
| Warsong Hold | Orgrimmar | `transport-take 186238 1` |
| Undercity | Vengeance Landing | `transport-take 181689 571` |
| Vengeance Landing | Undercity | `transport-take 181689 0` |
| Menethil Harbor | Valgarde | `transport-take 181688 571` |
| Valgarde | Menethil Harbor | `transport-take 181688 0` |
| Menethil Harbor | Theramore Isle | `transport-take 176231 1` |
| Theramore Isle | Menethil Harbor | `transport-take 176231 0` |
| Orgrimmar | Thunder Bluff | `transport-take 190549 dock=4` |
| Thunder Bluff | Orgrimmar | `transport-take 190549 dock=27` |
| Moa'ki Harbor | Unu'pe | `transport-take 187568 dock=18` |
| Unu'pe | Moa'ki Harbor | `transport-take 187568 dock=4` |
| Moa'ki Harbor | Kamagua | `transport-take 188511 dock=24` |
| Kamagua | Moa'ki Harbor | `transport-take 188511 dock=4` |
| Stormwind tram station | Ironforge tram station | `transport-take 218204 dock=0` |
| Ironforge tram station | Stormwind tram station | `transport-take 218204 dock=1` |

Use `dock=NODE` when the route has multiple stops on the same map.
`transports ENTRY` lists the node numbers. A map ID that matches several
stops returns `ambiguous_destination_dock` and their node numbers.
For a same-map sailing, the ride waits for the destination's dock window.
The `at_destination_dock` progress event includes the destination node.

Elune's Blessing is entry 181646. Its realm label is
`Azuremyst and Auberdine`. In the 18414 data, it stops at the Azuremyst
Isle dock (node 6) and the Rut'theran Village dock (node 17).

To travel between Unu'pe and Kamagua, pass the destination coordinates to
`travel-to 571 X,Y,Z`. The coastal route can include both turtle ferries.
At Moa'ki Harbor, the client walks from the first ferry's pier to the other
pier and waits for its next sailing. In the matching world data, the
route named `Unu'pe Turtle Boat` is entry 188511, with node 4 at
Moa'ki Harbor and node 24 at Kamagua.

The command waits for any active movement restriction to clear, walks to the
pier, waits for the transport to dock and walks across the gangway. It follows the server's passenger state during the map
change and continues to the pier at the destination. The default allows at
least 600 seconds. A long route gets enough time for one full cycle, the
direction's sailing time, and a boarding allowance. Northspear from Menethil
Harbor to Valgarde gets 686 seconds by default. Set `timeout=SECONDS` to impose
a hard limit. Follow `transport_ride_progress` for boarding and map changes
and `transport_ride_result` for the effective `timeout_seconds` and position.

The transports listed above have built-in gangway paths at both stops. `travel-route` can include those routes when the transport bundle is
available. The `legs` array describes each planned crossing. A transport leg
includes the entry, both dock nodes, an estimated duration and
`schedule_budget_seconds`. `travel-route` reports the planned default in
`timeout_seconds`. `travel-to` reserves time for scheduled crossings and
connecting movement, then continues on foot after disembarkation. Its
`timeout_seconds` can grow if it replans through another transport. An
explicit `timeout=SECONDS` remains fixed. `transports` lists additional
routes and schedules.

### Westguard Keep and the Stolen Zeppelin

At the tower in Howling Fjord near `1402.7,-3103.07,166.01`, use
`transports 186371` to check the schedule. The two stops share a platform.
Node 1 faces out for departure and node 24 is the return stop.

| Goal | Command |
| --- | --- |
| Walk aboard and return control to the player | `transport-take 186371 board` |
| Check the character's position in flight | `state` |
| Wait for the return stop and walk ashore | `transport-take 186371 dock=24` |

The last command from shore rides the whole circuit. You can also use
`transport-take 186371 571`. A full circuit can include a wait for the next
departure and about six minutes in the air. The command budgets 877 seconds
from the pier. The ground planner omits this loop.

Two ordinary Alliance characters accepted Break the Blockade (11153)
on the isolated realm. One stayed in the command throughout the trip.
The other used `board`, checked the journal and position in flight, then
resumed the ride. The position in `state` is an estimate from the ship's
progress and the player's deck offset. Six in-flight comparisons with
realm coordinates were within 1.2 yards at the sampling midpoints.
Both players got off at the tower and walked back to Harrowmeiser.
Boarding by itself does not complete the quest.

### Finding targets while on deck

On a ship with a known track, `nearby` measures distance from the same
moving position used by `state`. Check `position_source=transport_estimate`
and the top-level `position` for the origin used to filter and sort that
batch. The ship and its visible passengers use the same sample. A passenger
row also reports `transport_guid` and `deck_position`. The ground coordinates
of stationary targets stay unchanged.

For example, use `nearby 128 kind=unit` in flight or `nearby 7 kind=player`
to check who is on deck. After disembarking, ordinary ground distances
resume. A second Westguard trip verified both quest target types across
three samples, the other passenger at the same deck offset, and ground distances
after both characters walked off. One character used two observed target
positions. The quest log advanced to 2/25 and 1/10.

### Flying to the Icecrown airships

These ships patrol Northrend without a ground dock. Start in open air on
map 571 with Cold Weather Flying and a known flying mount. The client
needs the transport and taxi path data, terrain tiles and collision models.
`transports ENTRY` shows the required faction and the NPC on each ship.

| Step | Alliance · The Skybreaker | Horde · Orgrim's Hammer |
| --- | --- | --- |
| Check the ship | `transports 192242` | `transports 192241` |
| Summon an example mount | `mount 32235` | `mount 32243` |
| Fly aboard and walk to the NPC | `transport-take 192242 npc=30344` | `transport-take 192241 npc=30824` |
| Hand in the introductory quest if active | `turnin 30344 13225` | `turnin 30824 13224` |
| Return to open deck and fly off | `transport-take 192242 depart` | `transport-take 192241 depart` |

Check `fly-state` for flight permission before boarding. From the tents
at Crusaders' Pinnacle, use `goto-path 6408,455,511.374` to walk outside.
The flight follows the moving landing point during descent. An `arrived`
result requires a live NPC within three yards on the same deck. You can
repeat the command after logging back in. Check `quest-journal QUEST_ID`
for the separate reward confirmation.

If the cabin removed your mount, `depart` walks outside and returns
`not_mounted`. Summon the mount there and repeat `depart`. The `airborne`
result leaves you flying at altitude 950. A movement interruption stops
the command. Check `state` and `fly-state` before retrying.

On an isolated 5.4.8 realm, two ordinary characters trained riding, learned
the mounts and flew from the pinnacle. The fixture supplied training money
and prerequisite quest flags. Both characters logged back in on deck,
departed, boarded again and received the rewards from Justin Bartlett and
Korm Blackscar. A three-second departure budget kept both riders aboard.

### Visiting Captain Ellis on the Sister Mercy

A small island in Howling Fjord has a gangway called Stairway to Mercy.
From the island, use the following commands to check the sailing, walk
aboard and find Captain Ellis on the upper deck. The route uses the
world transport export, ground navigation and both collision models
in `vmaps/`. Allow up to a full sailing for the next stop.

```text
transports 187038
transport-take 187038 npc=24910
quest-list 24910
```

Node 10 includes `boarding_position` and `onboard_npcs`. The ship stays
for 60 seconds. WoWCli waits for another stop if the remaining time is
too short to reach the captain. An `arrived` result includes the ship
GUID, the captain's GUID and your deck position. A second Captain Ellis
stands on the island. The client checks passenger offsets on the same
ship so quest interactions stay with the captain you walked to.

If *The Lost Shield of the Aesirites* is ready to turn in, inspect the
offer and claim the reward before returning to the island.

```text
quest-offer 24910 11519
quest-claim 11519
transport-take 187038 dock=10
```

While the ship moves, `state` and `transport_ride_result` report a world
`position` with `position_source=transport_estimate`. The client combines
your fixed `deck_position` with the last observed sailing time and the
route in the extracted client data. Use `transports 187038` to compare
`observation.sample_position` and `observation.estimated_position`.

The return starts at the captain's station. Leave the ship from there
while docked, or wait there for the next island stop. The other stops
are at sea. Use `transport-take` for this visit.

On an isolated 5.4.8 realm, four ordinary characters boarded from
the island with quest 11519 ready to turn in. Two claimed their reward
while docked and two after departure. Each received 9,000 copper and
saw *Mutiny on the Mercy* (11527). The two at sea logged out, rejoined
on the same deck and rode back to the island. An observer sampled their
positions 14 times, including after login. Each server position was within
0.73 yards of the segment joining the two surrounding client estimates.
All four logged out on the pier with no transport attached. The test used
prepared quest progress and disabled creature aggro.

### Deeprun Tram

Re-export `travel-transports.json` and include `TransportAnimation.dbc`
in the active client data to use the Deeprun Tram. Inside map 369,
`transports` lists the middle car on each track, 218204 and 218205,
with named stations and estimated arrival times. `dock=0` is Ironforge
and `dock=1` is Stormwind for both cars.

`travel-to 369 X,Y,Z` can plan the tram ride between the two platforms
and walk to coordinates on arrival. From either city, `travel-to 369`
selects a nearby tram entrance. Inside the tram map, `travel-to 0`
selects the city exit nearest the character.

### Undercity elevators

Re-export `travel-transports.json` to include the three Undercity elevators
(20649, 20652 and 20655). Each floor's boarding and exit times come from
the overlap of the stopped platform and the fully open door.

Use `transports 20655` to see its floors and current arrival estimates.
With a destination on the other level, `travel-to 0 X,Y,Z` can route
through the elevator. To choose a specific elevator, use
`transport-take ENTRY dock=0` for Undercity or `dock=1` for the Ruins of
Lordaeron.

### Orgrimmar elevators

Re-export `travel-transports.json` to include the Orgrimmar elevators
(206608, 206609 and 206610). Give an elevator entry to `transports` for
its next stop and departure estimates.

From the lower city, `transport-take 206609 dock=1` rides the elevator to
the upper level. For the return trip, select `dock=0` on the same elevator.
For destinations on the other level near an elevator, `travel-to 1 X,Y,Z`
compares the walkable path and the elevator route. It continues walking to
the destination after disembarking.

### Thunder Bluff elevators

Re-export `travel-transports.json` to include the four Thunder Bluff
elevators (4170, 4171, 47296 and 47297). For each elevator, `dock=0`
is the Mulgore landing and `dock=1` is Thunder Bluff.

Use `transports 4170` for the current stop estimates,
`transport-take 4170 dock=1` to go up or `transport-take 4170 dock=0`
to go down. From a nearby point, `travel-to 1 X,Y,Z` can route through an
elevator and continue walking after getting off.

### Vashj'ir quest voyages

Complete a Vashj'ir introductory quest first, such as Hero's Call:
Vashj'ir! (27724) for Alliance or Warchief's Command: Vashj'ir! (27718)
for Horde. Then accept Call of Duty from Recruiter Burns in Stormwind
Harbor (14482) or Commander Thorak near Bladefist Bay (25924).

| Faction | Command |
|---|---|
| Alliance | `transport-take 197195 quest=14482` |
| Horde | `transport-take 203466 quest=25924` |

The command walks to the pier, boards during the ship's stop and waits
for the realm's rescue scene. A successful `transport_ride_result`
reports both `status=arrived` and the quest status beside Erunak.
The command leaves the quest ready to turn in.

### Ships without scheduled stops

Use `transports` to list patrols on the current map. To look up one ship
from any map, pass its entry.

| Command | Patrol | Map | Period |
| --- | --- | --- | --- |
| `transports 204018` | Alliance gunship in Deepholm | 646 | 177.974 s |
| `transports 207227` | Krazzworks attack zeppelin | 0 | 72.376 s |
| `transports 203730` | Horde submarine at the Abyssal Maw | 0 | 106.769 s |

These routes have `continuous=true` and an empty `docks` list. They provide
no scheduled links for `travel-route`. A request to wait for a dock returns
`no_scheduled_docks` immediately. When `observation.status` is `observed`,
compare `sample_position` at `sample_progress_ms` with the current
`estimated_position` and `estimated_heading`. Without an observation the
client still lists the route and period and omits the moving position.

In an isolated 18414 realm, two ordinary characters entered the two maps
three times. At each of the nine server progress samples the reconstructed
position was within 0.01 yards of the reported ship origin. Estimates between
samples also depend on network delay and the realm clock.

### Flying to Stormcaller Mylra in Deepholm

Both factions can visit Mylra on the Alliance gunship (204018). The ship
does not stop. On map 646, use `transports 204018` to check the current
observation, boarding method and supported NPCs. Use a known flying mount.
The client checks the extracted terrain, static models and the gunship's
moving deck. Allow time to climb from the Temple of Earth.

```text
accept 43065 26247
goto-path 901,496,-50.143
mount 32235
fly-state
transport-take 204018 npc=42684
nearby 4 kind=unit entry=42684
turnin 42684 26247
quest-journal 26247
transport-take 204018 depart
```

The mount in the example is an Alliance gryphon. A Horde rider can use
`mount 32243` if learned. Check for `flight_authorized` outside the temple.
Use `transport-take 204018 board` to stop on the open deck before walking
to the NPC. The two Icecrown ships also accept `board`. The NPC command
requires a living passenger on this ship within three yards. A stationary
copy of Mylra on map 646 cannot satisfy that check. If dismounted, summon
the mount on the open deck before departure. An `airborne` result leaves
the rider flying at altitude 565.

An Alliance and a Horde character on an isolated 18414 realm each accepted
Diplomacy First after the fixture provided the prerequisite quest records.
Both walked outside, flew aboard, reached Mylra at 2.24 yards, received the
reward and accepted The Admiral's Cabin. Dismounted attempts and a three-second
flight budget kept both riders on the ground.
After logging back in on the moving ship both riders could reach Mylra
again. A one-second timeout stopped the return walk on deck. With three
seconds left for takeoff the riders stayed aboard. Both then flew off
using the default budget.

### Entering the admiral's cabin

On the same gunship, use the destination NPC to choose the landing. Mylra
is on the roof. First Mate Moody is inside the cabin. Both are moving
passengers. After turning in Diplomacy First, try this sequence.

```text
accept 42684 26249
transport-take 204018 npc=43082
nearby 4 kind=unit entry=43082
turnin 43082 26249
quest-journal 26249
```

The command flies from the roof to the open main deck, follows the central
ramp and turns inside the cabin. It also works if you are already flying.
The game can remove your mount indoors. To return to the roof, run
`transport-take 204018 npc=42684`. If the result is `not_mounted`, the
character has walked outside. Summon your flying mount there and repeat
the command. Use `depart` for open air instead.

At the start of each circuit, the realm can reposition everyone on board.
During a deck walk, `patrol_resumed` confirms that the correction matched
this ship, map and expected passenger position at the start of the lap.
Unrelated corrections still interrupt movement.

In an isolated 18414 realm an Alliance and a Horde rider reached Moody
within 2.2 yards, turned in The Admiral's Cabin and accepted Without a
Captain or Crew. Both logged back in below deck and walked out while
the gunship completed a circuit. Both remounted outside, visited Mylra
and returned to Moody.

### Finding cargo on a moving ship

On the Deepholm gunship, try `nearby 85 kind=go entry=204279` for a
Spool of Rope and `nearby 85 kind=go entry=204280` for bottles of whiskey.
A shipboard object with a matching `transport_guid` uses the same ship
pose as the player. Use `deck_position` for the ship-relative coordinates.
The `position` marked `transport_estimate` follows the ship through turns.

The client's create-block reader retains the offsets from
`UPDATEFLAG_GO_TRANSPORT_POSITION` separately from the initial world
position. On an isolated 18414 realm, two riders standing by First Mate
Moody saw one rope and three bottles. Across four samples per rider,
each object moved 76–80 yards in the world while its distance to each
rider stayed constant. The rope remained 29.85 yards away.

### Collecting supplies on the gunship

After The Admiral's Cabin, speak to Moody and collect both supplies for
Without a Captain or Crew. Skip `accept` if the quest is already in your log.

```text
accept 43082 26427
nearby 85 kind=go entry=204279
use-go 204279 loot=1 quest=26427
goto-go 204280
use-go 204280 loot=1 quest=26427
quest-journal 26427
turnin 43082 26427
```

`goto-go` lets you inspect the approach. You can also use `use-go`
directly. On a supported airship, the client checks the walk across
the deck, including any turns around the cabin, before it starts moving.
It checks the target again on arrival. For `different_deck`, change
decks first with `transport-take`. For `onboard_target_unavailable`,
check `nearby` again. Another player may have taken the last spawn.

On an isolated 18414 realm the Alliance rider took the rope first and
the Horde rider took the whiskey first. The single rope disappeared
for both and the second rider collected it after it respawned.
Both journals showed 1/1 for items 58798 and 58806. Both riders walked
back to Moody, received a quest reward and saw both supplies leave
their bags.

### Speaking to a quest giver in midair

If the NPC is in sight and in range, stay on your flying mount. The
client checks the full three-dimensional distance. For example, a Horde
rider with Reprisal ready for turn-in can approach Patch in the Twilight
Highlands. Start airborne near Patch with a clear approach.

```text
fly-to -4933,-6792,42.2
nearby 4 kind=unit entry=49378
talk 49378
quest-offer 49378 28590
turnin 49378 28590
quest-list 49378
accept 49378 28591
fly-state
```

`goto-npc` and `gossip-open` also work in range. None of these commands
flies to a distant NPC. For `out-of-range`, check the distance, then
use `fly-to` to approach or `fly-land` to resume walking. The realm
still decides whether it accepts the interaction.

On an isolated 18414 realm a rider directly below Patch at a distance of
20.90 yards stayed in place with Reprisal ready to turn in. At 1.17 yards
the rider received the reward and accepted Off The Wall while still
airborne. A subsequent `fly-land` confirmed the landing.

### The Spear of Durotar

The Horde air fleet leaves Southern Rocketway Terminus in Azshara.
Check `transports 203626` at the tower near Friz Groundspin (50367).
The ship takes about nine minutes per circuit. It has a pier at stop 15.
At node 119, `Transport::Update` sends the ship back to Kalimdor on
arrival. The 50-second delay belongs to the return trip. There is no pier
in the Twilight Highlands.

| Goal | Command |
| --- | --- |
| Walk to the tower's edge, wait for the ship and board | `transport-take 203626 board` |
| Ride to the approach over the Highlands, boarding first if necessary | `transport-take 203626 0` |
| Leave through the open side on a flying mount | `transport-take 203626 depart` |
| Stay aboard until the tower and walk ashore | `transport-take 203626 1` or `transport-take 203626 dock=15` |

On `approaching_highlands`, check `exit_in_seconds`. You normally have
about 75 seconds to summon a known flying mount (e.g. `mount 32243`),
check `fly-state` and issue `depart`. The command waits until 15 seconds
before the return, then checks the moving hull and flight path. With less
than eight seconds left it reports `departure_window_missed`. If you miss
the window or cannot fly, take the return trip.

After `airborne`, plan a landing with `fly-route -3975,-6518` and use
`fly-travel -3975,-6518` to reach Dragonmaw Port. Ground routes exclude
this crossing because it ends in midair. Check `quest-journal 26388`
separately for Twilight Skies credit.

On the local 18414 realm one rider flew out, landed in the port and
continued on foot. A second rider stayed aboard to Azshara and walked
back to Friz. Both still had 0/1 for Accompany the Air Fleet (42977).

### Twilight Highlands airships

Two airships link Dragonmaw Port and Krazzworks on map 0. Both stop
at each port. Use `transports 206329` or `transports 206328` to see
the stop names and current estimates.

| Ship entry | To Dragonmaw Port | To Krazzworks |
|---|---|---|
| 206329 | `transport-take 206329 dock=2` | `transport-take 206329 dock=13` |
| 206328 | `transport-take 206328 dock=8` | `transport-take 206328 dock=2` |

Each stop lasts 15 seconds. The command uses the side of the ship that
faces the pier and walks around the cabin to a shared place on deck.
From near either dock, `travel-to 0 X,Y,Z` compares the available airships
using their observed schedules and the time needed to board. The command
continues on foot to the destination after disembarking.

### Alliance submarine to Leviathan Cave

Use `transports 203620` to see the submarine's schedule. To travel
to Leviathan Cave, start in the water near `-7211.63,3904.95,-4.26`
and run `transport-take 203620 dock=17`. The client swims to the
gangway, rides the submarine, and walks off onto the cave floor.

For the return trip, start near the cave pier at
`-6903.89,6014.27,-769.48` and use `transport-take 203620 dock=2`.
The command leaves the character in the water by the surface stop.
Use the extracted terrain and collision data described in
[Open-water movement](#open-water-movement).

### Horde submarine to Tenebrous Cavern

Use `transports 203621` to see the named stations and the time left
until each stop. The transport row still has "Leviathan Cave" in its
original `ship_name`. Taxi path 2209 actually reaches Tenebrous Cavern.
Use a dock number because both ends are on map 0.

| Start | Command | Where you finish |
| --- | --- | --- |
| By the boarding plank on the Stygian Bounty, near `-6902.82,4264.67,5.06` | `transport-take 203621 dock=23` | On the cavern floor near `-6565.79,6090.25,-676.46` |
| On the cavern pier, near `-6565.79,6090.25,-676.46` | `transport-take 203621 dock=2` | In the water near `-6949.46,4225.30,-3.87` |

The two named stops include `boarding_position` and `exit_position`.
Use these to plan your approach and onward movement. The `anchor`
is the submarine's origin. Pauses at nodes 1 and 20 have no boarding
points.

Start on foot, with normal running speed and the extracted terrain
and collision data available. At the surface WoWCli walks across
the visible ship and plank, boards the submarine and walks up its
ramp. After docking it jumps across the dry gap and walks onto the
cavern pier. In the other direction it jumps onto the lower fin,
rides back and swims clear of the hull. The jumps use the modeled
floors and check clearance over the whole arc.

`waiting_at_pier`, `on_deck` and `at_destination_dock` are progress
events. Wait for `transport_ride_result` with `status=arrived`.
If the session ends while riding, log back in and repeat the same
command on the same deck. A different deck reports
`boarding_position_unconfirmed`. A speed reduction or an obstructed
jump reports `running_speed_required` or `jump_clearance_unconfirmed`.
This crossing is available through `transport-take` and stays out of
automatic overland routes.

## Gilneas gunship

Accept **Endgame** (`26706`) from Lorna Crowley at Keel Harbor. With a
hippogryph (`43747`) in view, run `quest-ride 26706`. Keep the extracted
collision models available so the client can check the upper deck before
boarding. The water below the ship is the wrong surface for this landing.

The command approaches the nearest hippogryph and asks to board. If the
boarding window is closed, `quest_ride_progress` reports
`waiting_for_signal`. The client waits for Tobias Mistmantle's departure
call before trying again. The default timeout of 170 seconds covers the
wait and the flight. A timeout ends observation and leaves any ride in
progress under the realm's control.

`boarded` confirms the seat on vehicle `43751`. After a fresh ejection
teleport, the client follows the short fall to the deck. Check
`quest_ride_result` for `arrived` and the separate quest status. The
landing leaves the rest of the boarding encounter to the player.

On an isolated 5.4.8 realm, three Worgen with the prerequisite quest
rewarded accepted Endgame at the harbor. Two waited for the call and one
boarded immediately. All three landed at Z 178.554, confirmed by the
server. The two ropes (`204428`) are a separate step. On the tested realm both
still showed `not_selectable` after Lorna's call to descend.

### Walking to the ropes

Run `nearby 40 kind=go entry=204428` on the upper deck. Use
`goto-go 204428 range=1.2` to approach the closest rope or `goto-path`
with the position of the other rope. Both commands follow the ship's
collision surface. Missing floor support and attempts to walk directly
to the lower level return `deck_unreachable`.

Check `interaction_blocks` before using a rope. A `not_selectable`
object stops `use-go` before any interaction or opening cast. `collect`
skips those objects when choosing a target. On the isolated realm two
characters started at the previous landing point and walked to within
one yard of their respective ropes. Neither could descend. Both retained
their server positions after the rejected commands.

## The Maelstrom to Deepholm

At the Maelstrom, accept quest `27123` (**Deepholm, Realm of Earth**)
from Thrall. When it is ready to turn in, run `quest-ride 27123` with
Aronus in view. The client walks into range and uses the normal NPC
interaction. The realm takes the character through the Maelstrom
and switches to a second wyvern in Deepholm.

Watch `quest_ride_progress` for boarding and the second ride.
`quest_ride_result` reports `arrived` once the character has left the
second vehicle near the Temple of Earth. The flight leaves the quest
ready to hand in. The default timeout is 170 seconds. The timeout
limits how long the CLI waits for server confirmation.

## The Isle of Thunder

Accept **The Storm Gathers** at the Shado-Pan Garrison in Townlong Steppes.
Horde characters run `quest-ride 32680` near Scout Captain Elsia. Alliance
characters run `quest-ride 32681` near Vereesa Windrunner. The command
approaches the NPC and selects the departure option once it appears in the
realm's dialogue menu.

The realm flies each character to the island and uses a second vehicle to
reach the faction's landing site. `quest_ride_progress` reports both rides,
and `quest_ride_result` reports the landing and the current quest status.

### Return visits to the Isle of Thunder

Turn in **The Storm Gathers** on the island to see the portal back at
the Shado-Pan Garrison. Re-export `travel-portals.json` to use these
portals. At the garrison, a map-only request lets the realm choose the
landing for your current story progress.

```text
travel-route 1064
travel-to 1064
```

| Faction | Garrison portal | Quest controlling the landing | Ship | Base |
| --- | --- | --- | --- | --- |
| Alliance | 218463 | The Assault on Shaol'mara (32644) | 5672.19,6215.18,12.967 | 6122.92,4981.45,36.893 |
| Horde | 218462 | The Assault on Zeb'tula (32212) | 6707.11,6487.88,4.7136 | 7253.94,6279.22,19.381 |

The normal arrival is aboard ship until the assault objective is complete.
Both `travel-route` and `fly-route` report `landing` (`ship` or `base`),
`landing_quest_id`, and `expected_arrival` on the portal leg.
`travel-to` clicks the object and checks the server's landing.
If the trip reports `quest_required`, check `blocked_leg.required_quest_id`
and `blocked_leg.allowed_quest_states`.

From either established base, or the Alliance ship before the assault,
use `travel-to 870` to return to the garrison. The Horde base portal
requires the assault to be complete. It cannot be used from the ship.

Keep `vmaps/` available for walking on the Seabolt and the Crimson
Treader. On this part of the island the ordinary movement mesh follows
the water below the ships. The client checks floor support and clearance
against the visible ship model, including the Seabolt's stairs to the
garrison portal on the upper deck.

Two pairs of ordinary characters accepted the introductory quests and
took their first flights on an isolated realm. One pair verified that
the garrison portals were unavailable before turn-in. The second pair
used saved assault rewards in the test database to verify the later
landings and return trips. The assault scenarios were not played through.

At an established base, click the Assignment Map to [choose the day's
PvE or PvP route](quest-discovery.md#choose-an-isle-of-thunder-assignment).

### From the ships to the shore

Before completing the faction assault, supply the landing coordinates to
go straight from the Shado-Pan Garrison to shore. The first leg crosses
maps to the ship. The character walks on deck to a teleporter and takes
a second leg within map 1064. The same commands also work on board.

| Faction | Destination | Command |
| --- | --- | --- |
| Alliance | Za'Tual | `travel-to 1064 5839.8,6348.69,1.7397` |
| Horde | Court of Bones | `travel-to 1064 6691.65,6286.9,1.5266` |

Use `travel-route` with the same arguments to inspect the legs. Both
trips from the garrison were tested on an isolated realm, including
the two alternative Horde devices on deck. These ship-to-shore links are
one-way. After the assault, the planner skips the old ship
and starts the walk from the faction base. The shore devices for
returning to the ships were invisible in both story phases.

## Live check

Two ordinary players accepted The Storm Gathers at their faction's NPC
on the isolated 5.4.8 realm, with the preceding quest seeded as rewarded.
The Alliance paladin used Divine Shield to board while a nearby Shan'ze
Invader was attacking. Both players received a new vehicle after the
map transfer, reached their faction's landing site, and retained the
realm's completed quest status. The logout saves confirmed both
landing positions with no active transport.

An ordinary character on the isolated 5.4.8 realm accepted quest 27123
from Thrall at the Maelstrom. The fixture started the character on the
platform with the prerequisite already rewarded. `quest-ride 27123`
walked to Aronus and observed different vehicle GUIDs on maps 730 and
646. The character dismounted at the Temple of Earth with the quest ready
to hand in. The logout save confirmed the landing position and no active
transport. A separate character without the quest stayed on the platform.

Four ordinary Horde characters tested both directions of submarine
203621 on an isolated build 18414 realm. The fixture placed riders near
the boarding plank or on the cavern floor. A separate observer confirmed
the deck positions and both exits. One passenger logged back in mid-trip
and continued to the cave. All three riders checked after disembarking
logged back in at the expected locations with no transport attachment.
The last run started farther from the plank and inside the cavern.
After the crossing, the riders continued on foot and by swimming.

Two ordinary Alliance characters sailed in opposite directions on the
isolated 5.4.8 realm. The fixture started one in open water by the surface
stop and the other on the cave floor. Both boarded, disembarked at their
selected dock and matched the realm's reported position. The logout saves
confirmed both positions and cleared the passenger attachments.

On an isolated 5.4.8 realm, four ordinary Horde characters covered both
directions on each Twilight Highlands airship. Server GPS matched all
four landing positions. Automatic travel selected the airship expected
to arrive about 93 seconds earlier and walked beyond the Krazzworks pier.
A separate run waited for the logout saves on both airships and confirmed
the landing positions again after relogging.

On an isolated 5.4.8 realm, ordinary Alliance and Horde characters started
with a completed introductory quest. Each accepted Call of Duty from the
quest giver, walked to the pier, boarded the faction's ship and completed
the native rescue scene. The Horde voyage also crossed maps before the
rescue. Server GPS matched both rescue positions. Both characters turned
in the quest to Erunak, received their reward and logged out with the quest
reward recorded and no active transport.

On the isolated 5.4.8 realm, two ordinary Horde characters rode all four
Thunder Bluff elevators in both directions. One automatically selected an
elevator from Mulgore and walked farther into Thunder Bluff after leaving
the platform. Server GPS confirmed the ascent and all eight destinations.
The logout saves recorded the final floors with no active transport.

On the isolated 5.4.8 realm, two ordinary Horde characters covered both
directions on all three Orgrimmar elevators. The test used automatic route
selection and explicit elevator commands. Server GPS confirmed the ascent
and all six landings. The test also repeated an automatically planned
Undercity ascent. Both characters logged out on the correct floor with no
active transport.

On the isolated 5.4.8 realm, two ordinary Horde characters covered both
directions on all three Undercity elevators. The test exercised both
automatic route selection and direct elevator selection. Server GPS confirmed
the ride inside the shaft and the landing coordinates. Both characters logged
out with the correct floor saved and no active transport.

Two ordinary characters rode the Deeprun Tram in opposite directions
on the isolated 5.4.8 realm. One used the Stormwind entrance, boarded
the planned car and walked to the requested point after disembarking
on the Ironforge platform. Realm GPS confirmed the character moving
through the tunnel during the ride. The other used the middle car on
the opposite track with `transport-take 218205 dock=1`. Both station
positions matched the realm GPS readings after disembarking. One
character used the Ironforge exit, and both logout saves cleared the
transport attachment. The fixture placed the characters at their starting
locations.

An ordinary level 90 character on an isolated 5.4.8 realm walked through
the Dark Portal to Outland and back. In a second route, one command walked
from Scarlet Halls through Tirisfal Glades to Scarlet Monastery, received
both world arrivals, and walked to the requested coordinates inside the
destination. The fixture placed the character near each route's starting
portal before the client issued any travel command.

An ordinary Alliance character followed a two-leg route from Darnassus. The
client clicked the Hellfire Peninsula portal to the Blasted Lands and then
walked through the Dark Portal into Outland. The same character clicked the
Shrine of Seven Stars portal to Shattrath on a separate route. Each leg
confirmed a server-reported map arrival.

On the isolated 5.4.8 realm, an ordinary character rode The Bravery
between Stormwind Harbor and Rut'theran Village. The outbound command
was `transport-take 176310 1` and the return used `travel-to 0`.
On both legs the client walked aboard and ashore and received the
realm's cross-map passenger update. After returning to Stormwind
and logging out, the server saved the character ashore. The fixture
placed the character on the starting pier.

An ordinary Alliance character rode The Lady Mehley from Menethil Harbor
to Theramore Isle and back on the isolated 5.4.8 realm. Starting on the
Menethil dock, the character followed the ground path to the gangway.
`transport-take 176231 1` confirmed boarding, the passenger transfer,
and disembarkation on the Theramore pier. The return used `travel-to 0`
and walked to the requested point after disembarking. The final logout
save put the character on map 0 with no active transport. Both voyages
used the realm's native sailing schedule.

On the isolated 5.4.8 realm, two ordinary Alliance characters took
Elune's Blessing in opposite directions. One used `travel-to 1 X,Y,Z`
from the Azuremyst dock to a point on the Rut'theran pier. The other used
`transport-take 181646 530`, then walked onto the pier off Azuremyst Isle.
Both clients received the realm's cross-map passenger update. Logout saves
confirmed the characters were on the destination piers with no active
transport. The fixture positioned the characters on their starting piers,
and the sailings used the native timetable.

An ordinary Horde character rode the zeppelin from Grom'Gol to
Orgrimmar with `transport-take 175080 1` and returned with `travel-to 0`.
Both legs confirmed normal boarding, a cross-map transfer while aboard,
and walking ashore. The isolated realm saved the character off the
transport after the return. The fixture positioned the character at
the Grom'Gol boarding platform.

Two ordinary Horde characters rode The Purple Princess between
Grom'Gol Base Camp and Undercity. One used `travel-to` with coordinates
inside the Undercity tower. The planner selected the zeppelin and the
character continued on foot after disembarking. The other used
`transport-take 176495 dock=3` and then walked into the Grom'Gol tower.
The native timetable ran in both directions, and logout saves confirmed
both characters were on their destination platforms without an active
transport. The fixture placed the characters at their starting platforms.

Two ordinary Horde characters rode The Zephyr on the isolated 5.4.8
realm, starting at opposite ends of the route. A map ID listed both
candidate docks. With the chosen node, each character walked aboard,
waited through the native sailing and walked off at the requested dock.
Both trips stayed on Kalimdor. The server saved both characters at their
destination towers with no active transport. The fixture positioned the
characters on the starting platforms.

A second pair of ordinary Horde characters used `travel-route 1 X,Y,Z`
and `travel-to 1 X,Y,Z` without selecting a dock. Both characters took a
short walk near their starting platform. The longer destination selected
The Zephyr in each direction. After stepping off, each character walked
inland to the requested coordinates. The scheduler reserved 921 seconds
from Orgrimmar and 937 seconds from Thunder Bluff under the native
timetable. Both logout saves confirmed the final ground positions.

Two ordinary characters travelled between Unu'pe and Kamagua in opposite
directions with `travel-to 571 X,Y,Z`. Both disembarked at Moa'ki Harbor,
walked between the two piers, and boarded the other turtle ferry.
The character from Kamagua waited for the next sailing at Moa'ki in the
same command. Both walked to the requested coordinates after the final
sailing, and their logout saves confirmed the ground positions.
The test used the native timetables and positioned the characters on the
starting piers.

A normal character on the isolated 5.4.8 realm observed The Maiden's Fancy
at both Ratchet and Booty Bay. The realm reported the same transport GUID at
both stops. Each reported position matched its dock while the progress sample
was within the expected dwell interval.

The same route was sailed both ways on the isolated realm. The fixture placed
an ordinary player on the Ratchet pier to start. The client walked to the
gangway, attached as a passenger, received the cross-map passenger state and
walked onto each destination pier. The character continued inland after each
leg. The final save showed the character on Kalimdor with no active transport.

An ordinary Horde character rode The Thundercaller from Orgrimmar to the
Undercity tower and back. Both map changes retained the server's passenger
attachment. The character walked off at both towers and the final save showed
no active transport. A separate test with a rooted character stayed on the
approach and returned the movement restriction when the command timed out.

Two ordinary characters on the isolated 5.4.8 realm rode The Kraken in
opposite directions. The fixture placed them inside the starting piers. The
players walked onto the same ship, received its passenger state after each
map transfer, and walked off. The return command continued inland to the
requested position after disembarking in Stormwind.

Two ordinary Horde characters on the isolated 5.4.8 realm rode The Mighty
Wind in opposite directions between Orgrimmar and Warsong Hold. Each boarded,
crossed maps with the realm's passenger state, and walked off. The return
command continued to a point inside the Orgrimmar tower. Both characters
logged out on the destination map without an active transport.

An ordinary character rode Cloudkisser round-trip on the isolated 5.4.8
realm. The fixture placed the character on the Undercity tower at the
start. The character boarded and disembarked at both ends, then used
`travel-to` to continue inside the Undercity tower on return. The final
save confirmed the character was on the destination map without an active
transport.

An ordinary Alliance character on the isolated 5.4.8 realm rode Northspear
from Menethil Harbor to Valgarde and back. The character used opposite sides
of the ship at the two ports, crossed both maps as a confirmed passenger,
and walked inland after disembarking on return. The logout save confirmed
the destination map and that the character was no longer on the ship.

On the isolated 5.4.8 realm, two ordinary characters started just after
Northspear left Menethil Harbor. Both commands waited for the next sailing.
`transport-take` in a batch session and `travel-to` in an interactive session
both reached Valgarde in about 661 seconds. A separate `timeout=4` attempt
returned `insufficient_time_for_voyage` and left the character ashore.
In a separate sailing, `fly-travel` reserved 866 seconds, disembarked, summoned
the flying mount and landed at the requested point in Valgarde.

With both data bundles active, the planner selected the Ratchet ferry for a
point beyond the Booty Bay pier. One command completed the ride and walked to
the requested point. The same build also planned and completed the two portal
crossings from Darnassus through the Blasted Lands into Outland.
