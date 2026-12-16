# Havoc

Use Havoc as a Destruction Warlock when you want single-target spells to hit
two enemies. Mark the secondary enemy, then cast on a different primary
enemy. Use `target` or `nearby` to find the GUIDs. `@target` also works.

```text
havoc mark SECONDARY_GUID preview=1
havoc mark SECONDARY_GUID
havoc status
havoc strike 29722 PRIMARY_GUID preview=1
havoc strike 29722 PRIMARY_GUID
```

Havoc grants three charges, or six with Glyph of Havoc. One copied
Chaos Bolt uses three charges. Other copied spells use one. The mark lasts
15 seconds. The server reports the charge aura on the Warlock separately
from the mark on the enemy. Read `before.charges` or `after.charges` for the
observed count. `null` means the charge aura is absent from the client's
current state. An enemy mark may still be visible after the charges are gone.

| Spell | ID |
| --- | --- |
| Incinerate | 29722 |
| Conflagrate | 17962 |
| Fel Flame | 77799 |
| Chaos Bolt | 116858 |
| Shadowburn | 17877 |
| Immolate | 348 |
| Mortal Coil | 6789 |
| Curse of the Elements | 1490 |
| Curse of Enfeeblement | 109466 |
| Spell Lock | 132409 |

`preview=1` checks the visible targets, range, known spell, available Havoc
charges and reported cooldown. The realm checks line of sight, resources and
spell-specific requirements during casting. Chaos Bolt requires a Burning
Ember. Shadowburn requires a Burning Ember and a primary target below 20% health.

The `havoc` event includes `cast.hits` and `cast.misses` for both enemies.
`copied` means the realm reported a hit on the marked enemy. `copy_missed`
means the realm listed the marked enemy in its misses. A miss on either
enemy can still consume Havoc charges. `copy_unconfirmed` means the returned
cast did not name the marked enemy. `damage` contains any matching direct
combat-log damage received before the timeout, which is eight seconds by default.

## Live check

On a local build 18414 realm, ordinary Destruction Warlocks marked a
Cutpurse and cast on a second Cutpurse. The client observed direct Fel Flame
damage on both targets and tracked normal Havoc from three charges to none.
It also confirmed a copied Chaos Bolt spending three of six glyphed charges.
When Conflagrate missed the marked target, the charge was still consumed.
