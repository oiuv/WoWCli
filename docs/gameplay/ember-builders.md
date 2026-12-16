# Conflagrate and Incinerate

Use these Destruction Warlock spells to build Burning Embers for
[Chaos Bolt](chaos-bolt.md) and [Shadowburn](shadowburn.md).

```text
conflagrate @target preview=1
conflagrate @target
incinerate @target preview=1
incinerate @target
```

Conflagrate has two charges on a shared recharge timer. It grants
Backdraft and can slow a target with Immolate. Glyph of Conflagrate
lets you apply the slow without Immolate. Incinerate benefits from
available Backdraft and normally consumes one Backdraft charge.

Both commands report direct damage, critical hits, observed Backdraft
charges, and the net Ember balance change during the cast. Burning
Embers can gain additional units from other effects during the same
window. One full Ember is 10 units.

With [Fire and Brimstone](fire-and-brimstone.md) active, the same commands
show the area variant and its Ember cost. Their results include the actual
damage receipts from the enemies hit.

## Live check

On a local build 18414 realm, an ordinary Destruction Warlock spent one
Conflagrate charge, gained three Backdraft charges, and gained one Ember
unit on a noncritical hit. Incinerate took 1.4 seconds and consumed one
Backdraft charge. A separate Conflagrate critical hit gained two Ember units.
The slow applied with Immolate and, after equipping Glyph of Conflagrate,
also applied to a target without Immolate.

Each Fire and Brimstone variant damaged three enemies in the same session.
Area Conflagrate cost 10 Ember units. Backdraft reduced the observed area
Incinerate cost to seven units before the gain from hits. Chaos Bolt still
recorded a critical hit with a 2.1-second Backdraft cast.
