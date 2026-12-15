# Warrior banners

Use `war-banner` in a [persistent session](../../README.md#interactive-gameplay)
to list the banners you have learned and visible banners owned by you or
your party or raid.

```text
war-banner
war-banner mocking @target preview=1
war-banner mocking at=-9440,74,56.77
war-banner demoralizing
war-banner skull
```

Mocking Banner and Demoralizing Banner can be placed at your feet or at a
position you specify. A unit reference uses its position when you enter the
command. Skull Banner is placed at your feet. The preview estimates the
area and checks shared cooldowns. The realm validates the cast and chooses
who is affected.

`war_banner_result.banner` is the observed banner, with its GUID, owner and
position. `affected` shows creatures or players with matching auras. For
Mocking Banner, `targeting_owner` confirms whom each creature is targeting
and `switched` compares it with the previous target. `placed` means the
client saw the summon. `effects_observed` means it also saw matching auras.

## Live check

On an isolated build 18414 realm, all three banners appeared after casting.
Demoralizing Banner applied its aura to nearby enemies. An independent
teammate saw Skull Banner and the critical-damage aura on all four party
members. Its short shared recovery briefly blocked Demoralizing Banner in
the preview. Skull Banner's own recovery continued to count down separately.

Mocking Banner applied its taunt aura to three nearby Defias Cutpurses. The
one that had taken damage from both warriors switched targets. The other two
kept attacking the original warrior. An independent observer confirmed the
victims. This realm's threat manager updates taunt state only for existing
threat entries. See [waiting for server fixes](../../FEATURES.md#等待服务端修复).
