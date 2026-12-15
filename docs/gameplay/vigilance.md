# Vigilance

Learn the Vigilance talent on your Warrior to protect a visible group member.
Choose a teammate as the target. Preview checks range and known cooldown
without sending a cast.

```text
vigilance @party1 preview=1
vigilance @party1
taunt @target
```

`status=applied` confirms the recipient's Vigilance aura from your Warrior.
The caster's own Vigilance aura lets newly cast Taunts skip their usual
cooldown. Cast Vigilance without a wait when you want to issue Taunt
commands during the effect. Use `auras self spell=114030` to check the
caster aura and its remaining duration.

Use `vigilance @party1 wait=12` when you want to observe the recipient's
incoming damage. The command reports direct hits and periodic ticks
separately while the aura is active.

## Live check

On a local build 18414 realm, an ordinary Warrior applied Vigilance to a
Shaman in combat. Shadow Word: Pain dealt 495 damage per tick before and
after the aura, and 346 during the twelve-second aura. The command reported
four reduced ticks and ended the observation when the aura expired.

In a separate cast, the Warrior redirected two creatures with consecutive
`taunt` commands while the caster aura was active. After expiration,
the next Taunt started its regular cooldown, which preview reported.
Both preview and direct execution declined a self target without sending
a request.
