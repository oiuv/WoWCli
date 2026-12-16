# Storm, Earth, and Fire

Send Windwalker spirits to up to two enemies. You and the spirit deal
70% of normal damage with one spirit, or 55% with two.

    help storm-earth-fire
    storm-earth-fire status
    storm-earth-fire send @target preview=1
    storm-earth-fire send @target
    storm-earth-fire recall @target
    storm-earth-fire recall all

Each operation reports the monk's observed spirit count and damage share.
Use `status` to see the spirits you own, the target each spirit marked,
its current attack target when visible, and recent spirit damage.

Use `send` for a new assignment and `recall` to remove one from the
chosen enemy. `send` stops at the two-spirit limit, so a third assignment
does not trigger the game's implicit recall. `recall all` removes the
monk's aura and confirms that the spirits disappeared.

`assignments_conflict` means a spirit is attacking an enemy other than
the one it marked. Targeted send and recall requests stop in that state.
Use `status` to see both targets.

## Live check

On a local 18414 realm, an ordinary Windwalker assigned two spirits
to different Defias enemies. The monk's aura reported 70% damage with
one spirit and 55% with two. A single recall removed the matching spirit,
and recalling all cleared the remaining spirits and the aura.

Against clustered enemies, a spirit sometimes attacked a different
enemy while its original mark remained. WoWCli reported the mismatch
and withheld the targeted recall. Recalling all cleared the spirits.
