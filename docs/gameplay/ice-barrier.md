# Ice Barrier

Learn the Ice Barrier Mage talent to absorb incoming damage and
protect a cast from pushback while the barrier holds.

    shield 11426 self preview=1
    shield 11426 self
    shield 11426 self wait=10
    shields self

Preview checks the cooldown without casting. Ice Barrier only targets
the caster. A successful cast returns the shield aura and its
server-reported absorb capacity.

Use `wait` to follow capacity changes, incoming absorbed hits, and
the removal of the shield. `barrier_observation.incoming_absorbed_total`
is the sum of absorb amounts in those damage receipts. Other active
shields can contribute to the total. The capacity rows show changes
to Ice Barrier itself. `shields self` shows the currently visible
shield and its remaining capacity.

Check `pushback_ms` in [cast confirmations](casting.md#confirm-a-cast)
to read delay packets for the completed cast. The field is supplied
for casts with a tracked cast bar.

## Live check

On a local build 18414 realm, Ice Barrier reported 5,329 initial
absorb capacity. Seven creature hits consumed the shield, matching
5,329 absorbed damage in the combat log.

In a controlled comparison, an Ice Lance hit delayed an unshielded
Frostbolt by 150 ms. With Ice Barrier active, the same attack was
fully absorbed and the Frostbolt recorded zero pushback.
