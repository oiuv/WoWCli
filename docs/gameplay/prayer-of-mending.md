# Prayer of Mending

A Priest can place Prayer of Mending on an ally or themselves. When the
carrier takes damage, the spell heals them and can jump to another
nearby party or raid member.

    prayer-of-mending @party1 preview=1
    prayer-of-mending @party1
    prayer-of-mending status since=SEQUENCE wait=4
    prayer-of-mending

The cast returns a `history_checkpoint`. Use that value for `since` to
read aura applications, charge changes, removals and healing in sequence.
Use the returned `last_sequence` for later incremental reads. The command
also lists the current visible carriers and their remaining charges.
`history_complete=false` means part of the requested history has aged
out. Unseen units have no carrier entry.

With an active Holy Divine Insight proc, the command uses the realm's
instant variant. Status lists the server's aura and healing packets in
their received order.

## Live check

On a local build 18414 realm, the ordinary spell placed five charges
on a Shaman. After a hit, the Shaman received healing and the Priest
received the aura with four charges. After Greater Heal activated
Divine Insight, the instant variant produced five healing packets
across those two players without waiting for damage.
With repeated damage, the history also captured a full standard chain
at five, four, three, two, and one charge, with a heal at each step.
