# Death and corpse recovery

Use these commands in an ordinary player session.

| Command | Result |
| --- | --- |
| `death-state` | Shows whether the character is alive, dead, or a ghost. Also shows the observed graveyard, corpse distance, and remaining reclaim delay when available. |
| `death-recap [seconds=1..30] [limit=0..100]` | Review incoming damage, healing and lethal-hit evidence from the last observed death. |
| `self-res [SPELL_ID]` | Inspect the current self-resurrection offer. Supply its spell ID to use it before releasing. |
| `release-spirit` | Releases a dead character and waits for the realm to mark it as a ghost. |
| `graveyard-return` | As a ghost, return to the graveyard selected by the realm. The character normally remains a ghost. |
| `corpse-location` | Queries the realm for the corpse. The reply includes coordinates and both map IDs. For an instance corpse, the displayed map can be the entrance map. |
| `corpse-return [via=water] [timeout=SECONDS]` | As a ghost, uses normal path movement to reach reclaim range on the same map. A corpse on another map is reported with its location. |
| `corpse-return via=entrance [preview=1] [timeout=SECONDS]` | [Preview a dungeon entrance or walk through it](#return-through-an-instance-entrance) and check for resurrection. |
| `corpse-reclaim` | Requests resurrection in range after the reported delay has elapsed. It returns `resurrected` when the character is observed alive. |

Use `nearby 60 kind=player` to check visible teammates. A released player
can have one hit point. The player flag sets `ghost: true` and
`alive: false` even at that health. Before spirit release a dead player's
`ghost` flag is false. For your own character, use `death-state`.

After releasing, run `corpse-location` and `corpse-return`. If `corpse-reclaim`
reports `waiting`, use `reclaim_remaining_ms` to decide when to retry. If the
realm has sent no timer, that field is null. A zero-delay notification is
shown as 0, including the empty form sent by some 18414 realms. The commands
use the realm's 39-yard reclaim radius. For an alternate resurrection path,
use the existing `spirit-healer [ENTRY]` command.

In [Battle on the High Seas](../instances/scenarios.md#battle-on-the-high-seas),
`corpse-return` reports `no_path` if the deck ends before the corpse.

### Returning across the water

In **Battle on the High Seas** (map `1099`), a ghost on the distant
graveyard ship can reach a body near the starting ship's net. Use the
following sequence when the ordinary deck route reports `no_path`.

```text
corpse-location
corpse-return via=water timeout=90
corpse-reclaim
```

Check for `in_range` before reclaiming. The route uses the water walking
granted to a released ghost. It checks the jump and the sea surface
against the extracted maps and collision models before leaving the deck.
`corpse_return_progress` reports `on_water` after landing. The route
passes the middle ship and ends beside net `216076`. A body outside
reclaim range of that net reports `water_route_unavailable`.

On a local Horde run of scenario `654`, one ghost went from 303.48 to
21.82 yards from the body in 36.52 seconds. A second ghost timed out
192.1 yards away. Repeating the same command resumed from the water.
Both received `resurrected` after `corpse-reclaim`.

## Return through an instance entrance

If `corpse-return` reports `corpse_on_other_map`, compare the marker map
with the actual corpse map. When a ghost is on the marker map, try a
direct walk-in entrance.

```text
corpse-return via=entrance preview=1
corpse-return via=entrance timeout=120
death-state
```

Both calls query the corpse again. A preview with `route_available`
shows the pin in `marker_position` and the selected doorway in
`entrance.trigger_id`, `entrance.walk_to` and `entrance.to_map_id`.
It leaves the character in place. The pin can be on the surface above
an underground door. WoWCli checks for a complete walking path into
the actual trigger on the current map. It skips spell portals, jumps
and connections that require intermediate maps.

The second call walks to the entrance. Wait for `resurrected` before
resuming play. This requires both arrival on the corpse map and a living
character. The realm handles revival there. A separate `corpse-reclaim`
is unnecessary. If the door is absent, unreachable or refused, check
`status` and `entrance`. An arrival with no observed revival returns
`resurrection_unconfirmed`. Check `death-state` before planning a retry.

On the local realm, a ghost rejoined at each outdoor graveyard and
entered the Stockade (trigger 101, map 34) and the Deadmines (trigger
78, map 36). Each preview left the ghost in place. The Deadmines marker
was at Z 60.14. The mesh stopped before the center of the door but a
complete route reached the inside edge at Z 24.77. Both runs ended with
a living character and a fresh `corpse-location` reporting `not_found`.

## Track spirit release

Use `death-state` before releasing. While dead, `auto_release.timer_visible`
reports the realm's release timer flag. A client that saw the character die
estimates `estimated_remaining_ms` from the six-minute outdoor timer, pausing
while the flag is off. The estimate is null when timing is unavailable.
`auto_release` itself is null for a living character or a ghost.
`reclaim_remaining_ms` is the separate wait for recovering a corpse.

`spirit_release_started` records the character's map and last position when
the realm begins release. `request_age_ms` measures time since a local
release request, or null when no request was observed. The event alone
does not establish that a ghost was created. Check `state` and
`graveyard` for the outcome and `corpse-location` for the body.
`last_spirit_release` keeps that event with an `age_ms` across resurrections
in the same character session.

On the isolated realm, the client observed an outdoor death in Goldshire.
The character became a ghost at about six minutes without a release request.
The body was 172 yards from the graveyard. The realm sent a new 30-second
reclaim delay at release, even though the earlier delay had reached zero.
Another character released manually, walked back from 165 yards away
and recovered. Inside the Stockade the timer flag was off and manual
release recorded map 34 before the transfer to Stormwind on map 0.

## Check durability after death

```text
death-state
repair-list
inventory-state
```

The `death_durability` event reports the realm's percentage and the map
where the notice arrived. In `death-state`, `last_durability_notice` also
shows the age in milliseconds. It is null before the first notice in a
character session. A later death can occur without a new notice.

A `reported_percent` of zero can accompany real equipment damage.
Check [repair-list](../items/equipment.md#repairs) for damaged items and compare
`inventory-state` before and after a fight to see which slots changed.

## Answer a resurrection request

Use `res-accept preview=1` to inspect a resurrection offer. Accept with
`res-accept wait=8` to confirm when you are alive, or decline with
`res-accept decline`. See [Resurrect a teammate](party-resurrection.md)
for the caster's workflow and the offer events.

## Resurrect in place

Before releasing your spirit, check `death-state` or run `self-res`.
If the realm offers a spell, the preview returns `available` with
`self_res_spell_id`. Use that exact ID to confirm. For example, a
Soulstone can offer spell 3026.

```text
self-res
self-res 3026
```

`self_res_result` reports `spell_changed` for a different offer,
`unavailable` for no offer, or `ghost` after release. None of those
states sends a resurrection request. The client checks the ID locally.
The realm chooses the current spell when it processes the request.
Only a return to life confirms `resurrected`. After `unconfirmed`,
inspect `death-state` before deciding how to proceed.

On an isolated realm, an operator applied Soulstone and set up a death.
An ordinary character saw spell 3026, rejected a mismatched ID, then
revived at the same position with 89,446 of 149,077 health. A second
character could neither use the spell as a ghost nor request it on
a later death without a Soulstone.

## Recover a living character stuck in terrain

Run `unstuck` to check whether the current character can try the realm's
built-in recovery spell (7355). The preview reports the current map and
position. Use `unstuck confirm=1` when you are ready to leave that location.

```text
unstuck
unstuck confirm=1 timeout=25
```

The realm chooses the destination. On this server the spell normally
returns the character to their starting location, according to race,
class and quest progress. `unstuck_result` reports `arrived` after a fresh
server teleport reply, along with the actual destination and any observed
Hearthstone cooldown. `arrival_unconfirmed` means the spell executed and
the client saw no new landing before the timeout. The realm's recovery
setting can affect whether a cast moves the character.

The spell is available outside combat. Use [`graveyard-return`](#return-to-a-graveyard)
if you are already a ghost.

On 2026-12-15, two ordinary human characters previewed recovery and
stayed at their original positions. The recoveries produced a same-map
arrival from the Stormwind coast and a cross-map arrival from Kalimdor.
Both reached the Northshire starting point. Their Hearthstones were bound
in Goldshire. A normal logout saved both Northshire positions on the realm.

## Return to a graveyard

If you get stuck as a ghost, use `graveyard-return`. The realm picks a
graveyard for your current location. To walk back to your body instead,
use `corpse-return`.

`graveyard_return_result` reports `returned` only after a fresh graveyard
marker and a completed teleport agree with the character's map and position
within two yards. Check `death-state` and `location` after `unconfirmed`.
If the realm revives the character automatically, the result is
`resurrected`. The command leaves living and unreleased characters alone.

An isolated 18414 test used an operator to set up a death in Stormwind.
An ordinary character released, walked 36.76 yards and requested a return.
The realm selected a different graveyard. The distance to the body went
from 332.18 to 576.51 yards. After relogging as a ghost, a second walk
and return succeeded in Elwynn Forest. Repeating the command there also
confirmed the same graveyard. The character walked back to the body
and reclaimed it at 29.60 yards after another login.

## Battleground resurrection

Run `bg-resurrect [timeout=SECONDS]` in a battleground after dying.
The command releases the spirit if needed, approaches the nearest friendly
spirit guide and joins the resurrection wave. It reports the realm's
countdown in `battleground_revive_timer` and confirms the queue when the
realm sends a new Waiting to Resurrect aura. If the aura is still pending,
it reports `battleground_revive_requested` and waits for the wave.
The final `battleground_revive_result` reports
`resurrected` once the character is alive.

The default budget is 60 seconds. If a short timeout returns while the
character is queued, run the command again to wait for the existing wave.
Automatic combat uses the same battleground recovery and keeps its original
combat deadline.

## Review a death

```text
death-recap
death-recap seconds=25 limit=30
```

The recap ends at the last death observed for this character in this
session. It shows the map, position and health last seen before the death.
Incoming damage and healing appear in arrival order. The default window
covers 15 seconds and shows up to 20 events. Totals cover the observed
window even when the event list is shortened with `limit=`.

`fatal_event` appears when a nearby combat packet reports an instant kill
or positive overkill. `last_damage_event` gives the last incoming hit,
including environmental damage. Overkill and effective damage can be
unavailable for environmental packets. An event with a positive
`offset_ms` arrived shortly after the death update. The recap remains
available after spirit release or resurrection in the same session.

On the isolated 18414 realm, a warrior's recap recorded 19,834 damage
absorbed by a priest's shield. The final creature swing showed 19,278
reported damage and 10,983 overkill. A party member observed the same
hit independently. After accepting that party member's resurrection,
the warrior could still query the same damage totals and fatal event.

## Live check

After a level 90 warrior died to Galleon on an isolated 5.4.8 realm,
the notice reported 0% on map 870. The chest piece went from 55 to 50
durability, legs from 40 to 36, boots from 25 to 23 and the main hand from
40 to 36. All four readings persisted through spirit release and revival.

An ordinary Alliance character died twice to Drek'Thar in one isolated 5.4.8
Alterac Valley match. The first recovery used `bg-resurrect` and the second
used automatic recovery from `kill`. Both requests received the timer and
Waiting to Resurrect update from the same friendly guide. The realm restored
the character to full health after both waves. The client clears the old
waiting aura if the realm leaves it in place when a later death needs a new
queue entry. A test GM supplied gear and positioned the character near the
boss. The deaths and revivals used normal combat and battleground packets.

A level 1 draenei priest died in outdoor PvE. Releasing the spirit placed the
character about 1,389 yards from the corpse, and an early reclaim returned
`too_far`. After a time-limited walk and a fresh login, the same corpse was
still present 721 yards away. The next `corpse-return` reached 29.48 yards.
The realm restored 51 of 102 health after `corpse-reclaim` and subsequently
reported no corpse.

On an isolated build 18414 realm, a scenario operator triggered deaths for
ordinary test characters. An NPC kill with the PvE delay off sent two empty
notifications, at death and spirit release. The client reported 0 ms and
reclaimed the corpse immediately after walking into range, at 29.47 yards.

A separate scenario death sent the five-byte payload `00 30 75 00 00`.
At 24.38 yards the client returned `waiting` during the 30-second delay and
observed the character alive when reclaiming after it elapsed. The connection
reset after the resurrection, before logout was confirmed.
