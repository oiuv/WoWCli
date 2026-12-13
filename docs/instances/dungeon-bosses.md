# Dungeon boss mechanics

[All guides](../README.md) · [Instances](README.md) · [Combat](../combat-state.md)

Check the [dungeon route](dungeon-travel.md) for gates and checkpoints. Use the commands below for objects and abilities during a fight.

- **Siege of Niuzao Temple**  [Commander Vo'jak's defense](#commander-vojaks-defense) · [General Pa'valak's Siege Explosives](#general-pavalaks-siege-explosives)
- **End Time**  [Echo of Baine's totems](#echo-of-baines-totems) · [Murozond's Hourglass of Time](#murozonds-hourglass-of-time)

## Commander Vo'jak's defense

At the Siege of Niuzao Temple defense platform, `vojak status` shows Yang
Ironclaw's availability, clickable Mantid Tar Kegs, visible attackable
enemies, and nearby tar puddles.

```text
vojak start
vojak pickup timeout=40
vojak status
vojak throw X,Y,Z
```

Clear the nearby Sik'thik Warden before starting the defense.
`vojak start` approaches Yang Ironclaw and selects his defense option.
`vojak pickup` approaches a keg delivered by a helper and waits for the
carrying aura. Pass a keg GUID to choose a specific visible keg.
`vojak throw` accepts ground coordinates or an enemy GUID from `vojak status`.
With an enemy GUID, it aims at that enemy's observed position at cast time.
`deployed` confirms that the carry aura ended and the server logged the
character summoning a puddle. The result includes its GUID, and subsequent
status output reports the Caustic Tar aura on affected enemies.

An ordinary mage on an isolated heroic 5.4.8 realm started the defense,
picked up two kegs delivered by the helpers, and threw one at ground
coordinates and the other at the first wave. The server logged both
puddle summons from the character and reported Caustic Tar on four
Swarmers. The fixture placed the character on the platform after
Jin'bak and adjusted health for solo verification.

## General Pa'valak's Siege Explosives

In Siege of Niuzao Temple, Pa'valak's Bulwark phase brings in sappers
that drop Siege Explosives. `pavalak status` reports the shield and the
nearby explosives, including which ones are armed or still clickable.

```text
pavalak status
pavalak pickup
pavalak throw
```

Add the explosive's GUID to `pavalak pickup` to choose a particular one.
The pickup is confirmed by the carried-explosive aura. `pavalak throw`
aims at Pa'valak's current position. Pass `X,Y,Z` to aim at another ground
point. The result reports aura consumption separately from observed
blast damage, including damage absorbed by the boss's shield.

If a visible explosive cannot be reached on foot, the pickup reports
`bomb_unreachable`. In the current LoA-Pandaria build, the native drop
can remain at the sapper's flight height.

An ordinary Frost mage in an isolated build 18414 realm picked up two
sapper drops and threw them with `pavalak throw` and a ground-targeted
`cast-confirm`. The realm recorded 400,000 and 419,999 damage absorbed by
Bulwark. The fixture assigned the drop spells a walkable destination
and raised the test character's health.

## Echo of Baine's totems

In End Time, `baine status` shows Baine's position and health, visible
clickable totems, and whether the character is carrying one. During the
encounter, use these commands to send a totem back at Baine:

```text
baine status
baine pickup timeout=35
baine throw
```

`baine pickup` waits for the nearest clickable totem, walks within reach,
and confirms the carrying aura. Add a totem GUID to choose a specific
visible totem. `baine throw` targets Baine's observed position and reports
`hit` when the combat log records the character's returned totem damaging
Baine. If the server executes the cast without a matching damage event,
the command reports `impact_unconfirmed`.

An ordinary mage on an isolated 5.4.8 realm pulled Baine, picked up the
totem that his encounter spawned, and threw it back. The server removed
the carrying aura and logged 271,570 damage to Baine from spell 101602.
The fixture placed the test character on the platform and increased the
character’s health for the solo run.

## Murozond's Hourglass of Time

During the final fight in End Time, check the visible Hourglass of Time,
Distortion Bombs and your Temporal Blast stacks with `murozond status`.
Use `murozond rewind` to approach the Hourglass and use it once.

```text
murozond status
murozond rewind timeout=20
```

The client confirms the rewind when the server reports a lower shared
charge count. The result includes the remaining charges, before and after
health and Temporal Blast stacks, and the observed bombs that disappeared.
The server can leave the starting charge count unreported, so `charges`
is `null` until a current count arrives. The command reports `no_charges`
when the server has reported zero for the active encounter. If a distant
approach reports `hourglass_unreachable`, use
`goto-path 4115,-429,122.314` to move near the Hourglass and retry.

On an isolated heroic 5.4.8 realm, an ordinary mage opened the fight,
walked to the Hourglass, and used all five rewinds. The first removed
two bombs, cleared Temporal Blast, and restored full health. Frost
Nova had returned server failure 70 before the rewind and succeeded
immediately afterward. The fixture saved both prior echoes as defeated
and increased the mage’s health for the solo test.
