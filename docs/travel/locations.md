# Map coordinates and exploration

Start with `location` to see your current world position and the zone
coordinates used in walkthroughs. Use `map-zones` to find the zone ID for
a place, then translate a pin with `map-point`.

```text
location
map-zones Elwynn Forest
map-point 12 42.9,65.6
```

## Save personal places

Start the client with `--play-notes FILE` and reuse the same file after login.

```text
place save "Goldshire Halt"
place list
place show "Goldshire Halt"
place go "Goldshire Halt"
place go "Goldshire Halt" confirm=1
```

Save while standing at the intended location. The record keeps the exact
world coordinates and map for this character. The first `go` previews the
route. `confirm=1` uses ordinary ground navigation on the same map and
the existing travel planner across maps. Check the resulting `goto_result`
or `travel_result` event for arrival or a route failure. Use `replace=1`
with `save` to update a place, or `place delete NAME` to remove it.

## Minimap vignettes

Run `vignettes` to list the realm's current markers for rare creatures,
objects and events, nearest first. Filter by name or vignette ID.

```text
vignettes
vignettes Bufo
vignettes 81
```

Each marker has a world `position` in yards. Its `guid` belongs to the
marker. Use `nearby` to identify a creature or object before interacting.
The realm sends `vignette_update` when markers appear, move or disappear.
Changing maps clears old markers. An empty list only describes the hints
the realm has sent to your character.

Names come from `Vignette.db2`. Without that file you can still list and
filter by ID. To look up a name offline run
`python -m wowcli data lookup vignette 81`.

On a local 18414 realm, Bufo and Emerald Gander matched the names
and positions of moving creatures on the Timeless Isle. Despawning
a test creature removed its marker. A long teleport on the same map
left the previous marker over 1,000 yards away without a removal
notice. Treat the position as a hint and check `nearby` on arrival.

## Read your position

`location` returns the physical `map_id`, your world `position` in yards,
the zone ID and name, and `percent` in horizontal, vertical order. For
example, a pin near the center of a zone reads `[50, 50]`. The physical
map ID, zone ID and chart record (`world_map_area_id`) are separate IDs.

The realm supplies the zone when it initializes the map's world states.
If no zone has arrived, the client can use the outdoor terrain grid and
`AreaTable.dbc` to infer a zone. Check `zone_source` for `realm` or `terrain`.
The `terrain_area` is the outdoor area at that horizontal position.
Buildings, caves, different floors and phasing can override it in game.
If no chart covers your position, `percent` is null.

## Check your phase

When a quest target seems to be missing, compare `location` before and
after a quest step. Check `phase_shift.phase_ids` and repeat `nearby` at
the same position. The realm can omit the default phase 169. An empty
list only describes the IDs sent to this client.

Each `phase_shift` event replaces the previous snapshot for this character.
The value in `location` is null until the first update after login or
a map transfer. `terrain_swaps`, `inactive_terrain_swaps` and
`world_map_area_ids` report the terrain and map display overrides.
Keep using `map_id` for the character's physical map.

## Identify nearby players

Run `nearby 30 kind=player limit=5` to list the five closest visible
players within 30 yards, even outside your group. The client requests
missing player names only for the selected rows. A later `nearby` scan
reuses cached names. When a name is unavailable, `name` stays null.
Use the character's `guid` for commands that accept it.

## Find living targets or corpses

```text
nearby 100 kind=unit entry=3098 alive=1 limit=1
nearby 30 kind=unit entry=3098 alive=0
nearby 40 kind=player alive=0
```

Use `alive=1` for living units or players and `alive=0` for dead ones,
including released players with the ghost flag. With no `kind`, either
filter searches both units and players. A corpse can be visible after
someone else claimed its loot. Check `loot-nearby` for loot sources.

The client applies the filter before counting matches and limiting
results. NPC and game object names are requested together for the selected
rows. A missing name remains null. Positions, health and flags describe
the same observation made before waiting for names.

On the isolated realm, a warrior found 33 living Mottled Boars, killed
the nearest one, then found its GUID in the dead results with zero
health. The living count fell to 32. A separate Stormwind scan returned
all 40 requested names from 32 distinct templates.

## Find a creature by reaction

Run `nearby 60 reaction=hostile` to find creatures with a hostile
reaction toward your character. Spell and attack decisions can also
use the reaction and visible flags in `target-state`. See
[creature reactions](../gameplay/casting.md#check-a-creatures-reaction)
for the supported filters and reputation rules.

## Find a unit by aura

```text
nearby 95 kind=unit entry=10556 aura=17743 limit=1
nearby 40 kind=player without-aura=6673
```

The first command finds the nearest visible sleeping peon. Use its
`position` to approach it and its `guid` to select the same individual.
For [Lazy Peons](../gameplay/quest-items.md#check-an-item-received-on-acceptance)
use `quest-use 25134 @target` within range. The second command finds nearby
players known to lack Battle Shout.

Filtering runs before `limit`. The `matched` count covers all matching
units in range. Each selected row includes `matching_auras` and
`aura_baseline_received`. An observed spell is enough to match `aura`.
For `without-aura`, WoWCli needs a full list followed by any updates.
The realm sometimes omits an empty list. Units without a known answer
are counted under `aura_filter.unknown` and excluded from both searches.

On the local realm the first scan found one sleeper 86.4 yards away
among three visible peons. The quest item hit that GUID, the objective
advanced to 1/4 and the next scan found no sleepers. A separate scan
found Battle Shout on one of two nearby players. The other matched
`without-aura=6673`.

## Convert a guide's coordinates

- `map-zones` lists charted zones on the current physical map.
  `map-zones NAME_OR_ID` searches all physical maps by localized
  name or zone ID.
- `map-point ZONE_ID X,Y [map=ID]` accepts two percentages from 0 to 100.
  For a zone with multiple physical maps, the command prefers the current
  one and lists choices when it needs a map ID.
- Check `map_id`, `world_xy` and the estimated outdoor `terrain_z` in
  `map_point`. A missing terrain height is null. A pin may be over water,
  a roof or a terrain hole. The command leaves the character in place.
  Use [walking](../travel.md#walk-to-coordinates) for a reachable point.

The conversion uses the build 18414 `WorldMapArea.dbc` bounds. Horizontal
percentages follow world Y and vertical percentages follow world X.
Zone names use `AreaTable.dbc`. The outdoor area and elevation use
the extracted `maps/` tiles. See [data setup](../../README.md#prepare-navigation-data).

## Walk to a guide's coordinates

Use the zone ID from `map-zones` and the horizontal and vertical percentages
from a walkthrough. Preview the route before setting off.

```text
map-go 12 42.9,65.6 preview=1
map-go 12 42.9,65.6
```

Read `map_go` for the converted pin, world destination, and result. A
`route_available` preview reports the path length and endpoint while the
character stays in place. `arrived` means the character walked within
the requested horizontal range, three yards by default, with an elevation
difference of at most four yards. Use `range=YARDS` to adjust the horizontal range.

The command uses the outdoor terrain elevation for the pin. Use `z=HEIGHT`
if you know a different world elevation, for example for a cave or a floor
inside a building. A missing terrain height returns `terrain_unavailable`.
A mesh route that cannot reach the pin returns `no_path` with the reason.
If the destination is on another map, `wrong_map` leaves the character in
place and `pin.map_id` identifies the destination map.

Preview defaults to 12 seconds. Walking defaults to 180 seconds. Use
`timeout=SECONDS` to adjust the limit.

On the isolated 18414 realm, an ordinary player in Elwynn Forest previewed
a 24-yard route to a pin at `42.1056421,65.9478181` and walked to within
three yards of it. A new preview reported `in_range`. Selecting a pin on
Kalimdor returned `wrong_map` and left the character in place.

## Check exploration progress

```text
exploration
exploration 12 missing=1
area-info 87
exploration 616 chart=683
```

`exploration` reads the active character's exploration flags and the
regional sections in `WorldMapOverlay.dbc`. With no arguments it uses your
current zone. To check another zone, supply a zone ID from `map-zones`
and, if necessary, `map=ID` for the physical map.

Each `overlays` entry lists the areas that can reveal it. Visiting any
one of these areas can uncover the section. Check each area's `explored`
flag or use `area-info AREA_ID` to see whether this character has the
specific flag. The area ID in an [exploration notification](../gameplay/character-sheet.md#experience-and-level-gains)
works here too.

- `missing=1` lists only sections known to be hidden. The counts still
  describe the whole chart. Sections with missing area data count as
  `unknown` when none of their known areas have been explored.
- Some zones use different charts in different phases. The first chart
  in `available_charts` is the default. Specify `chart=ID` for another
  version. Check `world_map_area_id` in the reply.
- `no_overlays` means the chart defines no revealable sections. Use
  `area-info` to check an individual flag in a city or starting area.

## Scout with a spell

Use `nearby 40` to list objects within 40 yards of the character. Add
`kind=unit`, `kind=player`, `kind=go` or `kind=area-trigger` to narrow the
results. Use `entry=ID` to filter by template and `limit=N` to change the
maximum number of rows.

A hunter with Eagle Eye (6197) or a shaman with Far Sight (6196) can
look around a remote point on the same map. For example, from outdoors
in Elwynn Forest, scout the area outside Northshire Abbey.

```text
cast-confirm 6197 at=-8914.57,-133.909,80.538
nearby 30 from=focus kind=unit
nearby 30 from=focus kind=player
cast-stop 6197
nearby 30
```

A priest with Mind Vision (2096) can look through a visible unit.
The focus moves with that unit. Use a party reference or a visible GUID.

```text
cast-confirm 2096 @party1
nearby 30 from=focus
cast-stop 2096
```

During the channel the realm updates visibility around the focus.
`from=focus` measures `distance` from the focus position. Check
`player_distance` for the distance from your character before planning a
move or interaction. `from=player` is the default. Both views use the
objects currently visible to the client. End the channel to restore local
visibility.

Check `status` on focus queries. `observed` includes the confirmed
`focus_guid`, `spell_id` and position. `position_source` is `spell_focus`
for a remote point and `unit_focus` for Mind Vision. `no_focus` means
there is no active scouting channel. `unconfirmed` means the client is
still waiting for the focus object or a matching channel target. Both return
`matched: null`. Only `matched: 0` indicates
a scan with no matches.

## Live check

On an isolated 5.4.8 realm, the same character saw seven phase IDs in
Western Plaguelands and an empty list on returning to Stormwind on map 0.
A trip from Durotar to Stormwind, Pandaria and back to Durotar showed
terrain swaps `[719]`, `[736]`, `[971, 972, 1076]` and `[719]` in order.
At Stormwind Harbor the test fixture added quest 14482. Phase 192 appeared.
The player used `abandon 14482` and the list cleared at the same position.

A hunter and a shaman scouted each other's positions 579.02 yards apart.
Each saw the other at the spell's center and stayed at the original
coordinates. Stopping either channel restored the local view. The
hunter also regained the local view after the full 60-second channel.

A priest used Mind Vision on a teammate and a nearby NPC. The focus
followed the teammate when they moved. The priest stayed at the original
position and stopping either channel cleared the focus.

Two ordinary characters on an isolated build 18414 realm reported their
positions in Goldshire, Stormwind City and Dawn's Blossom. Converting
the displayed percentages back to world X and Y placed all three pins
within 0.002 yards of the starting coordinates. The character in Goldshire
walked to the converted pin at `43.5,65.8` with a two-yard tolerance and
stopped about 1.31 horizontal yards from the pin. The zone changed from 1519
to 5785 and back to 1519 during a separate cross-map check.

The Elwynn Forest chart first showed three of 15 sections revealed.
Walking from Goldshire to Crystal Lake marked area 18 as explored and revealed
section 131. After relogging, the fourth section remained visible.
Reaching Fargodeep Mine revealed sections 124 and 126. Area 57 was
explored and area 63, the Stonefield Farm, remained unexplored.

On this data set, zone 6006 references area 6374, which is missing
from `AreaTable.dbc`. Section 3336 is therefore unknown. The two charts
for zone 616 reported 21 and 23 sections respectively.
