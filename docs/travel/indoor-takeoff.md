# Fly from inside a building

Use `fly-route` at an inn or under a roof. If the ceiling blocks a
vertical takeoff, the preview can include a walk to a nearby clearing.
Start with [riding skills and mount spells](../npc-services.md#mounts-and-riding).
The realm decides whether you can summon the mount and fly in this zone.

## Try it from a city inn

From Innkeeper Allison in Stormwind, a character who knows Golden
Gryphon can run these commands.

```text
mounts 32235
fly-route 0 -8825.363,631.247
fly-travel 0 -8825.363,631.247 mount=32235 timeout=80
fly-state
```

From Innkeeper Gryshka in Orgrimmar, use a known mount such as Tawny
Wind Rider.

```text
mounts 32243
fly-route 1 1539.329,-4405.219
fly-travel 1 1539.329,-4405.219 mount=32243 timeout=80
fly-state
```

## Read the departure plan

A preview leaves you in place. Look for `flight_plan.status=planned`.
For a covered start, `ground_start` and `ground_takeoff` give the ends
of the walk. `ground_distance` estimates its length in yards. A site
across a wall can be close in a straight line and still require a long walk.

WoWCli compares complete paths to candidate sites sampled out to 72 yards.
It checks the flight from the nearest reachable candidates in order
of walking distance. Use [static model data](../../README.md#prepare-navigation-data)
for clearance checks. With `collision=terrain_only`, the preview cannot
check roofs or walls against their models.

`fly-travel` walks to the planned site before summoning. It checks
flight permission and recalculates the flight from the actual starting
position. A transfer during the walk stops the original trip. If a
summon fails, read `mount_result` and check your current position before
trying again. For a successful flight, verify `status=landed` and
`airborne=false`. See also [cross-map flights](../npc-services.md#flying-mounts)
and the [balcony at Acherus](acherus.md).

## Live check

On an isolated build 18414 realm, the server rejected summoning with
`ONLY_OUTDOORS` at all six starts. Four ordinary characters with riding
skills then completed all six flights. Missing and unknown mounts and
a 0.3-second time limit left each character in place.

| Starting point | Map | Walk to takeoff |
| --- | ---: | ---: |
| Stormwind, Innkeeper Allison | 0 | 24.6 yd |
| Goldshire, Innkeeper Farley | 0 | 40.1 yd |
| Razor Hill, Innkeeper Grosk | 1 | 24.3 yd |
| Orgrimmar, Innkeeper Gryshka | 1 | 12.2 yd |
| The Crossroads, Innkeeper Boorand Plainswind | 1 | 24.3 yd |
| Indoor start at `-8792.47,342.64,117.69` | 0 | 119.2 yd |
