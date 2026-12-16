# Shadowfury

Learn Shadowfury in the Warlock talent tree. This spell stuns enemies
around a ground location with a base radius of 8 yards. The ground
location can be up to 30 yards away. The base stun duration is three seconds.

```text
shadowfury on=@target preview=1
shadowfury on=@target
shadowfury at=X,Y,Z
shadowfury status
```

`on=TARGET` uses the visible unit's current position as the ground
location. A bare `shadowfury` targets the ground beneath you. Preview
lists nearby visible candidates and checks cooldown without sending a
cast. The preview checks the radius with each creature's combat reach.
Refresh the preview after enemies move.

Read `stunned` for the Warlock's confirmed auras and their remaining
time. The cast result also includes the realm's misses, such as immune
targets, and any hit GUIDs for which the client has yet to confirm a
stun. Run `shadowfury status` to check which visible enemies still have
your stun.

## Live check

An ordinary Warlock learned Shadowfury on a local build 18414 realm.
Both a unit-centered cast and a coordinate cast stunned six creatures
and reported one immune creature. The stun status cleared after three
seconds. After the client reported the estimated cooldown, the next
cast succeeded when that cooldown ended.
