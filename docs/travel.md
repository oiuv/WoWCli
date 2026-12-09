# Cross-map travel

Export area triggers and fixed clickable portals from an offline 18414
`world.sql` or a ZIP containing it. Use world data that matches your realm.

```powershell
python -m wowcli data travel-portals "C:\path\world-database.zip" --output data/travel-portals.json
```

Put `travel-portals.json` beside `dbc/` in the active WoWCli data directory.
The export provides destination coordinates and the positions of fixed portal
objects. `AreaTrigger.dbc` provides trigger geometry and `SpellEffect.dbc`
identifies teleport effects with a database destination. Ground movement uses
the extracted `mmaps/`. Re-export an existing area-trigger bundle to add portal
objects.

`travel-route MAP_ID [X,Y,Z]` returns a route without moving. It prefers fewer
portals, then shorter estimated ground approaches. `travel-to MAP_ID [X,Y,Z]`
walks to each entrance and recalculates after the realm places the character
on the next map. Give X, Y and Z as one comma-separated argument to also walk
to a point on the destination map.

```text
travel-route 530
travel-to 530 timeout=180
```

A route can combine walking through a trigger with clicking a portal. The
client approaches the portal and uses it when the expected object is visible
within five yards. Fixed portals are eligible when a direct spell has a single
cross-map destination in the matching game data.

The command includes an overall timeout in seconds. It uses complete ground
paths, tries other routes when an entrance is unreachable, and reports arrival
after the corresponding map change. Inspect `travel_result` for the actual map
and position. A clickable leg has `kind=gameobject` and includes the object
entry and spawn ID. The realm applies its usual level, quest, group and
instance-entry rules.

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
