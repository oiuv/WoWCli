# Shaman totems

In a persistent session, use `totems learned` to list your learned totems
with spell IDs and elemental slots. This needs build 18414 `SpellEffect.dbc`
and `SummonProperties.dbc` in your [extracted client data](../../README.md#prepare-navigation-data).

```text
totems learned
totem-place 5394 preview=1
totem-place 5394 wait=4
totems
```

`totem-place` drops the totem at its normal position near you. The preview
displays the elemental slot, the previous slot GUID when occupied, and any
known cooldown. `placed` means the realm confirmed both the cast and a
fresh totem GUID for the matching slot. `slot_current` tells you whether
that GUID is still in the slot at the end of the command. A previous GUID
describes the earlier slot occupant. Abilities such as Totemic Persistence
can keep it in the world after the slot changes.

With `wait=SECONDS`, the result also includes combat events from that GUID
and active auras still present from that source when the observation ends.
A placed totem can have no observed effects, for example when no party member
needs healing. `totems` lists the current elemental slots, the time remaining,
and positions when their objects are visible.

To recall one totem, use `totem-dismiss SLOT` with the displayed slot
number (1–4). For a script, pass the GUID from the same observation as
`totem-dismiss SLOT guid=GUID`. A previous GUID cannot dismiss a replacement
in the same slot. No request is sent for an empty, expired or unseen slot.

The `totem_dismiss` event reports `removed` when that summon leaves the
observed world, `replaced` when a new summon takes the slot, or
`unconfirmed` without evidence. Read `totems` again after a timeout.
An observed removal can also come from natural expiration.

## Live check

On an isolated 5.4.8 realm a level 90 shaman placed all four totems and
dismissed them in the order 2, 4, 3, 1. The list was empty afterward.

| Slot | Spell | Summoned object entry |
| --- | --- | --- |
| 1 | Searing Totem (3599) | 2523 |
| 2 | Earthbind Totem (2484) | 2630 |
| 3 | Healing Stream Totem (5394) | 3527 |
| 4 | Grounding Totem (8177) | 5925 |

In a separate check, Magma Totem (8190) replaced Searing Totem in slot 1.
A request with the previous GUID returned `different_totem` and left
Magma Totem intact. Using its current GUID removed it.

See the [combat guide](../combat-state.md) for casting and cooldowns.

### Placement and effects

An ordinary shaman on an isolated build 18414 realm previewed the water
slot and placed Healing Stream Totem. An independent teammate observed
the same healing events from that totem's GUID. Healing Tide Totem then
took the slot and healed the injured teammate. The old GUID returned
`different_totem`. The new GUID returned `removed`.

Spirit Link Totem occupied the air slot. Its GUID supplied the active
`98007` aura on both players and the `98021` damage and healing that
redistributed health between them.
Searing, Earthbind and Grounding Totems confirmed their fire, earth and air
slots. Both players saw an enemy hit Earthbind Totem before it disappeared
from the earth slot.
