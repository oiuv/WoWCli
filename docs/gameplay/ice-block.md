# Ice Block

Use Ice Block to protect your mage while it is active. The character
cannot move, attack, or cast normally while encased in ice.

    ice-block preview=1
    ice-block
    ice-block cancel
    ice-block wait=12

Preview checks Hypothermia and the observed cooldown without casting.
The cast reports `applied` once both Ice Block and Hypothermia arrive.
`hypothermia_unconfirmed` means the block arrived but the lockout was
not confirmed before the cast timeout. `harmful_auras_removed` shows
harmful effects that disappeared during the cast before their expected
expiration.

Use `ice-block cancel` to end the block early and check whether
Hypothermia is still active. Set `wait` to collect reported IMMUNE
events while the block is active. If no such event arrives, the
immunity observation is `unconfirmed`.

With Glyph of Ice Block, ending the block triggers Frost Nova and a
short immunity to spells. The command confirms the immunity aura
when it observes the block ending during the wait or after cancellation.
Check `glyph_followup` for its status and aura. To check the Frost
Nova on a visible enemy, use `auras TARGET spell=115757`.

[Cold Snap](cold-snap.md) can clear the Ice Block cooldown. Hypothermia
still blocks another cast until it ends.

## Live check

On a local build 18414 realm, Cold Snap reset the Ice Block cooldown
while Hypothermia continued to block a new cast. In combat, Ice Block
removed a creature's curse. Canceling it with the glyph applied Frost
Nova to the creature and granted a 3-second spell immunity aura.
A second test observed an incoming Fireball miss with `IMMUNE` and
confirmed the glyph's immunity aura after the block expired naturally.
