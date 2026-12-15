# Demonic Circle

[All guides](../README.md#travel) · [Travel commands](../travel.md)

A warlock who knows Demonic Circle can place one circle and teleport back to
it while nearby. A successful new placement replaces the previous circle.

```text
demonic-circle place preview=1
demonic-circle place
demonic-circle
demonic-circle teleport preview=1
demonic-circle teleport
```

`demonic-circle` reads the current character's visible circle, including its
GUID, position and distance. `ready` means the realm's range aura is active.
`out_of_range` means you are beyond 40 yards. Move nearer if the circle is
out of range or has left your view. `waiting_for_range_aura` means the circle
is in range but the client has yet to observe the realm's readiness aura.

`preview=1` checks the action without casting. `placed` confirms the realm
created an owned circle. `arrived` confirms a fresh same-map teleport to that
circle. A completed spell without its object or movement has a separate
unconfirmed result. The timeout covers the spell and confirmation and defaults
to 15 seconds.

## Live check

An ordinary warlock placed a circle in Goldshire. At 49.8 yards the
client reported out of range without casting. The warlock walked back
within range and teleported from 22.3 yards away, landing at the circle.
Placing another circle while standing elsewhere replaced the first.
