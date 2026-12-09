# Escort an NPC

Use `nearby` to read the escort NPC's GUID, then select that NPC.

```text
escort-track NPC_GUID quest=QUEST_ID
escort-state
escort-follow range=7
```

The quest ID is optional. For a quest escort, accept the quest before
following it. The default follow timeout is 600 seconds. WoWCli follows the
selected GUID. If the NPC leaves view, the
client can approach its last observed position on the same map for up to
`lost=SECONDS` (20 by default). It resumes when the same NPC returns to view.
Use `fight=0` to follow without starting fights. The default defends against
nearby attackers of the character or the escort.

Read `escort_changed` for visibility, health and quest status changes. After
a follow step, read `escort_follow_result` for the outcome. A realm-confirmed
quest completion or failure appears separately from the client observing a
dead NPC, losing sight of the NPC, or timing out. `escort-state` includes the
most recent position and observed life state.

Run `escort-track off` to clear the selection. Select the NPC again after
changing character or reconnecting.

## Live check

On an isolated build 18414 realm, a normal draenei priest tracked Magwin
before accepting *A Cry For Help* (9528). Test positioning moved the
character out of view and back before the quest started. The tracker kept
Magwin's GUID and last observed position, then reported her visible again.

The priest accepted the quest, followed Magwin's native Azuremyst Isle
route, and defended against nearby attackers. The realm confirmed
completion with the player 6.54 yards from Magwin. The priest turned in the
quest and received the reward. The JSONL log recorded the same GUID
throughout. The tracker cleared after `escort-track off`.
