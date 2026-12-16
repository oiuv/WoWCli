# Cloak of Shadows

Use Cloak of Shadows on yourself to clear harmful magic and protect against
incoming spells. The initial immunity lasts about one second, and the cloak
aura lasts five seconds. The glyph adds physical damage reduction.

    help cloak-of-shadows
    cloak-of-shadows preview=1
    cloak-of-shadows
    cloak-of-shadows wait=5

Preview checks the spellbook, glyph, and cooldown without casting. The cast
reports `applied` after the cloak aura arrives. Read `brief_immunity` for the
separate short aura. `harmful_auras_removed` reports active harmful effects
that disappeared during activation before their expected expiration.

Use `wait` to collect incoming `MISS`, `RESIST`, and `IMMUNE` outcomes while
the cloak is active. Each event carries the spell, source and the server's
reported reason. `unconfirmed` means no such outcome was seen in the window.
`expected_physical_reduction_pct` comes from the glyph state.
`observed_physical_reduction_pct` is populated when the aura includes the
effect amount.

## Live check

On a local 18414 realm, an ordinary rogue removed a Defias Smuggler's
Shadow Word: Pain and received both the 1-second and 5-second auras.
The smuggler's Fireballs registered as MISS during the cloak. The aura
reported 40% physical damage reduction with the glyph and 0% without it.
A timed duel recorded IMMUNE about 200 milliseconds after cast, followed
by MISS while the 5-second cloak was still active.
