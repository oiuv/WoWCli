# Dark Bargain

Learn Dark Bargain in the Warlock talent tree. It prevents damage for
eight seconds. Half of the prevented damage is then repaid as periodic
Shadow damage over the following eight seconds.

```text
dark-bargain preview=1
dark-bargain
dark-bargain wait=17
dark-bargain status wait=10
```

Preview checks the cooldown without casting. Use `status` to see whether
the protection or repayment aura is currently active. Add `wait` to
collect new events from either phase.

The cast observation reports incoming hits during protection and
Dark Bargain's own periodic damage afterward. The combat log's
absorbed total can include overlapping shields. Repayment damage is
reported from the realm's actual periodic receipts, including the
effects of rounding and any damage prevented during repayment.

## Live check

On the 18414 test realm, Dark Bargain absorbed 1,002 damage for an
ordinary warlock and repaid 496 Shadow damage over eight ticks. A
second warlock cast it without taking incoming damage and received
zero damage from the repayment ticks. The status check showed less
cooldown remaining after the observation window.
