# Shadowburn

Use Shadowburn as a Destruction Warlock against a PvE enemy below 20% health.
It spends one Burning Ember. The client checks the observed target health,
range, and ember balance. The realm can still reject the cast when the
target heals, moves, or otherwise changes before the request arrives. Use `face-target`
first if your character is facing away.

```text
shadowburn @target preview=1
shadowburn @target
```

A target that survives the five-second Shadowburn mark returns 15% of maximum
mana when the mark expires. A kill that yields experience or honor during
the mark grants two Burning Embers, subject to the resource cap.

The result includes the cast receipt, damage on the selected enemy, seen
deaths, and the `mana_return` combat event when the realm sends it. Ember
values are in tenths. `ember_units_after_cost` comes from the cast receipt.
`ember_units_gained_after_cost` compares that value with the later balance.
`mana_delta` is the observed net change, which also includes passive recovery
and resource caps. With Havoc, the command can see more than one target's
death. Read `primary_hit` to check the selected enemy independently of the
copied cast. The resource totals belong to the caster.

| Status | Meaning |
| --- | --- |
| `ember_gain_observed` | A hit target died and the expected capped ember gain was observed. |
| `mana_return_observed` | The realm sent the Shadowburn mana return. |
| `mana_and_ember_gain_observed` | Both resource outcomes were observed in the same cast. |
| `death_refund_unconfirmed` | A hit target died without an observed ember gain. |
| `followup_unconfirmed` | The observation ended without either resource outcome. |

The total cast and observation timeout is eight seconds by default. Use
`timeout=SECONDS` to change it. The preview sends no cast.

## Live check

On a local build 18414 realm, a normal Destruction Warlock spent one Ember
per cast. A surviving enemy returned 45,000 mana five seconds after the
mark landed. A qualifying enemy killed by Shadowburn returned two Embers.
With Havoc on a second enemy, one cast killed that enemy while the primary
survived. The client observed both the two-Ember gain and the mana return.
The preview also stopped a cast above the health threshold and one with
insufficient Embers.
