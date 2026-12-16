# Shadow Bolt

Cast Shadow Bolt at a visible, hostile creature. Use a unit reference
such as `@target` or the creature's GUID.

```text
shadow-bolt @target preview=1
shadow-bolt @target
shadow-bolt @target wait=3 timeout=10
```

Preview checks the target, range, estimated cost and cooldown without
casting. In Demonology's demon form use
[`metamorphosis touch TARGET`](metamorphosis.md) to cast Touch of Chaos.

The result separates the server's cast reply from actual damage. The
Glyph of Shadow Bolt uses variant 112092 with three damage components.
Read `expected_damage_events` and the individual `damage` entries to see
how many components landed. A target can die before every component
deals damage.

For Demonology, the result includes observed Demonic Fury gains and the
before and after Fury balance. Other abilities and existing Wild Imps
can also change that balance during the observation window. Demonic
Calling is shown before and after the cast. Summon and Firebolt reports
track only newly observed owned Wild Imps. Use `wait=SECONDS` to extend
observation after impact. The total command time is bounded by
`timeout=SECONDS`, which defaults to eight seconds.

## Live check

An ordinary Demonology Warlock on a local build 18414 realm landed an
unglyphed Shadow Bolt and received a 25-Fury energize. Demonic Calling
cleared and one newly owned Wild Imp hit the same enemy with Fel
Firebolt. A second ordinary Warlock used the glyph and received all three
damage events (112092, 114328 and 114329) on the same target. The client
showed the Touch of Chaos command in Metamorphosis, and following the
hint landed Touch of Chaos.
