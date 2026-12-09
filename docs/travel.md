# Cross-map travel

Export area-trigger destinations from an offline 18414 `world.sql` or a ZIP
containing it. Use the world data that matches your realm.

```powershell
python -m wowcli data travel-portals "C:\path\world-database.zip" --output data/travel-portals.json
```

Put `travel-portals.json` beside `dbc/` in the active WoWCli data directory.
The export provides destination coordinates. `AreaTrigger.dbc` gives the
entrance geometry. Ground movement uses the extracted `mmaps/`.

`travel-route MAP_ID [X,Y,Z]` returns a route without moving. It prefers fewer
portals, then shorter estimated ground approaches. `travel-to MAP_ID [X,Y,Z]`
walks to each entrance and recalculates after the realm places the character
on the next map. Give X, Y and Z as one comma-separated argument to also walk
to a point on the destination map.

```text
travel-route 530
travel-to 530 timeout=180
```

The command includes an overall timeout in seconds. It uses complete ground
paths to reach entrances, tries other routes when an entrance is unreachable,
and reports an arrival only after the corresponding map change. Inspect
`travel_result` for the actual map and position. The realm applies its usual
level, quest, group and instance-entry rules.

## Live check

An ordinary level 90 character on an isolated 5.4.8 realm walked through
the Dark Portal to Outland and back. In a second route, one command walked
from Scarlet Halls through Tirisfal Glades to Scarlet Monastery, received
both world arrivals, and walked to the requested coordinates inside the
destination. The fixture placed the character near each route's starting
portal before the client issued any travel command.
