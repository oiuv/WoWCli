"""Removal votes for matched Dungeon Finder groups."""

import time

from wowcli.gameplay import lfg_queue_packets as packets
from wowcli.gameplay.party_packets import UNINVITE_OPERATION
from wowcli.session import emit_data


# LFG_TIME_BOOT in LFGMgr.h. The target can miss the timeout update.
VOTE_SECONDS = 120
USAGE = "usage: lfg-vote [yes|no [NAME_OR_GUID] | start NAME_OR_GUID [REASON]]"


def _member(group, guid):
    return next((m for m in group["members"] if m["guid"] == str(guid)), None)


def receive(world, update):
    group = world.party.group
    if not group or not group.get("lfg"):
        return
    member = _member(group, update["target_guid"])
    if not member:
        return
    record = dict(update, group_guid=group["guid"], target=member["name"], pending_choice=None)
    world.party.removal_votes[group["guid"]] = (time.monotonic(), record)
    emit_data(world, "lfg_vote_update", snapshot(world))


def snapshot(world):
    group = world.party.group
    if not group or not group.get("lfg"):
        return None
    entry = world.party.removal_votes.get(group["guid"])
    if not entry:
        return None
    received, row = entry
    active = row["status"] == "active"
    if active and not _member(group, row["target_guid"]):
        return None
    # This build reports zero even on a fresh vote. Keep the observed zero
    # separate from the countdown and never infer a final decision locally.
    seconds = row["reported_seconds"]
    age = time.monotonic() - received
    status = row["status"]
    if active and age >= (seconds or VOTE_SECONDS):
        status = "expired_unconfirmed"
    return dict(row, status=status, remaining_seconds=max(0, seconds - int(age)) if active and seconds else None)


def _start(world, group, args, vote):
    # A normal group and a flex raid can remove the player directly.
    if not group or not group.get("lfg") or group["raid"] or not group["lfg_dungeon_id"]:
        raise ValueError("start a vote in a matched Dungeon Finder party")
    member = _member(group, world.resolve_target(args[1]))
    if not member or member["guid"] == str(world.char_guid):
        raise ValueError("choose another current group member by name or GUID")
    if vote and vote["status"] == "active":
        return {"status": "vote_in_progress", "vote": vote}
    target = member["guid"]
    previous = world.party.results.get(UNINVITE_OPERATION)
    before = world.party.removal_votes.get(group["guid"])
    world.group_uninvite(int(target), " ".join(args[2:]))

    def changed():
        current = world.party.group
        return (not current or current["guid"] != group["guid"]
                or world.party.results.get(UNINVITE_OPERATION) is not previous
                or world.party.removal_votes.get(group["guid"]) is not before)

    world.play._wait(changed, 4.0)
    result = world.party.results.get(UNINVITE_OPERATION)
    if result and result is not previous and result["result_code"]:
        return {"status": "rejected", "result": result, "target_guid": target}
    current = snapshot(world)
    started = (current and current["group_guid"] == group["guid"] and current["target_guid"] == target
               and current["my_vote"] == "yes" and world.party.removal_votes[group["guid"]] is not before)
    return {"status": "started" if started else "unconfirmed", "target_guid": target, "vote": current}


def execute(world, args):
    vote = snapshot(world)
    if not args:
        return {"status": vote["status"] if vote else "unobserved", "vote": vote}
    action = args[0].casefold()
    group = world.party.group
    if action == "start" and len(args) >= 2:
        return _start(world, group, args, vote)
    if action not in {"yes", "no"} or len(args) > 2:
        raise ValueError(USAGE)
    if not vote or vote["status"] != "active":
        return {"status": "no_active_vote", "vote": vote}
    if len(args) == 2 and str(world.resolve_target(args[1])) != vote["target_guid"]:
        raise ValueError("target does not match the current removal vote")
    if vote["my_vote"] or vote["pending_choice"]:
        return {"status": "already_answered" if vote["my_vote"] else "already_sent", "vote": vote}

    # ResolveBoot broadcasts only at the threshold. Do not count a send
    # as an observed vote, or submit another answer while awaiting settlement.
    guid = group["guid"]
    entry = world.party.removal_votes[guid]
    world.send_packet(packets.SET_VOTE, b"\x80" if action == "yes" else b"\x00")
    entry[1]["pending_choice"] = action
    world.play._wait(lambda: world.party.removal_votes.get(guid) is not entry, 1.5)
    current = snapshot(world)
    confirmed = (current and current["group_guid"] == guid and current["target_guid"] == vote["target_guid"]
                 and current["my_vote"] == action)
    return {"status": "confirmed" if confirmed else "unconfirmed", "requested": action, "vote": current}
