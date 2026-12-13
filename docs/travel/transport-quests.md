# Ships, elevators and quest transport

[All guides](../README.md) · [Cross-map travel](../travel.md)

Check the [schedule data](../travel.md#scheduled-transport-data) and [boarding commands](../travel.md#taking-a-scheduled-transport) before departure. On a moving deck, check the current ship and the target's deck position before interacting.

- **Cities**  [Deeprun Tram](#deeprun-tram) · [Undercity elevators](#undercity-elevators) · [Orgrimmar elevators](#orgrimmar-elevators) · [Thunder Bluff elevators](#thunder-bluff-elevators)
- **Patrols and decks**  [Finding targets while on deck](#finding-targets-while-on-deck) · [Ships without scheduled stops](#ships-without-scheduled-stops) · [Speaking to a quest giver in midair](#speaking-to-a-quest-giver-in-midair)
- **Northrend**  [Westguard Keep and the Stolen Zeppelin](#westguard-keep-and-the-stolen-zeppelin) · [Flying to the Icecrown airships](#flying-to-the-icecrown-airships) · [Visiting Captain Ellis on the Sister Mercy](#visiting-captain-ellis-on-the-sister-mercy)
- **Deepholm**  [Flying to Stormcaller Mylra in Deepholm](#flying-to-stormcaller-mylra-in-deepholm) · [Entering the admiral's cabin](#entering-the-admirals-cabin) · [Finding cargo on a moving ship](#finding-cargo-on-a-moving-ship) · [Collecting supplies on the gunship](#collecting-supplies-on-the-gunship)
- **Other airships**  [The Spear of Durotar](#the-spear-of-durotar) · [Twilight Highlands airships](#twilight-highlands-airships)
- **Vashj'ir**  [Vashj'ir quest voyages](#vashjir-quest-voyages) · [Alliance submarine to Leviathan Cave](#alliance-submarine-to-leviathan-cave) · [Horde submarine to Tenebrous Cavern](#horde-submarine-to-tenebrous-cavern)

## Deeprun Tram

Re-export `travel-transports.json` and include `TransportAnimation.dbc`
in the active client data to use the Deeprun Tram. Inside map 369,
`transports` lists the middle car on each track, 218204 and 218205,
with named stations and estimated arrival times. `dock=0` is Ironforge
and `dock=1` is Stormwind for both cars.

`travel-to 369 X,Y,Z` can plan the tram ride between the two platforms
and walk to coordinates on arrival. From either city, `travel-to 369`
selects a nearby tram entrance. Inside the tram map, `travel-to 0`
selects the city exit nearest the character.

## Undercity elevators

Re-export `travel-transports.json` to include the three Undercity elevators
(20649, 20652 and 20655). Each floor's boarding and exit times come from
the overlap of the stopped platform and the fully open door.

Use `transports 20655` to see its floors and current arrival estimates.
With a destination on the other level, `travel-to 0 X,Y,Z` can route
through the elevator. To choose a specific elevator, use
`transport-take ENTRY dock=0` for Undercity or `dock=1` for the Ruins of
Lordaeron.

## Orgrimmar elevators

Re-export `travel-transports.json` to include the Orgrimmar elevators
(206608, 206609 and 206610). Give an elevator entry to `transports` for
its next stop and departure estimates.

From the lower city, `transport-take 206609 dock=1` rides the elevator to
the upper level. For the return trip, select `dock=0` on the same elevator.
For destinations on the other level near an elevator, `travel-to 1 X,Y,Z`
compares the walkable path and the elevator route. It continues walking to
the destination after disembarking.

## Thunder Bluff elevators

Re-export `travel-transports.json` to include the four Thunder Bluff
elevators (4170, 4171, 47296 and 47297). For each elevator, `dock=0`
is the Mulgore landing and `dock=1` is Thunder Bluff.

Use `transports 4170` for the current stop estimates,
`transport-take 4170 dock=1` to go up or `transport-take 4170 dock=0`
to go down. From a nearby point, `travel-to 1 X,Y,Z` can route through an
elevator and continue walking after getting off.

## Finding targets while on deck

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

## Ships without scheduled stops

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

## Speaking to a quest giver in midair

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

## Westguard Keep and the Stolen Zeppelin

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

## Flying to the Icecrown airships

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

## Visiting Captain Ellis on the Sister Mercy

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

## Flying to Stormcaller Mylra in Deepholm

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

## Entering the admiral's cabin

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

## Finding cargo on a moving ship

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

## Collecting supplies on the gunship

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

## The Spear of Durotar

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

## Twilight Highlands airships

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

## Vashj'ir quest voyages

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

## Alliance submarine to Leviathan Cave

Use `transports 203620` to see the submarine's schedule. To travel
to Leviathan Cave, start in the water near `-7211.63,3904.95,-4.26`
and run `transport-take 203620 dock=17`. The client swims to the
gangway, rides the submarine, and walks off onto the cave floor.

For the return trip, start near the cave pier at
`-6903.89,6014.27,-769.48` and use `transport-take 203620 dock=2`.
The command leaves the character in the water by the surface stop.
Use the extracted terrain and collision data described in
[Open-water movement](../travel.md#open-water-movement).

## Horde submarine to Tenebrous Cavern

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
