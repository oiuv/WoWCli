# Cross-map travel

Export area triggers, fixed clickable portals, and SmartAI dialogue routes from an offline 18414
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

`travel-route MAP_ID [X,Y,Z]` returns a route without moving. It prefers fewer
map crossings, then a shorter estimated trip. The estimate includes ground
approaches and, for scheduled transports, the wait and ride. `travel-to MAP_ID [X,Y,Z]`
follows the route and recalculates after each crossing. Give X, Y and Z as one
comma-separated argument to also walk to a point on the destination map.

```text
travel-route 530
travel-to 530 timeout=180
```

A route can combine walking through a trigger with clicking a portal. The
client approaches the portal and uses it when the expected object is visible
within five yards. Fixed portals are eligible when a direct spell has a single
cross-map destination in the matching game data.

The overall timeout defaults to 600 seconds. It uses complete ground
paths, tries other routes when an entrance is unreachable, and reports arrival
after the corresponding map change. Inspect `travel_result` for the actual map
and position. A clickable leg has `kind=gameobject` and includes the object
entry and spawn ID. The realm applies its usual level, quest, group and
instance-entry rules.

## Dialogue teleports

A leg with `kind=gossip` identifies its NPC or object, spawn ID and each
menu and option in the path. `travel-to` approaches the source, opens its
conversation, and checks the current menu before each selection. It follows
free, uncoded options with a single fixed destination. The realm checks
the usual quest, faction and instance requirements.

If the option is missing, the leg reports `gossip_option_unavailable` and the
planner can try another route. After the final choice, the client waits for
the realm's map transfer and returns the observed position. When the realm
sends no matching transfer, the leg reports `portal_unconfirmed`.
Use [NPC conversations](gossip.md) to choose a paid or coded option manually.

The exporter recognises SmartAI actions that teleport the player directly
or cast a spell with one compatible database destination. This includes
linked actions and submenus described by the realm's gossip tables.

On an isolated 5.4.8 realm, an ordinary character accepted The Mission and
used Sky Admiral Rogers's menu to arrive in the Jade Forest. The route
confirmed the map change after the realm also sent a local position
correction. Lothos Riftwaker withheld the Molten Core option before
attunement. After attunement, the NPC cast the spell, and the realm sent
no map transfer in that test. The result was `portal_unconfirmed`.

## Boats and zeppelins

Export the scheduled transports from world data for the same realm.

```powershell
python -m wowcli data travel-transports "C:\path\world-database.zip" --output data/travel-transports.json
```

Use the exported file with `dbc/TaxiPathNode.dbc` in the active data directory.
`transports` lists routes with stops on the current map. Give a transport entry
to inspect a specific route, for example `transports 20808` for Ratchet and
Booty Bay. The structured `transport_state` output includes the route period,
stop coordinates and dwell times.

While the realm exposes the matching boat or zeppelin, the observation includes
its last reported position and route progress. Countdown fields estimate arrival
and departure from that sample. `sample_dock_node` identifies a stop when the
reported position and progress agree. Until the object is observed, the command
shows the schedule with `observation.status=unobserved`.

## Taking a scheduled transport

Use the same transport bundle and ground navigation data as above.

| From | To | Command |
|---|---|---|
| Ratchet | Booty Bay | `transport-take 20808 0` |
| Booty Bay | Ratchet | `transport-take 20808 1` |
| Orgrimmar | Undercity | `transport-take 164871 0` |
| Undercity | Orgrimmar | `transport-take 164871 1` |

The command waits for any active movement restriction to clear, walks to the
pier, waits for the transport to dock and walks across the gangway. It follows the server's passenger state during the map
change and continues to the pier at the destination. The default timeout is
600 seconds and includes walking, waiting and sailing. Set it with
`timeout=SECONDS`. Follow `transport_ride_progress` for boarding
and map changes and `transport_ride_result` for the final position.

The Maiden's Fancy and The Thundercaller have built-in gangway paths at both
stops. `travel-route` can include those routes when the transport bundle is
available. The `legs` array describes each planned crossing. A transport leg
includes the entry, both dock nodes and an estimated duration.
`travel-to` follows a transport leg through disembarkation before continuing
on the destination map. `transports` lists additional routes and schedules.

## Live check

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

With both data bundles active, the planner selected the Ratchet ferry for a
point beyond the Booty Bay pier. One command completed the ride and walked to
the requested point. The same build also planned and completed the two portal
crossings from Darnassus through the Blasted Lands into Outland.
