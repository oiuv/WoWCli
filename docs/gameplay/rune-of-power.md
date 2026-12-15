# Rune of Power

Learn the Rune of Power talent on a Mage. Place a rune at your feet,
at explicit map coordinates, or at the position of a visible target.
This talent replaces [Evocation](evocation.md).

    rune-of-power place preview=1
    rune-of-power place
    rune-of-power place at=X,Y,Z wait=3
    rune-of-power place on=@party1
    rune-of-power

Preview checks cast range and cooldown and shows whether two of your
runes are currently visible. The realm keeps up to two runes per Mage.
Placing a third normally removes the oldest. `despawned_guids` lists
previous runes whose despawn the realm reported during placement.

The status command lists your visible runes with positions and
horizontal distances. `aura_status` reports the buff on your Mage.
Use it after moving away from or back into a rune. `effects_pct`
contains the observed mana regeneration, spell damage, and healing
percentages when the realm supplies those fields.

With Glyph of Evocation, a rune also heals you while you stand inside
it. Use `wait=3` when placing a rune under yourself to collect its
first healing ticks in the result.

## Live check

On a local build 18414 realm, a Mage placed one rune at their feet
and another at a party member's position. The caster gained the
75% mana regeneration and 15% spell damage aura inside a rune. The
party member did not receive it. Walking out removed the caster's
aura. With Glyph of Evocation, the combat log showed healing ticks of
1,473. Placing a third rune returned the first rune's despawn GUID
and left the two newer runes visible.
