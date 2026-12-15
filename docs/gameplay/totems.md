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

## Earthbind and Earthgrab control

```text
earth-totem place preview=1
earth-totem place
earth-totem
```

The learned Earthbind action places Earthbind or its Earthgrab talent
replacement. The preview checks the spell, cooldown and earth slot.
The totem applies control to creatures in a nominal 10-yard area around
its observed placement.

Read `earth_totem.targets` for the aura each creature received from your
totem. Earthbind reports a `slow`. Earthgrab reports `root`,
`root_lockout` and `slow` separately. The lockout prevents another
Earthgrab root on the same creature and subsequent pulses can slow it.

After the totem appears, `place` watches for the first observed slow
from Earthbind, or the first creature seen with both a root and a slow
from Earthgrab. It returns after up to five seconds by default.
Use `wait=SECONDS` to adjust that window. `place` keeps the effects
seen during the observation. Run `earth-totem` again to see only active
auras when the earth slot's latest placement used either control totem.
`effect_status=not_observed` means the placement was confirmed and no
matching aura was seen during that command.

### Earthbind and Earthgrab live check

On a local build 18414 realm, Earthbind reported a slow from its totem.
A shaman with the Earthgrab talent cast the same action and saw an enemy
receive the root and root-lockout aura, followed by the slow from the
next pulse. After dismissing either totem, the active-slot result was empty and
`earth-totem` still reported the lingering effects.

## Capacitor Totem

```text
capacitor-totem place preview=1
capacitor-totem place
capacitor-totem place wait=0
capacitor-totem
```

The preview checks the air slot, the learned spell and cooldown without
placing a totem. It reports a nominal charge time of five seconds, or
three with the Glyph of Capacitor Totem. The nominal stun radius is
eight yards around the totem. The server determines which targets are
there when Static Charge goes off.

The default placement waits up to six seconds for Static Charge.
Use `wait=0` to return after placement and query `capacitor-totem`
during the charge or after discharge. `charge_remaining_ms` comes from
the matching cast bar. `discharge` reports the server's hits and misses.
`targets` lists observed stun auras from your totem, including any seen
after it disappears. `phase=removed` means the totem left the slot and
the client observed no discharge. A discharge can occur with zero targets.

### Capacitor Totem live check

On a local build 18414 realm, an ordinary shaman saw the five-second
charge and Static Charge from the same totem GUID after it left the air slot.
A shaman with the glyph discharged about three seconds after placing the totem.
Both runs confirmed stuns on nearby creatures from their own totem.
An isolated placement discharged with no hits. Dismissing a totem during
its charge cleared the slot without a discharge.

## Windwalk Totem

```text
windwalk-totem place preview=1
windwalk-totem place
windwalk-totem
```

Learn Windwalk Totem as a Shaman talent. The preview shows the air slot,
cooldown and visible party or raid members potentially within 40 yards.
The preview measures from your current position. After placement,
distances use the totem's reported position.

Each member reports their current `protection` only when the aura
belongs to your totem. The placement result also records whether
protection was seen during the command and which known root or slow
auras were observed to disappear while it was active. Immunity events
are included when the realm reports an immune result for a known
movement effect during the observation.

Placement observes up to two seconds by default. Use
`windwalk-totem place wait=0` to return after placement, or a longer
`wait=SECONDS` to watch additional attempts. Use the bare command
before moving to see which visible group members still have the aura.

### Windwalk Totem live check

Three ordinary characters grouped on a local build 18414 realm. The
preview included the Shaman and the nearby member. The member roughly
50 yards from the totem stayed outside the preview and received no aura.
Windwalk removed Entangling Roots already on the nearby member. Two
more attempts returned `IMMUNE` while protection was active, and the
root applied again after the totem expired.

## Tremor Totem

```text
tremor-totem place preview=1
tremor-totem place
tremor-totem
```

Tremor uses the earth slot and clears eligible fear, charm and sleep effects
from group members around the totem. It can be placed while you are feared
once the cooldown allows it. Preview shows the current cooldown, visible
members potentially within 30 yards, and known removable auras. Before
placement, the preview measures from your character.

After confirmed placement, `removed_controls` lists eligible auras
observed before the cast that disappeared before their displayed duration
expired on visible group members within 30 yards of the reported totem
position. `effect_evidence=aura_removed_after_placement` identifies this
observation. The realm reports aura changes for this effect.

The default observation window is two seconds when eligible auras are
present. Use `wait=0` to return after placement or a longer
`wait=SECONDS` to keep watching those auras. The bare command shows
the current Tremor Totem in the earth slot and observed eligible effects.

### Tremor Totem live check

On an isolated build 18414 realm, a nearby creature feared the Shaman and
one party member. Preview showed both auras with more than five seconds
remaining. The Shaman placed Tremor while feared, and the command reported
both auras removed before expiry. The group member roughly 52 yards away
stayed outside the preview. The game confirmed the cooldown after
placement and the empty earth slot after expiry.
