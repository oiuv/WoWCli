# Anti-Magic Shell

Use Anti-Magic Shell on your Death Knight. Preview checks the spellbook and
cooldown without casting. The command always targets your character.

```text
anti-magic-shell preview=1
anti-magic-shell
anti-magic-shell wait=6
combat-log type=energize
```

`status=applied` confirms a fresh Anti-Magic Shell aura. With `wait=SECONDS`,
the command collects damage events while that aura is active. It reports
physical and magical absorbs separately. These totals include amounts from
any shields active on your character.

`shell_observation.runic_power` reports energize events from the shield's
own power spell (49088). The reported amount is the value in the combat
log before the server applies the resource cap. Read current Runic Power
with `combat-state`.

## Live check

On a local build 18414 realm, an ordinary Blood Death Knight used
Anti-Magic Shell while taking Fireball and melee damage. The command
confirmed the five-second aura and reported 2,517 magic absorption
across two Fireball hits. Their absorbed share was 75%, and the melee
hits reported zero absorption. Two energize packets from spell 49088
each reported 11 in wire units, matching the observed Runic Power change
from 120 to 142 in that window. Later damage had zero absorption, and
preview reported the spell cooldown.
