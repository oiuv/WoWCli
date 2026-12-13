# Travel playtests

[Travel guide](../travel.md) · [All playtests](../README.md#playtests)

## Quest rides and sea voyages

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

## City elevators and the Deeprun Tram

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

## Walking through portals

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

## Alliance ships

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

## Horde zeppelins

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

## Ferries and cross-map travel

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

## Northspear and missed departures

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

## Route selection with both data files

With both data bundles active, the planner selected the Ratchet ferry for a
point beyond the Booty Bay pier. One command completed the ride and walked to
the requested point. The same build also planned and completed the two portal
crossings from Darnassus through the Blasted Lands into Outland.
