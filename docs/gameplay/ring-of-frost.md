# Mage Ring of Frost

Use `ring-of-frost` in a [persistent session](../../README.md#interactive-gameplay)
to see your active ring and the visible creatures your mage has frozen.
The freeze can stay on a creature after the ring disappears.

```text
ring-of-frost place on=@target preview=1
ring-of-frost place at=X,Y,Z
ring-of-frost place
ring-of-frost
```

Learn the Ring of Frost talent first. Use `at=X,Y,Z` for a ground position
or `on=TARGET` to center the ring at a visible unit's current position.
Omit both to center the ring at your feet. The nominal cast range is
30 yards. To freeze the creature used as an anchor, place the center
roughly five or six yards away from it. Targets at the center are
inside the hole.

The preview sends no cast. It shows visible creature candidates from
4 to 7.25 yards horizontally from the center and within 5 yards in
height. It omits recognized allies, already frozen creatures and those
with the re-freeze marker. The realm checks allegiance, line of sight
and immunities.

The `ring_of_frost` result distinguishes an acknowledged cast, a visible
ring, and confirmed freezing. `frozen` lists creatures whose aura update
reports a freeze from your mage. `misses` lists any server miss or
immunity results. `unconfirmed_guids` lists the candidates that had
neither result before command completion. A creature may move before
the ring activates.

A `frozen` status means there were confirmed freezes and no candidate
was left without a freeze. `partially_frozen` means some candidates had
no confirmed freeze. `placed` means the ring appeared and no freeze was
observed during the command. With no initial candidates, the command
returns after placement so you can move or use `ring-of-frost` again
once a creature enters. The default timeout is seven seconds for the
cast and observation together.

## Live check

On a local build 18414 realm, two creatures in the band received the
freeze aura. Two creatures in the center had no freeze on that pulse.
They later entered the band and stayed frozen briefly after the ring
disappeared. A friendly guard in the band was omitted from the preview.
With Presence of Mind active, the realm confirmed spell 140376 and
later reported the placed ring and both enemy freezes.
