# Death and corpse recovery

Use these commands in an ordinary player session.

| Command | Result |
| --- | --- |
| `death-state` | Shows whether the character is alive, dead, or a ghost. Also shows the observed graveyard, corpse distance, and remaining reclaim delay when available. |
| `release-spirit` | Releases a dead character and waits for the realm to mark it as a ghost. |
| `corpse-location` | Queries the realm for the corpse. The reply includes coordinates and both map IDs. For an instance corpse, the displayed map can be the entrance map. |
| `corpse-return [timeout=SECONDS]` | As a ghost, uses normal path movement to reach reclaim range on the same map. A corpse on another map is reported with its location. |
| `corpse-reclaim` | Requests resurrection in range after the reported delay has elapsed. It returns `resurrected` when the character is observed alive. |

After releasing, run `corpse-location` and `corpse-return`. If `corpse-reclaim`
reports `waiting`, use `reclaim_remaining_ms` to decide when to retry. If the
realm has sent no timer, that field is null. The commands use the realm's
39-yard reclaim radius. For an alternate resurrection path, use the existing
`spirit-healer [ENTRY]` command.

## Live check

A level 1 draenei priest died in outdoor PvE. Releasing the spirit placed the
character about 1,389 yards from the corpse, and an early reclaim returned
`too_far`. After a time-limited walk and a fresh login, the same corpse was
still present 721 yards away. The next `corpse-return` reached 29.48 yards.
The realm restored 51 of 102 health after `corpse-reclaim` and subsequently
reported no corpse. The realm sent no reclaim timer for this death. The
positive timer and its reclaim gate are covered by regression tests.
