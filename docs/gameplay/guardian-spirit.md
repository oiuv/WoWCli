# Guardian Spirit

Use Guardian Spirit as a Holy Priest to protect yourself or a visible
party or raid member. Preview checks range and observed cooldowns
without sending a cast.

```text
guardian-spirit @party1 preview=1
guardian-spirit @party1
guardian-spirit self wait=8
```

A normal cast returns `status=applied` when the realm confirms the aura
from your Priest. Set `timeout=SECONDS` to change the time allowed to
confirm the cast and aura.

With `wait=SECONDS`, the command also watches for the recipient's
Guardian Spirit rescue heal. `rescue.status=triggered` includes the heal
packet and means the observed aura ended and the heal reached the same
recipient. `aura_ended` means the aura ended without a confirmed rescue
heal. `unconfirmed` means the observation window closed first.

On this realm the recipient can receive a rescue heal packet that the
Priest does not see. For a teammate, `aura_ended` alone cannot tell
whether the protection was used. Check the recipient's combat log
for spell 48153 when their session is available.

## Live check

On a local build 18414 realm, an ordinary Holy Priest applied the aura
to a party member and observed it expire without triggering in a
safe area. In combat the Priest then used Guardian Spirit on themselves.
The aura ended on an incoming hit and the combat log confirmed 73,740
effective healing from the rescue spell. The Priest remained alive,
and a subsequent preview showed the cooldown.
