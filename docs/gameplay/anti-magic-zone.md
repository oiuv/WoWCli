# Anti-Magic Zone

Learn the Anti-Magic Zone talent on your Death Knight. Place the zone at
your feet, at a visible target's position, or at explicit map coordinates.

```text
anti-magic-zone place on=@party1 preview=1
anti-magic-zone place on=@party1
anti-magic-zone place at=X,Y,Z wait=3
anti-magic-zone
```

Preview lists nearby group candidates and checks range and cooldown. A cast
reports `placed` after the realm sends your area trigger. The `zone` record
includes its position, owner, and server duration. Running the command by
itself lists your visible zones.

During the observation window, `protected` lists teammates whose fresh
protection auras arrived while they were in your zone. Each aura is applied
by the recipient. `overlapping_guids` lists players whose aura could also
belong to another visible zone. `damage` lists incoming hits observed while
a protection aura was active. Compare the same attack before and during
the zone to measure the change.

## Live check

On a local build 18414 realm, a Death Knight placed a three-second zone
under a Shaman standing 16 yards away. The area trigger appeared at the
previewed coordinates, and the Shaman received the protection aura.
The same enemy's Shadow Word: Pain dealt 495 damage per tick before and
after the zone and 297 per tick inside it. The command also recorded a
direct hit, ended its observation when the zone vanished, and reported
the cooldown on the next preview.
