# Arena pickups and hazards

[PvP scores and status](../pvp.md) · [Queue for a match](../instances/battlegrounds.md) · [Live checks](../playtests/pvp.md)

[Arena Shadow Sight](#arena-shadow-sight) · [Dalaran Sewers](#dalaran-sewers)

## Arena Shadow Sight

```text
pvp-sight status
pvp-sight wait
pvp-sight take
pvp-sight wait north timeout=90
pvp-sight take north timeout=25
```

`pvp-sight status` and `pvp-status` (under `shadow_sight`) show the two
spawn names, observed positions, distances in yards, preparation state
and your own Shadow Sight aura. Use `north` or `south` in Nagrand,
Ruins of Lordaeron and Ring of Valor. Use `east` or `west` in Blade's
Edge, Dalaran Sewers, Tol'viron and The Tiger's Peak.

`wait` stays in place until preparation ends and a point is visible.
Its 165-second default covers the starting countdown and the first
spawn. A visible object behind closed gates can still report
`preparing` on `take`. Use `take` after `wait` to walk to the nearest
visible pickup or specify a point. The walk has a 30-second default
and keeps the selected object even if a different one appears.

The aura reveals stealth and invisibility and increases damage taken
by 5% on build 18414. `take` is an explicit action.

Read `pvp_sight_result.status`. Both triggers grant spell `34709`.
`acquired` requires a new personal aura within five yards of the
selected point. `point_unconfirmed` means the aura appeared too far
away to attribute it to that point. `already_active` leaves the
character in place. If another player takes the pickup, a disappearance
without a personal aura reports `pickup_gone`.

## Dalaran Sewers

When the realm flushes the starting pipes, WoWCli acknowledges your
knockback and follows its direction and speeds. The client uses the
extracted `vmaps/` to find the first floor on the arc. It pauses normal
walking in the air and replans from the landing. `knockback_movement`
reports `started`, `landed` or `interrupted` on a position correction.
`landing_unknown` means no floor could be verified. Check that the
matching VMAP files are installed. The same handler also covers
[spell knockbacks on dry ground](../travel/movement-forces.md#instant-knockbacks).

In a Dalaran Sewers arena, `pvp-status` includes the central waterfall
under `arena_hazards.waterfall`. Its `warning` phase means the water
curtain has appeared and collision is still off. In the `active` phase
the center blocks movement and the arena applies knockback. The
`clear` phase means the curtain and collision are both off.

`waiting_for_start` means the observed starting gates are closed.
`awaiting_objects` means the client has insufficient object updates
to identify the phase. `pvp_arena_hazard` events report changes as the
realm updates the waterfall objects.
