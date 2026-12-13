# Return to the roof of Acherus

On the Eastern Kingdoms map (0), the roof pads send you to four
wings of the Heart of Acherus. To get back, walk to the open balcony
and fly to the roof. The client plans both legs in one command.

This route needs a flying mount and permission to fly in the Eastern
Kingdoms. Check your collection with `mounts`. Use the
[floor pads](../travel.md#acherus-in-the-eastern-plaguelands) to reach
the Heart from the lower hall. The death knight starting area on map
609 has [its own routes](../travel.md#acherus-floor-transfers).

## Leave the roof

From the center of the roof, choose one wing. The final coordinates
are the landing point. WoWCli walks to the corresponding pad.

| Wing | Trigger | Command | Walk back to the balcony |
| --- | --- | --- | ---: |
| West | 5128 | `travel-to 0 2472.67,-5530.10,420.642` | 140 yd |
| South | 5130 | `travel-to 0 2397.37,-5581.06,420.643` | 73 yd |
| North | 5132 | `travel-to 0 2522.45,-5605.7,420.642` | 136 yd |
| East | 5134 | `travel-to 0 2448.02,-5655.82,420.643` | 67 yd |

## Preview and return

```text
mounts
fly-route 0 2462.76,-5598.19
fly-travel 0 2462.76,-5598.19 mount=32235 timeout=100
fly-state
```

The example uses Golden Gryphon. For a character who knows Tawny
Wind Rider, use `mount=32243`. If already mounted with flight permission,
omit the mount option.

Check `flight_plan.status` for `planned`. From a wing, `ground_distance`
estimates the walk in yards. `ground_takeoff` gives the launch point on
the balcony near `2396.04,-5644.04`. The preview leaves the character
in place. The trip uses a complete ground path, checks the ascent and
landing against static collision, then summons the mount outside and
replans from the actual takeoff point.

- `not_mounted` means you need a mount. If `mount_result.status` is
  `not_known`, check the spell ID against `mounts`.
- `launch_unreachable` means the character could not get to the balcony.
  Check [navigation data](../../README.md#prepare-navigation-data).
- `landed` reports the end of the flight. Check the map and height in
  `fly-state`. The roof is near Z=550.22. The four wings are near Z=421.
  On an interruption, check your position before retrying.

The [four original return triggers](../travel.md#one-way-passages)
sit inside a sealed space in the extracted model. This route reaches their
shared destination without entering that space.

## Live check

On an isolated 18414 realm, the fixture supplied flying skills and
mount spells to four ordinary characters. Each started in a different
wing. A preview and two attempts with a missing or unknown mount left
each character in place. All four completed the walk and flight in
42–53 seconds, landing at `2462.76,-5598.19,550.577`.

From the roof each rider took a different pad from the table. The realm
confirmed all four transfers. The riders kept their flight permission,
then returned using `fly-travel 0 2462.76,-5598.19`. Each saw the other
three at the landing point. The realm restored all four to the same roof
coordinates after logout and relog.
