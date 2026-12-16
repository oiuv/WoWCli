# Immolate

Apply or refresh your Destruction Warlock's Immolate on an enemy. The
result separates the initial hit from the damage-over-time effect.
`status` shows your remaining aura durations on the target. A false
`aura_baseline_received` means the realm has yet to send a full aura list.

```text
immolate status @target
immolate @target preview=1
immolate @target
immolate @target wait=4
```

Preview checks range, cost, and the currently active form of the spell.
Use `wait=SECONDS` to watch for periodic hits after the cast. Each hit
includes the target, amount, and critical flag from the combat log.

With [Fire and Brimstone](fire-and-brimstone.md) active, the same command
previews the visible enemies within the area and casts the area version.
The result lists the direct hits and newly applied or refreshed effects
by target. When [Havoc](havoc.md) copies a normal cast, the main and
copied effects are reported individually.

An aura counts as confirmed only when its update belongs to your caster.
`unconfirmed_hit_guids` lists targets the cast hit but for which no new
or refreshed effect was confirmed during the timeout.

## Live check

Two ordinary Destruction Warlocks used the same enemy on a local build
18414 realm. The query separated their Immolate effects by caster. The
first cast recorded an initial hit and a later periodic hit. Recasting
extended the remaining duration.

Havoc refreshed Immolate on the primary enemy and applied it on the
marked enemy. The Fire and Brimstone variant cost one Ember and applied
Immolate to two enemies and produced periodic damage receipts. A following
Rain of Fire still produced its own damage receipts.
