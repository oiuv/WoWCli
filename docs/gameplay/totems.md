# Shaman totems

Use `spellbook Totem` to find learned spells. Cast one and run `totems` to
see the slots reported for your character. A list entry includes the summon
GUID, creating spell, advertised duration, estimated remaining milliseconds
and the position when visible. The command only tracks your own summons.

```text
cast-confirm 3599
totems
```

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
