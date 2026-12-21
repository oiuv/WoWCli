# Raid shortcuts and teleporters

[All guides](../README.md) · [Cross-map travel](../travel.md)

Start with the [raid index](README.md) or [preview the route](../travel.md#plan-a-route). Check [portal data](../travel.md#prepare-portal-data) if a device is missing and confirm the encounter state inside your instance.

[Onyxia's Lair party entry](#onyxias-lair-party-entry)

- **Pandaria**  [Throne of Thunder Ji-Kun chamber exit](#throne-of-thunder-ji-kun-chamber-exit) · [Ji-Kun feather flight](#ji-kun-feather-flight) · [Siege of Orgrimmar](#siege-of-orgrimmar)
- **Cataclysm**  [Bastion of Twilight checkpoints](#bastion-of-twilight-checkpoints) · [Firelands portals](#firelands-portals) · [Dragon Soul teleporters](#dragon-soul-teleporters)
- **Northrend**  [Ulduar checkpoints](#ulduar-checkpoints) · [Naxxramas return portals and orbs](#naxxramas-return-portals-and-orbs) · [Icecrown Citadel checkpoints](#icecrown-citadel-checkpoints) · [Icecrown Citadel Spire passage](#icecrown-citadel-spire-passage) · [The Frozen Throne](#the-frozen-throne)
- **Earlier raids**  [Molten Core attunement](#molten-core-attunement) · [Molten Core window](#molten-core-window) · [Karazhan shortcut to the Guardian's Library](#karazhan-shortcut-to-the-guardians-library) · [Black Temple checkpoint](#black-temple-checkpoint)

## Onyxia's Lair party entry

Start with a raid group near the entrance in Dustwallow Marsh. Use your
realm's portal export and navigation data.

```text
instance-preflight 249
bot-order follow wait=15
expect-event travel_result match=data.status=arrived match=data.map_id=249 -- travel-to 249
instance-regroup 249 range=50
ready-check
ready-check wait timeout=40
```

On the local 18414 realm, a level-90 test character was placed near the
entrance during setup. GM mode was off before entry. One player and four
PlayerBots crossed through trigger 2848. The player saw all four alive and
nearby on map 249, and all five returned ready. The first regroup report
stayed `recovering` while the player was still flagged in combat. Ready
answers and the combat flag are separate observations.

In a continuous play session, the same group walked to Onyxia, fought through
her air phase and killed her. The party kill log credited the mage bot with
the kill, and `kill 10184` reported one confirmed death. The realm reported
an encounter mask of zero for that save. The test realm's world export lacked
the kill-credit mapping for encounter `1084`, so the named defeat remained
unobserved in `instance-progress`.

## Throne of Thunder Ji-Kun chamber exit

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

## Ji-Kun feather flight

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

## Siege of Orgrimmar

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

## Bastion of Twilight checkpoints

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

## Firelands portals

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

## Dragon Soul teleporters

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

## Ulduar checkpoints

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

## Naxxramas return portals and orbs

In a cleared wing, use the landing in the central hub. Each of the four
wing portals and the return orb near Frostwyrm Lair lead there. From the
hub use the second destination for the orb to Frostwyrm Lair.

```text
travel-to 533 3005.74,-3434.27,304.196
travel-to 533 3498.22,-5349.36,144.969
```

For a visible first portal leading directly to the requested landing,
`travel-route` and `travel-to` report `portal_locked` with `blocked_leg`,
`go_flags` and [`interaction_blocks`](../gameplay/gossip.md) if the object is blocked.
The client checks the object again before clicking. In Naxxramas it also
stops with `in_combat` at a wing portal because the realm can clear the
selection lock when the fight starts.

The local realm tests used 10- and 25-player normal instances with prepared
progress. The fixture advanced three wings. Ordinary characters finished
the Four Horsemen fight with reduced boss health. Both runs checked the
combat stop, the military wing return and both directions of the central
orb. The same realm can leave wing portals unselectable after loading
completed saves. Use `nearby 15 kind=go` to check the current flags.

## Icecrown Citadel checkpoints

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

## Icecrown Citadel Spire passage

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

## The Frozen Throne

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

## Molten Core attunement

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

## Molten Core window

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

## Karazhan shortcut to the Guardian's Library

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

## Black Temple checkpoint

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
