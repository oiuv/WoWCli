# Riding and flight

Use [NPC services](../gameplay/npc-services.md) to find a riding trainer or a flight master.
For mount items, see [merchants](../economy/merchants.md).

## Mounts and riding

| Command | Effect |
| --- | --- |
| `mounts [SPELL_ID_OR_NAME]` | List the current character's known mount spells. Filter by spell ID or part of the name. |
| `mount SPELL_ID_OR_NAME` | Summon a known mount. A name can include spaces. |
| `mount-state` | Read the current mounted flag, mount display ID, and taxi state. |
| `dismount` | Cancel the current mount and wait for the realm to clear the mounted flag. |
| `mount-special` | Play the current mount's special animation for nearby players. |

The mount collection joins the realm's initial and live spellbook with the
Mounts skill line in `SkillLineAbility.dbc`. Extracted `Spell.dbc` adds names.
A numeric spell ID can be used without the extracted catalog.

A `mount_result` reports `mounted` only when the realm sets the character's
mounted flag. It reports the server's cast failure reason for a rejected
cast. A `dismount_result` reports `dismounted` after the realm clears the flag.
Repeated mount and dismount requests report the current state. During a taxi
flight both commands return `on_taxi`.

`state` reports the character's running speed in yards per second.
`goto-path` uses that speed for each step. The `run_speed_changed` event
reports the speed and sequence from `SMSG_MOVE_SET_RUN_SPEED` after the
client sends `CMSG_MOVE_FORCE_RUN_SPEED_CHANGE_ACK`.

Use `trainer-learn` to train riding. Buy a mount item with `buy`,
locate it with `inventory-state`, and use it with `use-item BAG SLOT`.
The mount appears in `mounts` when the realm adds its spell to your spellbook.

Stand near another player while mounted and run `mount-special`. The rider's
`mount_special_result` reports `sent` when the request went out. The
realm broadcasts the animation to nearby observers. On an observer's client,
`mount_special` carries the rider's GUID and the mount display ID if the
rider's current model is known. The command requires a mount and is unavailable
during taxi flight.

## Flying mounts

| Command | Effect |
| --- | --- |
| `fly-state` | Read the realm's flight permission and speed and the client's current position and flight state. |
| `fly-takeoff [HEIGHT] [timeout=SECONDS]` | Climb above the local ground on a flight-authorized mount. The default height is 12 yards. |
| `fly-to X,Y,Z [timeout=SECONDS]` | Fly a straight segment to absolute coordinates on the current map. |
| `fly-land [timeout=SECONDS]` | Descend to the surface below and resume ground movement while mounted. |
| `fly-route [MAP_ID] X,Y` | Preview the local flight or list crossings and the estimated arrival flight for another map. |
| `fly-travel [MAP_ID] X,Y [mount=SPELL_ID] [timeout=SECONDS]` | Follow the route and land at the coordinates. Supply a known mount spell to summon it if unmounted at the destination. |

Summon your flying mount with `mount` and check `fly-state` for
`flight_authorized=true`. The realm determines flight permission and speed
from the mount, riding skill and location. Use extracted `mmaps/` for
takeoff height, landing height and terrain clearance. `fly-route` chooses
a cruise altitude at least 25 yards above the highest sampled surface.
A character already flying above that altitude keeps its height for the cruise.

With `AreaTrigger.dbc` installed, mounted flight reports trigger entries
and exits along the way. If the realm teleports you during `fly-takeoff`,
`fly-to` or `fly-land`, the old segment stops. Read `flight_result.arrival`
when the status is `teleported`. For `transfer_pending`, wait for the map
change before planning further movement.

On an isolated 5.4.8 realm, flights through Mount Hyjal (6215) and
Acherus (5128) stopped at their same-map destinations. Descending through
6215 also triggered the transfer. Entering the Halls of Stone (5010)
reported map 599 and the dungeon entrance coordinates.

At an inn, [preview a walk to an outdoor takeoff point](indoor-takeoff.md).
Use `mount=SPELL_ID` to summon there. The preview shows `ground_distance`
and `ground_takeoff` when a walk is needed.

On map 0, [fly back to the roof of Acherus](acherus.md) from
the four wings. `fly-route` includes the walk to an open balcony.

If a transfer leaves the mount airborne at floor level, use `fly-land`
before walking. The client checks for a walkable polygon and contact
with a static model (`vmaps/`) or the outdoor terrain (`maps/`). A floor
confirmed at the character's feet allows landing in place below a higher
platform. On the test realm both Acherus platforms (5128 and 5135) and
the outdoor exit (5138) returned `landed` without a position change.

For steep slopes and cliffs without a walkable polygon, the flight
planner and manual `fly-to` read the outdoor height tile in `maps/`.
This also works for a character already airborne above a gap. Takeoff
from the ground and landing still require a walkable surface. Missing
height data in both sources yields `terrain_unavailable`. Temporary
dungeon flight keeps its local floor checks.

On an isolated 5.4.8 realm, two characters flew from the Icecrown
airships back to Crusaders' Pinnacle. One used `fly-travel 6408,455`
and the other used `fly-to 6408,455,950` followed by `fly-land`.
Their direct paths crossed 34 and 83 samples without a walkable polygon.
Both landed at the same position and continued on foot.

With matching `vmaps/` in the same navigation data directory, WoWCli checks
static model geometry on the climb, cruise and descent. When a model blocks
the direct cruise, the planner looks for a route around or above it. The
preview and `flight_result` list the resulting waypoints and the detected
obstacle. A manual `fly-to` keeps the requested straight segment and reports
`model_clearance` if a model blocks it.

Some extractors leave assembled M2 collision files in `vmaps/` with the
extension `.m2`. WoWCli prefers `.m2.vmo`. Only when that file is missing
does it check the shorter filename. Both names require the assembled
`VMAP_4.3` model header and mesh data. Keep raw client models out of
`vmaps/`.

At Dragonmaw Port, `fly-route -3900,-6590` from the air near
`-3941.65,-6790.73,234.47` previously reported
`collision_data_unavailable` with this file layout. The same character
can now plan the route with `collision=vmaps`, land and walk on the dock.

A preview with `collision=terrain_only` uses terrain samples. Static model
checks cover the structures and objects stored in the extracted VMAP tiles.
Choose an open landing point, especially around moving objects or vehicles.

For a destination on another map, for example
`fly-travel 530 -248.113,1022.9 mount=32235 timeout=100`, the route uses the same
portals and scheduled transports as `travel-to`. The character can fly toward a
crossing when a reachable landing point is available, then uses the native
crossing on the ground. After crossing, the client checks the confirmed map
and flight permission. If the arrival is covered, it can walk to a nearby
takeoff point along a complete navmesh path. The in-game flying skill for the
destination is required. If the realm removes the mount in transit, the client
can summon the supplied spell or the mount it identified before departure.
Without `timeout=SECONDS`, cross-map flight adds the budget for scheduled
crossings to its normal 180-second flight allowance. The result reports
the effective `timeout_seconds`. After disembarking, the client can wait up
to 30 seconds for the mount confirmation within the journey's remaining time.

The cross-map `flight_plan` reports the crossings and an `arrival_preview`
based on the expected portal exit or pier. The `flight_result` includes the
confirmed `legs`, observed `flight_start`, any `ground_takeoff`,
and the recalculated `flight_plan`. A failed stage preserves the crossings
already observed. The command shares one timeout across crossings, mounting
and flight.

### Live flight checks

On an isolated 5.4.8 realm an ordinary character used a Golden Gryphon to
take off, fly to a waypoint, land and walk. A second ordinary session saw
the airborne and grounded coordinates from the realm. A ground mount could
not take off, and a waypoint below the required clearance was rejected.

For an automatic flight, the route preview selected a cruise height of
149.7 yards on the open terrain in Elwynn Forest. The second session observed
the planned height and the landing point. The return route started in the air,
kept its existing altitude on the cruise and landed at the original location.

Near Northshire, the static mesh of an Elwynn tree blocked a straight flight.
The client rejected that waypoint before sending movement. An ordinary
character then used `fly-travel` to detour and land, and a second session
observed the turn and final coordinates from the isolated realm.

At another Elwynn test point, two builds used the same extracted VMAP and
the same realm. The earlier build reported `collision_data_unavailable`
when it encountered a valid one-sided branch. The corrected build blocked
a route through `Elwynntreecanopy04.m2` and completed a nearby open route.
A second session observed the climb and landing.

During the 5.4.8 live check, an ordinary character crossed the Dark Portal
from the Eastern Kingdoms to Outland. The confirmed exit was under the portal
structure. The client navigated to open ground, flew at 109.7 yards and landed
at the requested coordinates. A second ordinary session independently saw the
flight and landing on map 530.
A second run confirmed flying to a reachable landing point before crossing.
The character also crossed on foot, summoned the Golden Gryphon in Outland,
and completed the destination flight.

## Live riding check

On an isolated build 18414 realm, an ordinary character used
`mount-special` while riding a Brown Horse. A nearby player received the
rider's GUID and display ID 2404. Attempts on foot before mounting and after
dismounting both returned `not_mounted`.

A level 20 character walked to Eastvale Logging Camp, trained Apprentice
Riding from Randal Hunter for 950 copper, and bought a Brown Horse Bridle
from Katie Hunter for 9500 copper. Using the item from its bag slot added
Brown Horse to the spellbook and mount collection immediately. Summoning
it by name set the mounted flag and display ID 2404. The character rode a
short distance and dismounted, and the realm cleared both values. After
logging back in, the collection still listed Brown Horse and the character
summoned it by spell ID and dismounted again.

The realm sent 7.0 yards per second on foot and 11.2 while riding the
Brown Horse. Walking the same route through Eastvale Logging Camp
took 11.89 seconds on foot and 7.22 seconds mounted. Dismounting restored
7.0 yards per second. The destination was still the character's position
after reconnecting.
