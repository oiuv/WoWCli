# Escape combat

List your learned escape spells, preview a cast, then use the chosen spell
ID in the same play session.

```text
combat-escape
combat-escape 5384 preview=1
combat-escape 5384
```

The command checks your spellbook, current escape aura and cooldown before
casting. It confirms the spell's personal aura and reads your character's
combat flag separately. `escaped` means that combat was active when the
command began, the escape aura is now active, and the server has cleared
your combat flag. `effect_active` is an activation from out of combat.
`combat_continues` means the aura applied while the combat flag remained
set. Boss encounters can keep a character in combat.

| Spell | Cast ID | Effect |
| --- | --- | --- |
| Feign Death | 5384 | Feign Death |
| Invisibility | 66 | Fades first, followed by Invisibility |
| Greater Invisibility | 110959 | Greater Invisibility |
| Shadowmeld | 58984 | Shadowmeld |

For standard Invisibility, the command waits for the full effect. If you
set a short timeout, `fading` means the initial aura is still present.
`fade_ended_unconfirmed` means the initial aura ended and the full effect
was never observed within the wait. Use `auras` to inspect current effects.
Use `aura-cancel 5384` to get up from Feign Death, or
`aura-cancel 58984` to cancel Shadowmeld.

## Live check

Ordinary characters tested against outdoor enemies on a local 5.4.8 realm.
Feign Death and Shadowmeld both cleared the combat flag and could be
cancelled through the client's aura command. The mage's initial Invisibility
aura was followed by its full effect, and Greater Invisibility applied its
own effect directly. A close-range Shadowmeld attempt also returned
`effect_ended` after the aura disappeared while combat remained active.
