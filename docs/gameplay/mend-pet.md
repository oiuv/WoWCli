# Mend Pet

Heal your current hunter pet over ten seconds. Glyph of Mending speeds
up the ticks. Glyph of Mend Pet allows the ticks to cleanse harmful
effects from the pet.

    help hunter-mend
    hunter-mend preview=1
    hunter-mend
    hunter-mend wait=11
    auras @pet spell=136

Preview shows the pet's health, estimated range, cooldown, and both glyph
states. `applied` confirms that the pet received or refreshed the
Mend Pet aura. The default waits for the first effective heal or until
the aura ends. Set `wait=0` for the aura confirmation alone. Use a positive
`wait` to record healing ticks and glyph
dispels from that application. `effective_amount` excludes overhealing.
Read `observation.dispels` for the effects the server reported dispelled.

## Live check

On a local 18414 realm, an ordinary hunter's bear received five healing
ticks over ten seconds without glyphs and ten ticks with Glyph of Mending.
In a controlled duel, Glyph of Mend Pet dispelled Shadow Word: Pain.
The client confirmed the cleanse from the server's dispel event. The
unglyphed heal left the debuff active.
