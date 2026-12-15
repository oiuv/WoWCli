# Cross-map travel

[All guides](README.md#travel) · [Plan a route](#plan-a-route) · [Dungeon and raid routes](instances/README.md) · [Live checks](#live-check)

| Goal | Start here |
| --- | --- |
| Get your bearings | [Location](travel/locations.md) · [Facing](#face-a-direction-or-wait-for-travel) · [Coordinate conversion](travel/locations.md#convert-a-guides-coordinates) |
| Move on foot | [Walk](#walk-to-coordinates) · [Strafe or back up](travel/movement-forces.md#step-without-turning) · [Jump](travel/movement-forces.md#jump-on-foot) · [Swim](#open-water-movement) · [Walk on water](#walk-on-water) |
| Change zones | [Local portal](#walk-through-a-local-portal) · [NPC dialogue](#dialogue-teleports) · [Capital cities](travel/world-portals.md#capitals-and-pandaria) · [Return home](gameplay/npc-services.md#hearthstone) |
| Fly or board | [Flying mount](travel/mounts.md#flying-mounts) · [Start indoors](travel/indoor-takeoff.md) · [Flight master](gameplay/npc-services.md#flight-masters) · [Ships and zeppelins](#taking-a-scheduled-transport) · [Tram](travel/transport-quests.md#deeprun-tram) |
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
Inside the [Bastion of Twilight](instances/raid-travel.md#bastion-of-twilight-checkpoints), use
`671 checkpoint` to select the last unlocked boss room. In Blackrock Mountain,
`409 window` picks the [Molten Core window](instances/raid-travel.md#molten-core-window).
Inside Icecrown Citadel, `631 throne` routes to [the Frozen Throne](instances/raid-travel.md#the-frozen-throne).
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

If path planning reaches its deadline, `goto_result` reports
`navigation_timeout`. This applies to route previews and movement. The command
stops at the current position. You can issue another command in the same
session, and the next navigation query restarts the helper if necessary.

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
[interactive session](client/session-recovery.md), wait for control and retry.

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
The ground planner omits return triggers 5127, 5129, 5131 and 5133.
The realm's `areatrigger_teleport` table points all four at the roof.
The last reachable points on the tested mesh were 15.06–15.20 yards
from their centers. No mesh surface inside the four-yard spheres was
found at half-yard sampling intervals. Static collision sampling at
1.5 and 1.125 yards also placed the volumes in a space disconnected
from both the halls and the exterior. See [the floor transfers](#acherus-in-the-eastern-plaguelands)
for the working route between the hall and the Heart of Acherus.

On an isolated 18414 realm, four characters tried these returns from
their matching wing landings. The last mesh waypoints fell 15.03–15.18
yards short. The straight extensions intersected the static model
`Deathknightnecropolis_Flyable.wmo` more than 14 yards from the trigger
centers. An older client's straight-line fallback activated two returns
through this obstruction. That result did not establish a walkable route.
On 2026-12-15, four ordinary characters confirmed the original downward
transfers. From each wing, both the return preview and the attempt to
walk back reported `route_unavailable`. All four stayed at their
wing landing points. Each character also completed a short walk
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

The upper entrances are only 1.7 yards apart. The approach checks each
whole path segment against the neighboring trigger volume and detours
when the direct path cuts across a corner. On the isolated
18414 realm, trigger 5340 with only quest 11898 active sent two transfers,
first to Z=341.58 and then to Z=473.338. Use the 341.6 landing for 11898.
Its route uses trigger 5341. All six directions were verified, including
the two upper round trips with the respective quests in progress.

On 2026-12-15, the direct mesh route from `3737.52,3560.88` clipped the
corner of trigger 5340 between one-yard samples. The updated route
followed a waypoint around it. An ordinary character with quest 11898
entered trigger 5341 and arrived at Z=341.6.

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

### Mage city travel

Use [mage city travel](travel/mage-travel.md) to list learned destinations,
cast a personal teleport, or open a portal for the party.

### Warlock Demonic Circle

A warlock can [place a Demonic Circle](travel/demonic-circle.md) and return to it
once the realm enables the teleport within range.

Warlocks can also [place a Demonic Gateway](travel/demonic-gateway.md) for a party
or raid to travel between two charged endpoints.

### Peak of Serenity

Monks can [use Zen Pilgrimage](travel/zen-pilgrimage.md) to reach the Peak of Serenity
and use the active return spell to go back to their departure point.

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

Use [Halion's Twilight Portals](instances/raid-bosses.md#halion-in-the-ruby-sanctum)
to change realms during the encounter. Check the available direction with
`halion status`.

## Sunwell Plateau

Kalecgos's [Spectral Rifts](instances/raid-bosses.md#kalecgoss-spectral-rift)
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
Use [NPC conversations](gameplay/gossip.md) to choose a paid or coded option manually.

The exporter recognises SmartAI actions that teleport the player directly
or cast a spell with one compatible database destination. This includes
linked actions and submenus described by the realm's gossip tables.

On an isolated 5.4.8 realm, an ordinary character accepted The Mission and
used Sky Admiral Rogers's menu to arrive in the Jade Forest. The route
confirmed the map change after the realm also sent a local position
correction.

### [World portals and dialogue routes](travel/world-portals.md)

| Area | Routes |
| --- | --- |
| Capital cities | <a name="capitals-and-pandaria"></a>[Capitals and Pandaria](travel/world-portals.md#capitals-and-pandaria) · <a name="cataclysm-portals-in-stormwind-and-orgrimmar"></a>[Cataclysm portals in Stormwind and Orgrimmar](travel/world-portals.md#cataclysm-portals-in-stormwind-and-orgrimmar) · <a name="return-portals-to-stormwind-and-orgrimmar"></a>[Return portals to Stormwind and Orgrimmar](travel/world-portals.md#return-portals-to-stormwind-and-orgrimmar) |
|  | <a name="capital-portals-to-the-blasted-lands"></a>[Capital portals to the Blasted Lands](travel/world-portals.md#capital-portals-to-the-blasted-lands) |
| Quest routes | <a name="to-ravenholdt"></a>[To Ravenholdt](travel/world-portals.md#to-ravenholdt) · <a name="shattrath-to-caverns-of-time"></a>[Shattrath to Caverns of Time](travel/world-portals.md#shattrath-to-caverns-of-time) · <a name="shado-pan-garrison-and-shanze-dao"></a>[Shado-Pan Garrison and Shan'ze Dao](travel/world-portals.md#shado-pan-garrison-and-shanze-dao) |
|  | <a name="icecrown-death-gates"></a>[Icecrown Death Gates](travel/world-portals.md#icecrown-death-gates) · <a name="the-sepulcher-and-dalaran-crater"></a>[The Sepulcher and Dalaran Crater](travel/world-portals.md#the-sepulcher-and-dalaran-crater) |
| Local travel | <a name="fixed-portals-on-the-same-map"></a>[Fixed portals on the same map](travel/world-portals.md#fixed-portals-on-the-same-map) · <a name="dalaran-teleport-crystals"></a>[Dalaran teleport crystals](travel/world-portals.md#dalaran-teleport-crystals) |

### [Dungeon checkpoints and passages](instances/dungeon-travel.md)

| Area | Routes |
| --- | --- |
| Pandaria | <a name="gate-of-the-setting-sun-signal"></a>[Gate of the Setting Sun signal](instances/dungeon-travel.md#gate-of-the-setting-sun-signal) · <a name="gate-of-the-setting-sun-wall-routes"></a>[Gate of the Setting Sun wall routes](instances/dungeon-travel.md#gate-of-the-setting-sun-wall-routes) · <a name="raigonn-artillery"></a>[Raigonn artillery](instances/dungeon-travel.md#raigonn-artillery) |
| Cataclysm | <a name="end-time-checkpoints"></a>[End Time checkpoints](instances/dungeon-travel.md#end-time-checkpoints) · <a name="well-of-eternity-checkpoints"></a>[Well of Eternity checkpoints](instances/dungeon-travel.md#well-of-eternity-checkpoints) · <a name="deadmines-checkpoints"></a>[Deadmines checkpoints](instances/dungeon-travel.md#deadmines-checkpoints) |
|  | <a name="throne-of-the-tides-teleporters"></a>[Throne of the Tides teleporters](instances/dungeon-travel.md#throne-of-the-tides-teleporters) · <a name="the-stonecore-teleporters"></a>[The Stonecore teleporters](instances/dungeon-travel.md#the-stonecore-teleporters) · <a name="halls-of-origination-transit-devices"></a>[Halls of Origination transit devices](instances/dungeon-travel.md#halls-of-origination-transit-devices) |
|  | <a name="vortex-pinnacle-slipstreams"></a>[Vortex Pinnacle slipstreams](instances/dungeon-travel.md#vortex-pinnacle-slipstreams) · <a name="shadowfang-keep-checkpoints"></a>[Shadowfang Keep checkpoints](instances/dungeon-travel.md#shadowfang-keep-checkpoints) |
| Northrend | <a name="culling-of-stratholme-crate-investigation"></a>[Culling of Stratholme crate investigation](instances/dungeon-travel.md#culling-of-stratholme-crate-investigation) · <a name="violet-hold-event-and-return-to-the-arena"></a>[Violet Hold event and return to the arena](instances/dungeon-travel.md#violet-hold-event-and-return-to-the-arena) · <a name="nexus-portal-in-the-oculus"></a>[Nexus Portal in the Oculus](instances/dungeon-travel.md#nexus-portal-in-the-oculus) |

### [Raid shortcuts and teleporters](instances/raid-travel.md)

| Area | Routes |
| --- | --- |
| Pandaria | <a name="throne-of-thunder-ji-kun-chamber-exit"></a>[Throne of Thunder Ji-Kun chamber exit](instances/raid-travel.md#throne-of-thunder-ji-kun-chamber-exit) · <a name="ji-kun-feather-flight"></a>[Ji-Kun feather flight](instances/raid-travel.md#ji-kun-feather-flight) · <a name="siege-of-orgrimmar"></a>[Siege of Orgrimmar](instances/raid-travel.md#siege-of-orgrimmar) |
| Cataclysm | <a name="bastion-of-twilight-checkpoints"></a>[Bastion of Twilight checkpoints](instances/raid-travel.md#bastion-of-twilight-checkpoints) · <a name="firelands-portals"></a>[Firelands portals](instances/raid-travel.md#firelands-portals) · <a name="dragon-soul-teleporters"></a>[Dragon Soul teleporters](instances/raid-travel.md#dragon-soul-teleporters) |
| Northrend | <a name="ulduar-checkpoints"></a>[Ulduar checkpoints](instances/raid-travel.md#ulduar-checkpoints) · <a name="naxxramas-return-portals-and-orbs"></a>[Naxxramas return portals and orbs](instances/raid-travel.md#naxxramas-return-portals-and-orbs) · <a name="icecrown-citadel-checkpoints"></a>[Icecrown Citadel checkpoints](instances/raid-travel.md#icecrown-citadel-checkpoints) |
|  | <a name="icecrown-citadel-spire-passage"></a>[Icecrown Citadel Spire passage](instances/raid-travel.md#icecrown-citadel-spire-passage) · <a name="the-frozen-throne"></a>[The Frozen Throne](instances/raid-travel.md#the-frozen-throne) |
| Earlier raids | <a name="molten-core-attunement"></a>[Molten Core attunement](instances/raid-travel.md#molten-core-attunement) · <a name="molten-core-window"></a>[Molten Core window](instances/raid-travel.md#molten-core-window) · <a name="karazhan-shortcut-to-the-guardians-library"></a>[Karazhan shortcut to the Guardian's Library](instances/raid-travel.md#karazhan-shortcut-to-the-guardians-library) |
|  | <a name="black-temple-checkpoint"></a>[Black Temple checkpoint](instances/raid-travel.md#black-temple-checkpoint) |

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
requested coordinates and the resulting client position. Swimming also
reports area-trigger entry and exit. If a trigger moves the character
during the swim, check the `position_changed` result for the new state.

On an isolated 5.4.8 realm, ordinary characters swam to server-confirmed
points in Vashj'ir and off the Stormwind coast. The dive and diagonal ascent
used swim speeds reported by the realm. Testing covered the base speed
(4.72 yards per second), Aquatic Form (7.08) and Sea Legs (10.34). The
above-water destination returned `submerged_path_unavailable` while
the character stayed at the starting point.

On 2026-12-15, an ordinary character scouted the cave for Gimme Shelter!
(25587), then swam back to the entrance. The earlier client reached the
entrance without recording the second objective. With swimming trigger
tracking enabled, the same swim completed it. The test realm also loaded
the manual Abyssal Seahorse area rules. The character summoned mount
`75207`, swam through the entrance, and dismounted. The observed swim
speed in that location was 10.34 yards per second both times.

Use `swim-surface [timeout=SECONDS]` to ascend straight up without entering
coordinates. The client reads the local water level, checks the vertical
route against static models and stops just below the surface. The
`swim_surface_result` reports the destination and the observed breath and
fatigue bars. `breath_unconfirmed` means the breath bar did not show
recovery before the observation window closed. `model_blocks_path` means
an overhead model blocks the ascent. A null timer means the client has
no current bar to report.

On 2026-12-15, an ordinary character ascended from 18 yards below the
surface off the coast of Stormwind. The realm refilled breath at 0.25 yards
below the surface while fatigue kept draining. A repeated command reported
`already_at_surface`. A second character under a Vashj'ir cave roof received
`model_blocks_path` and stayed in place. Dry ground returned `water_path_unavailable`.

Use `swim-ashore X,Y [preview=1] [timeout=SECONDS]` from ordinary outdoor
water toward a nearby dry point on a gentle bank. The client checks the
whole direct route with `maps/`, `mmaps/` and `vmaps/`, ascends if needed,
swims to the first dry point, and uses normal ground speed from there.
Use `preview=1` to inspect the route without moving. The default timeout
is 30 seconds for planning and movement together.

Read `swim_ashore_result` for the planned `ascent`, `bank` and
`destination` and the observed `position`. `ready` indicates a valid
preview and `ashore` indicates arrival. With `destination_in_water`,
choose a dry point. With `bank_unavailable`, `surface_discontinuity`
or `model_blocks_path`, use another bank or swim to a better approach
first. If movement is interrupted, `phase` shows where it stopped.

On 2026-12-15, two ordinary characters used different banks off the Stormwind
coast, one starting underwater and the other at the surface. The preview
and the refusal of a submerged destination left the character in place.
After arriving ashore, the first character used a separate ground path.
The realm saved that final ground position on logout.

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
[continuous patrols](travel/transport-quests.md#ships-without-scheduled-stops). Local tram and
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

### [Ships, elevators and quest transport](travel/transport-quests.md)

| Area | Routes |
| --- | --- |
| Cities | <a name="deeprun-tram"></a>[Deeprun Tram](travel/transport-quests.md#deeprun-tram) · <a name="undercity-elevators"></a>[Undercity elevators](travel/transport-quests.md#undercity-elevators) · <a name="orgrimmar-elevators"></a>[Orgrimmar elevators](travel/transport-quests.md#orgrimmar-elevators) |
|  | <a name="thunder-bluff-elevators"></a>[Thunder Bluff elevators](travel/transport-quests.md#thunder-bluff-elevators) |
| Patrols and decks | <a name="finding-targets-while-on-deck"></a>[Finding targets while on deck](travel/transport-quests.md#finding-targets-while-on-deck) · <a name="ships-without-scheduled-stops"></a>[Ships without scheduled stops](travel/transport-quests.md#ships-without-scheduled-stops) · <a name="speaking-to-a-quest-giver-in-midair"></a>[Speaking to a quest giver in midair](travel/transport-quests.md#speaking-to-a-quest-giver-in-midair) |
| Northrend | <a name="westguard-keep-and-the-stolen-zeppelin"></a>[Westguard Keep and the Stolen Zeppelin](travel/transport-quests.md#westguard-keep-and-the-stolen-zeppelin) · <a name="flying-to-the-icecrown-airships"></a>[Flying to the Icecrown airships](travel/transport-quests.md#flying-to-the-icecrown-airships) · <a name="visiting-captain-ellis-on-the-sister-mercy"></a>[Visiting Captain Ellis on the Sister Mercy](travel/transport-quests.md#visiting-captain-ellis-on-the-sister-mercy) |
| Deepholm | <a name="flying-to-stormcaller-mylra-in-deepholm"></a>[Flying to Stormcaller Mylra in Deepholm](travel/transport-quests.md#flying-to-stormcaller-mylra-in-deepholm) · <a name="entering-the-admirals-cabin"></a>[Entering the admiral's cabin](travel/transport-quests.md#entering-the-admirals-cabin) · <a name="finding-cargo-on-a-moving-ship"></a>[Finding cargo on a moving ship](travel/transport-quests.md#finding-cargo-on-a-moving-ship) |
|  | <a name="collecting-supplies-on-the-gunship"></a>[Collecting supplies on the gunship](travel/transport-quests.md#collecting-supplies-on-the-gunship) |
| Other airships | <a name="the-spear-of-durotar"></a>[The Spear of Durotar](travel/transport-quests.md#the-spear-of-durotar) · <a name="twilight-highlands-airships"></a>[Twilight Highlands airships](travel/transport-quests.md#twilight-highlands-airships) |
| Vashj'ir | <a name="vashjir-quest-voyages"></a>[Vashj'ir quest voyages](travel/transport-quests.md#vashjir-quest-voyages) · <a name="alliance-submarine-to-leviathan-cave"></a>[Alliance submarine to Leviathan Cave](travel/transport-quests.md#alliance-submarine-to-leviathan-cave) · <a name="horde-submarine-to-tenebrous-cavern"></a>[Horde submarine to Tenebrous Cavern](travel/transport-quests.md#horde-submarine-to-tenebrous-cavern) |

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
PvE or PvP route](gameplay/quest-progress.md#choose-an-isle-of-thunder-assignment).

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

Read the [travel playtests](playtests/travel.md) for the routes tested
on the isolated realm, the starting conditions, and the observed results.
These checks cover phase changes, quest rides, shared transport,
missed departures and the final character position after logout.
