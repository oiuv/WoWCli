# Dungeon checkpoints and passages

[All guides](../README.md) · [Cross-map travel](../travel.md)

Use the [instance index](README.md) to find boss mechanics. Check [portal data](../travel.md#prepare-portal-data) and [preview the route](../travel.md#plan-a-route). A party member can only use a checkpoint unlocked in the current run.

- **Pandaria**  [Gate of the Setting Sun signal](#gate-of-the-setting-sun-signal) · [Gate of the Setting Sun wall routes](#gate-of-the-setting-sun-wall-routes) · [Raigonn artillery](#raigonn-artillery)
- **Cataclysm**  [End Time checkpoints](#end-time-checkpoints) · [Well of Eternity checkpoints](#well-of-eternity-checkpoints) · [Deadmines checkpoints](#deadmines-checkpoints) · [Throne of the Tides teleporters](#throne-of-the-tides-teleporters) · [The Stonecore teleporters](#the-stonecore-teleporters) · [Halls of Origination transit devices](#halls-of-origination-transit-devices) · [Vortex Pinnacle slipstreams](#vortex-pinnacle-slipstreams) · [Shadowfang Keep checkpoints](#shadowfang-keep-checkpoints)
- **Northrend**  [Culling of Stratholme crate investigation](#culling-of-stratholme-crate-investigation) · [Violet Hold event and return to the arena](#violet-hold-event-and-return-to-the-arena) · [Nexus Portal in the Oculus](#nexus-portal-in-the-oculus)

## Gate of the Setting Sun signal

Defeat Striker Ga'dok in the Gate of the Setting Sun (map 962) to unlock
Signal Flame. The `gate-signal` command walks to the flame and uses it.

```text
gate-signal status
gate-signal light
quest-journal 31363
```

`gate_signal_result` reports `lit` after the realm confirms the same-map
arrival at `1370.0,2283.6,402.328`. When Lighting the Way (31363) is
active, `quest.new_credit` records the increase observed for the flame
objective. The command reports `portal_unconfirmed` when the realm has
yet to confirm a transfer and `already_lit` if the flame is unavailable
for reuse. Add `timeout=SECONDS` to bound the point-to-point action.

On an isolated build 18414 realm, two ordinary characters approached the
flame from the same walkway. The fixture loaded separate saves from
before and after Ga'dok's defeat and gave both characters the active
quest. The first received no transfer or credit. The second received
the expected landing and changed the quest counter from 0/1 to 1/1.
The flame then reported `already_lit`, and the character walked away
from the landing with `goto-path`.

## Gate of the Setting Sun wall routes

Commander Ri'mok's defeat unlocks the two ropes down to the courtyard
in map 962. The courtyard's two return artillery launchers take players
back to the wall while the Raigonn encounter is idle. Re-export
`travel-portals.json` from the realm's world dump to include the four rides.

```text
travel-route 962 866,2316,296.264
travel-to 962 866,2316,296.264
travel-route 962 914,2304.87,364.797
travel-to 962 914,2304.87,364.797
```

The first destination is on the courtyard floor. The second is on the
wall near the western artillery landing. The route reports a
`vehicle_ride` leg with `trigger=spellclick` and a `vehicle_landing`
receipt once the character is off the vehicle and the forced movement
ends. The client then walks to the requested coordinates. An unavailable
ride can report `portal_locked` while the client looks for another route.

On an isolated build 18414 realm, an ordinary character rode both ropes
and both return launchers and continued walking after each landing.
A second ordinary character on a save before Ri'mok's defeat received
`portal_locked` for both ropes. The fixture supplied the encounter saves
and starting positions.

## Raigonn artillery

Defeat Ri'mok and engage Raigonn in the Gate of the Setting Sun.
`raigonn status` reports the carapace phase, visible targets, and which
courtyard artillery the realm currently marks as clickable.

```text
raigonn status
raigonn board
```

`raigonn board` approaches the nearest available artillery. Pass a GUID
from `raigonn status` to choose a particular launcher. `seated_on_weak_spot`
confirms the server transferred the character to the Weak Spot passenger
seat. `active_weak_spot_guid` identifies the target from the native
encounter frame, including while the unit is outside object visibility.
The server still applies spell facing rules in the passenger seat. For a
mage, `cast-confirm 1449` uses Arcane Explosion from the seat and reports
the weak spot in the spell's hit list when it connects. The phase changes
to `exposed` when the boss receives a Broken Carapace aura.

An ordinary mage on an isolated build 18414 realm pulled Raigonn, boarded
through `raigonn board`, and hit the weak spot with Arcane Explosion.
The client confirmed the passenger seat, the transition to `exposed`,
and the automatic exit when the weak spot died. The mage then defeated
Raigonn with normal combat commands and saw `defeated`. The fixture
loaded a save after Ri'mok and lowered encounter health and melee damage.

## End Time checkpoints

Re-export `travel-portals.json` to include the Time Transit Devices in
End Time (map 938). Use `gossip-open 209441 go=1` at the entrance
device to see which Dragonshrine the current instance offers. Give
`travel-to 938 X,Y,Z` the coordinates of an offered destination.
`travel-to 938 3711.59,-375.389,113.064` returns to the Entryway of Time
from a shrine's device.

| Menu option | Coordinates |
|---|---|
| Entryway of Time | `3711.59,-375.389,113.064` |
| Azure Dragonshrine | `2997.37,570.222,25.3074` |
| Emerald Dragonshrine | `2959.33,64.8018,11.46` |
| Obsidian Dragonshrine | `4343.33,1294.59,147.504` |
| Ruby Dragonshrine | `3833.33,1101.35,83.413` |
| Bronze Dragonshrine | `4042.71,-351.774,122.216` |

The devices share the instance's progression menu. Once a device has
shown its options, the current route can avoid unavailable choices
at the other devices. A route to a locked checkpoint can continue on
foot. The same-map landing is confirmed against the destination position.

An ordinary character entered heroic End Time through the native instance
entrance on an isolated 5.4.8 realm. This run offered Emerald Dragonshrine.
A route to the locked Bronze Dragonshrine read the entrance device once
and remained on foot. The character used the devices to reach Emerald
Dragonshrine and return to the Entryway of Time. The server confirmed both
same-map landings and saved the character at the entryway on logout.
The same client build also repeated the Ulduar gate and round trip.

## Well of Eternity checkpoints

Re-export `travel-portals.json` to include the Time Transit Devices in
Well of Eternity (map 939). Use `travel-route 939 X,Y,Z` to preview a leg
and `travel-to 939 X,Y,Z` to follow it. The entrance is offered immediately,
Azshara's Palace unlocks after Peroth'arn, and the Well unlocks after
Queen Azshara. The client reads the current menu before each teleport.

| Menu destination | Coordinates |
|---|---|
| Start | `3219.32,-4995.56,194.1` |
| Azshara's Palace | `3490.91,-5005.29,197.63` |
| Well of Eternity | `3062.74,-5564.3,18.13` |

The live check used ordinary characters on an isolated realm with the End
Time achievement and three instance states: fresh, Peroth'arn defeated,
and Queen Azshara defeated. It verified the three menu states, unavailable
options, and confirmed arrivals from Start to the Palace to the Well and
back to Start.

## Deadmines checkpoints

Re-export `travel-portals.json` to include the Goblin Teleporters in
Deadmines (map 36). Use `travel-route 36 X,Y,Z` to preview the route and
`travel-to 36 X,Y,Z` to follow it. Interact while out of combat. After
Glubtok, the menu offers the entrance. It also offers the deepest checkpoint
unlocked by Helix Gearbreaker, Foe Reaper 5000, or Admiral Ripsnarl. When a
later checkpoint unlocks, it replaces the previous one in the current menu.

| Destination | Unlock | Coordinates |
| --- | --- | --- |
| Entrance | Glubtok | `-64.1528,-385.99,53.192` |
| The Mast Room | Helix Gearbreaker | `-305.321,-491.292,49.232` |
| The Foundry | Foe Reaper 5000 | `-201.096,-606.05,19.3022` |
| Ironclad Cove | Admiral Ripsnarl | `-129.915,-788.898,17.3409` |

Ordinary characters on an isolated realm used fresh and prepared instance
saves to verify all five menus across normal and heroic difficulty. They
completed three round trips from the entrance and confirmed that a replaced
checkpoint remained unavailable. The test disabled creature aggro to keep
the characters out of combat while checking travel.

## Throne of the Tides teleporters

Re-export `travel-portals.json` to include the two NPC teleporters in
Throne of the Tides (map 643). Defeat Lady Naz'jar to unlock travel in both
directions on normal and heroic difficulty. `travel-route 643 X,Y,Z` previews
a `spellclick` leg. `travel-to 643 X,Y,Z` walks to the nearby teleporter,
clicks it, and waits for the server to confirm the landing.

| Destination | Coordinates |
| --- | --- |
| Upper teleporter | `-14.72,796.57,808.12` |
| Lower teleporter | `-560.25,819.19,245.28` |

Before Lady Naz'jar is defeated, the server leaves the character at the
teleporter. The result is `portal_unconfirmed` because no teleport arrived.

Ordinary characters on an isolated realm walked from the instance entrance
to the lower teleporter. A fresh copy confirmed the locked interaction.
Prepared Lady Naz'jar saves confirmed both landings on normal and heroic.
Creature aggro was disabled to isolate the travel check.

## The Stonecore teleporters

After Slabhide is defeated, the two Stonecore teleporters connect the
entrance and the passage beyond the boss. Re-export `travel-portals.json`
to include both spawns on map 725. From inside the entrance, preview the
trip and use the same commands on normal or heroic difficulty.

```text
travel-route 725 1313.197,1236.351,246.957
travel-to 725 1313.197,1236.351,246.957
travel-to 725 853.575,999.710,317.326
```

The plan includes a `spellclick` leg. A fresh instance still shows the
teleporter, but the server ignores the click. WoWCli reports
`portal_unconfirmed` if no teleport arrives in the confirmation window.

Three ordinary characters entered from Deepholm on an isolated realm.
One tested the locked entrance. The other two used prepared normal and
heroic saves and received a same-map teleport in both directions. The
test disabled creature aggro to isolate navigation.

## Halls of Origination transit devices

Re-export `travel-portals.json` to include the two menu devices and four
return devices in Halls of Origination (map 644). Run
`travel-route 644 X,Y,Z` to preview a trip and `travel-to 644 X,Y,Z` to
follow it. Both device types refuse to teleport players in combat.
When the server's combat flag is set at the device, the leg reports
`in_combat`. Retry once `state` shows `in_combat=false`.

| Destination | Required encounter | Coordinates |
| --- | --- | --- |
| Chamber of Prophecy | Temple Guardian Anhuur | `-536.372,193.001,80.238` |
| Tomb of the Earthrager | Earthrager Ptah | `-506.194,-337.028,162.363` |
| Vault of Lights | Anraphet | `-276.288,366.781,75.8439` |

The entrance and Chamber of Prophecy devices share the encounter-dependent
menu. WoWCli matches the live option text and confirms the server's teleport
position. A locked destination reports `gossip_option_unavailable` on the
shortcut leg. The entrance approach can detour around the exit trigger when
the direct mesh path crosses it.

Ordinary accounts verified the progress-dependent menu, both devices, and
all five available routes on an isolated 5.4.8 realm. The normal run used
staged boss states and the heroic run used a prepared save. The heroic
`travel-to` command entered the dungeon, walked to the device around the
exit trigger, and reached the Vault of Lights in about nine seconds.

Four other devices (`204979`) return to the Chamber of Prophecy without
a menu. Use `travel-to 644 -536.462,193.262,80.25` from either end of
the Tomb or Vault. For a trip between wings, give the final coordinates
from the table. The route can use the return device first and then the
Chamber's menu. Keep clear of enemies along the walking segments.

Ordinary characters tested the two directions between the Tomb and Vault
on isolated normal and heroic saves with the first three bosses marked
complete. All four return devices produced the expected same-map landing.
One approach ended in combat and another in death. The two far devices
were verified separately out of combat from 12 and 14 yards away.

## Vortex Pinnacle slipstreams

Re-export `travel-portals.json` to include the slipstreams in The Vortex
Pinnacle (map 657). `travel-route 657 X,Y,Z` previews the route and
`travel-to 657 X,Y,Z` follows it.

| Route | Unlock | Arrival coordinates |
| --- | --- | --- |
| Ertan platform slipstream ride | Grand Vizier Ertan | `-906.08,-176.514,665.6` |
| Altairus platform slipstream ride | Altairus | `-1193.67,472.835,634.8` |
| Entrance shortcut after Ertan | Grand Vizier Ertan | `-906.08,-176.51,674.5` |
| Entrance shortcuts after Altairus | Altairus | `-1193.67,472.83,644.86` |

A `vehicle_ride` leg interacts with the stationary slipstream and confirms
arrival after the summoned carrier takes the passenger and sets them down.
A `gossip_hello` shortcut reports the position from the realm's teleport
packet, which places the character above the platform. The first entrance
source can use either teleport position depending on progress, so its plan
lists both possibilities. Routes include an entrance shortcut once its NPC
is visible to the client.

The planner compares walkable connections between the platforms. Each
entrance shortcut uses a walkable position within interaction range of
the floating NPC. The entrance shortcuts spawn when the bosses die in the
active instance. On the tested realm, reloading a saved instance leaves the
entrance summons absent.

Ordinary player accounts verified the boarding gates, both carrier landings,
and both entrance shortcuts on an isolated 5.4.8 realm. The normal-difficulty
check used a regular-player Ertan kill and a GM-triggered Altairus kill to
set up encounter progress. A single heroic `travel-to` command covered both
carriers and the walk between platforms with both bosses already unlocked.

## Shadowfang Keep checkpoints

Re-export `travel-portals.json` to include the Haunted Stable Hand in
Shadowfang Keep (map 33). Use `travel-route 33 X,Y,Z` to preview a route
and `travel-to 33 X,Y,Z` to follow it. Speak to the Stable Hand out of
combat. The menu offers a single checkpoint based on the deepest boss
progress.

| Menu destination | Unlock | Coordinates |
| --- | --- | --- |
| The Courtyard, lower landing | Baron Ashbury | `-224.482,2199.782,79.761` |
| Dining Hall | Baron Silverlaine | `-254.083,2283.067,74.9995` |
| The Courtyard, upper landing | Commander Springvale | `-249.633,2261.914,100.89` |
| Lower Observatory | Lord Walden | `-166.63,2180.783,129.255` |

Both Courtyard menus use the same text and option number. The plan includes
both coordinates in `possible_arrivals`. If the server sends the player to
the other Courtyard landing, `alternate_landing` identifies that leg and the
client plans the remainder from the confirmed position.

On an isolated realm, ordinary characters verified the locked menu and all
four landings using normal and heroic instance saves. A separate test
disabled other creature spawns in map 33 to isolate movement. Both Courtyard
alternates reached the requested coordinates after a single teleport and
about 40 seconds of travel, including the final walk.

## Culling of Stratholme crate investigation

Enter map 595 and follow the road to Chromie at `1550.08,574.412,92.7899`.
```text
goto-path 1550.08,574.412,92.7899
gossip-open 26527
gossip-choose text="revealing the scourge plans"
culling-crates
```

Walk to each grain crate with `goto-path` and run `use-item 37888` beside it.
The spell selects the nearby crate helper. `culling-crates` reports the
server's count and whether the progress counter is displayed. The client
also emits `culling_crates` when the realm changes those fields.

| Grain crate | Coordinates |
| --- | --- |
| First | `1579.42,621.446,99.733` |
| Second | `1570.92,669.933,102.309` |
| Third | `1629.68,731.367,112.847` |
| Fourth | `1628.98,812.142,120.689` |
| Fifth | `1674.39,872.307,120.394` |

Re-export `travel-portals.json` to include Chromie's shortcut. Once the realm
reports five revealed crates, `travel-to 595 1810.29,1280.57,142.325` walks
back to Chromie and chooses her shortcut to the entrance of Stratholme.

An ordinary character on an isolated 5.4.8 realm entered through the native
portal, got the disruptor from Chromie, walked to all five crates, and took
the unlocked shortcut. The realm advanced the count from 0/5 to 5/5 and hid
the counter on completion. The fixture disabled unrelated creatures.

## Violet Hold event and return to the arena

At the lower-level Violet Hold entrance in Dalaran, use `travel-to 608`.
Inside, use these commands near Lieutenant Sinclari.

```text
violet-hold status
violet-hold start
violet-hold reenter
```

`start` walks into range, follows Sinclari's two confirmation menus and
waits for the realm to report a wave. `status` shows the last observed
wave, seal integrity percentage and whether the game's wave counter is
displayed. It also reads the main door's state when the object is visible.
The `violet_hold_progress` event carries changes to the wave and seal.

If you are outside the sealed door during the event, use `reenter`
beside Sinclari. It selects her return option and checks the same-map
teleport to the arena. Actions report their outcome in
`violet_hold_result`.

Once the event is active, `violet-hold status` lists the visible
Activation Crystals and their availability. Use `violet-hold crystal`
to approach the nearest selectable crystal. Use
`violet-hold crystal GUID` to choose a specific one from that list.

The activation result shows the defense system's reported spells,
whether the final lightning pulse was observed, and the target GUIDs
reported by the lightning casts. Activating a crystal prevents earning
Defenseless on that run.

On an isolated 5.4.8 realm, ordinary two-player groups completed this
sequence on normal and heroic difficulty. Both players entered from
Dalaran. The leader started the event, both clients read wave one and
100% seal integrity, and the player outside the closed door used
Sinclari to rejoin. The fixture placed the groups near the entrance
and disabled ordinary creature aggro.

In a separate heroic live check, an ordinary character walked to the
nearest crystal and received the defense cast sequence with no eligible
targets present. After three invaders spawned, selecting the crystal by
GUID produced a new defense system, the final pulse, and matching hit
GUIDs for all three invaders.

## Nexus Portal in the Oculus

From the entrance on the first ring, run the following commands.

```text
travel-route 578 985.33,1057.04,359.97
travel-to 578 985.33,1057.04,359.97
```

The platform is close in a straight line. The walkable route follows the
ring to the Nexus Portal (`189985`). With navigation data installed,
WoWCli approaches the device, uses it and checks for a new same-map
teleport. Both normal and heroic tests on an isolated realm reached
the scripted landing, about 3.5 yards from spell 49305's database target.
