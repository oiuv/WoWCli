# Groups and ready checks

Use `invite NAME` to invite a character. The `group_action` event reports the
realm's invitation result. A successful invitation becomes a group when the
other character accepts and the realm sends a roster.

The recipient can run `group-state` to inspect the inviter and use
`accept INVITER` or `decline INVITER` to respond. The named form checks who sent
the pending invitation. A decline is reported to the inviter as
`group_declined`.

The roster shows the group GUID, leader, members, online state, role masks,
subgroups, loot method and difficulty settings. The client emits `group_roster`
when the roster changes. Use `leader NAME_OR_GUID` to hand leadership to a
current member and `leave` to leave the active group. Both commands report the
result seen in the updated realm roster.

## Ready checks

Run `ready-check` to start a check. The realm sends the initiator and time
limit. The initiator is counted as ready. Each other member can run
`ready yes` or `ready no`. Read `group-state` to see which members are ready,
which are marked not ready, and which are still pending.

When the realm completes the check, remaining unanswered members are shown
as `no_response`. The final responses stay available until the next check or
until the character leaves the group. Ready check updates also appear
as `readycheck` events.

## Instance lockouts

Run `instance-lockouts` to refresh the character's saved instances.
Use `instance-lockouts 1008` to show only Mogu'shan Vaults. Each
`instance_lockouts` event includes the map and difficulty IDs, names from
the extracted client data when available, and the seconds until reset at
the time of the reply.

The realm lists permanent character binds and excludes Raid Finder.
A `confirmed` response with an empty list means no returned lockouts
match the query. An `unconfirmed` response means the request timed out.
The realm can send a zero `encounter_mask` when the instance is unloaded,
so use the mask as a packet observation.

## Live check

Two ordinary Horde characters tested the flow. The realm rejected an invite
for a missing character. The recipient saw the correct inviter, declined
the first invitation and accepted the second. Both clients showed the same
two online members and the original leader.

The leader handed over leadership. The new leader ran two ready checks with a 35-second time limit. Both clients observed the same completed results, first one ready
and one not ready, then both ready. Both clients returned to an empty roster
when the test party ended.
Both characters remained ungrouped after logging back in.
