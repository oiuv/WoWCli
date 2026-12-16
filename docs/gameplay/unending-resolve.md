# Unending Resolve

Use `unending-resolve` to activate the Warlock's eight-second defensive
cooldown. It reduces incoming damage and prevents interruptions and
silence while active.

```text
unending-resolve preview=1
unending-resolve
unending-resolve status
unending-resolve wait=8
```

The standard ability gives 40% damage reduction. Glyph of Unending
Resolve changes this to 20% and reduces the base cooldown from three
minutes to two. Glyph of Eternal Resolve gives 10% passive damage
reduction. With Eternal Resolve equipped, the command reports the
passive aura and sends no active cast.

`status` shows the active or passive aura and any known cooldown.
The report distinguishes the expected damage reduction from a value
sent by the realm. `wait=SECONDS` captures incoming damage and immunity
receipts while the active aura lasts.

## Live check

On a local build 18414 realm, an ordinary Warlock received the 40%
reduction aura and was immune to the enemy's Silence. Noncritical
Fireballs dealt less damage during the aura than after it expired.

The Unending Resolve glyph applied a 20% reduction aura, and the realm
stored an approximately two-minute cooldown. The client estimate
agreed. The Eternal Resolve glyph applied the 10% passive reduction
aura without an active cast.
