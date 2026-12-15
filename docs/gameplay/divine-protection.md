# Divine Protection

Divine Protection normally reduces magic damage by 40%. Its glyph
changes this to 20% magic and 20% physical damage reduction.

    divine-protection preview=1
    divine-protection wait=8

Preview checks the cooldown and shows the expected reductions for your
active glyphs. The cast confirms the aura and displays the school
reductions observed in its effects. Set `wait` to collect direct and
periodic damage while the aura is active. The damage entries contain
the amounts actually received and the school of each hit.

## Live check

On a local build 18414 realm, the same creature's periodic spell hit the
Paladin for 425 damage outside Divine Protection. The damage was 255
per tick with the ordinary aura and 340 with the glyph. The glyphed
aura also reported 20% physical reduction.
