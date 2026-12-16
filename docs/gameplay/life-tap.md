# Life Tap

For Destruction, the passive Chaotic Energy replaces Life Tap. The command
returns `passive_replacement` before issuing a cast request.

Use Life Tap to restore mana based on your maximum health. The regular
spell spends health. Glyph of Life Tap adds a stacking healing absorb
instead of spending health immediately. The spell requires more than
15% health.

    help life-tap
    life-tap preview=1
    life-tap

Preview shows the current health and mana, expected spell amounts,
glyph state, and any observed healing absorb already active.

After a cast, `energize` reports the server's mana event. `mana_delta`
and `health_delta` show the change between the before and after
snapshots. Resource caps and other effects during that interval can
change those deltas. `healing_absorb_after` reports a new or increased
glyph absorb when the client receives it.

## Live check

On a local 5.4.8 realm, the spell restored 24,422 mana and spent
24,422 health on an unglyphed level 90 Warlock. With the glyph, it
restored the same mana without an immediate health loss. Two casts
increased the observed healing absorb from 24,422 to 48,844.
