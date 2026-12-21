"""Structured group state and ordinary party commands."""

import math
import struct
import time
from collections import Counter

from wowcli.gameplay import lfg_vote, minimap_ping, party_packets as packets, party_stats, raid_icons, raid_markers
from wowcli.gameplay.party_packets import INVITE_OPERATION, LEAVE_OPERATION, UNINVITE_OPERATION
from wowcli.session import emit_data


DUTIES = {key: packets.ROLE_BITS[key] for key in ("tank", "healer", "dps")}
DUTY_MASK = sum(DUTIES.values())
DUTIES["none"] = 0
READY_WAIT_TIMEOUT = 40.0
READY_USAGE = "usage: ready-check [status | wait [timeout=SECONDS]]"
COMMANDS = {"raid-marker", "icon", "random-roll", "minimap-ping",
            "group-state", "group-member", "group-role", "role-poll", "invite", "accept", "decline", "leader",
            "uninvite", "leave", "disband", "raid", "ready-check", "ready"}
REPLIES = {*packets.NOTICES, minimap_ping.UPDATE, packets.RANDOM_ROLL, raid_markers.UPDATE, packets.ICON_LIST, packets.ICON_CHANGE,
           party_stats.UPDATE, packets.INVITE, packets.DECLINE, packets.ROSTER, packets.PARTY_RESULT,
           packets.ROLE_CHANGE, packets.POLL_INFORM, packets.READY_START, packets.READY_REPLY, packets.READY_END}
RESULT_REASONS = {0: "ok", 1: "player_not_found", 2: "target_not_in_group", 3: "different_instance",
                  4: "group_full", 5: "already_in_group", 6: "not_in_group", 7: "not_leader",
                  8: "wrong_faction", 9: "ignored", 12: "lfg_pending", 13: "restricted",
                  20: "vote_limit", 21: "vote_cooldown", 22: "vote_in_progress", 23: "too_few_players",
                  24: "target_ineligible", 26: "in_combat", 27: "reason_required",
                  28: "dungeon_complete", 29: "loot_rolls_pending"}


def _describe_ready_check(check):
    if check is None:
        return None
    active = check["status"] == "active"
    missing = "pending" if active else "no_response"
    responses = [{"guid": guid, "name": name, "status": check["answers"].get(guid, missing)}
                 for guid, name in check["names"].items()]
    counts = Counter(response["status"] for response in responses)
    return {
        "group_guid": check["group_guid"], "initiator_guid": check["initiator_guid"],
        "duration_ms": check["duration_ms"], "status": check["status"],
        "remaining_ms": max(0, math.ceil((check["deadline"] - time.monotonic()) * 1000)) if active else 0,
        "responses": responses, "counts": {key: counts[key] for key in ("ready", "not_ready", "pending", "no_response")},
        "all_ready": None if active else bool(responses and counts["ready"] == len(responses)),
    }


class Party:
    def __init__(self):
        self.rosters = {}
        self.stats = party_stats.MemberStats()
        self.pings = minimap_ping.MinimapPings()
        self.invitation = None
        self.last_decline = None
        self.last_notice = None
        self.results = {}
        self.checks = {}
        self.polls = {}
        self.removal_votes = {}
        self.icons = {}
        self.markers = {}
        self.own_roll = None

    def icons_for(self, group):
        if group["guid"] not in self.icons:
            self.icons[group["guid"]] = raid_icons.Icons()
        return self.icons[group["guid"]]

    def target_icons(self):
        return self.icons_for(self.group).snapshot(self.group) if self.group else None

    @property
    def group(self):
        return self.rosters.get(1) or self.rosters.get(0)

    @property
    def role_poll(self):
        group = self.group
        return self.polls.get(group["guid"]) if group else None

    def _poll_start(self, world, slot, initiator):
        group = self.rosters.get(slot)
        if not group or not any(row["guid"] == initiator for row in group["members"]):
            return
        poll = {"group_guid": group["guid"], "initiator_guid": initiator, "responses": {}}
        self.polls[group["guid"]] = poll
        emit_data(world, "group_role_poll", poll)

    def _role_change(self, world, change):
        # The realm broadcasts role selections without a poll ID or an end packet.
        # Only self-selections for current members count as observed answers.
        poll = self.role_poll
        member = change["member_guid"]
        if (poll and member == change["assigner_guid"]
                and any(row["guid"] == member for row in self.group["members"])):
            poll["responses"][member] = change["roles"]
        emit_data(world, "group_role_changed", change)

    @property
    def ready_check(self):
        group = self.group
        return self.checks.get(group["guid"]) if group else None

    def snapshot(self):
        ready = _describe_ready_check(self.ready_check)
        return {"group": self.group, "target_icons": self.target_icons(),
                "invitation": self.invitation, "ready_check": ready,
                "last_decline": self.last_decline, "role_poll": self.role_poll,
                "last_notice": self.last_notice}

    def _set_roster(self, world, slot, roster):
        previous = self.rosters.get(slot)
        if roster is None:
            self.rosters.pop(slot, None)
        else:
            self.rosters[slot] = dict(roster, slot=slot)
            if slot == 0 and any(row["guid"] == str(world.char_guid) for row in roster["members"]):
                self.invitation = None
        if previous and (roster is None or previous["guid"] != roster["guid"]):
            self.checks.pop(previous["guid"], None)
            self.polls.pop(previous["guid"], None)
            self.removal_votes.pop(previous["guid"], None)
            self.icons.pop(previous["guid"], None)
            self.markers.pop(previous["guid"], None)

        group = self.group
        self.pings.roster_changed(group)
        members = group["members"] if group else []
        world.group_members = {row["name"].lower(): int(row["guid"]) for row in members}
        world.group_guid = int(group["guid"]) if group else None
        world.leader_guid = int(group["leader_guid"]) if group else None
        world.loot_method = group["loot_method"] if group else None
        world.emit("group", members=len(members), names=",".join(row["name"] for row in members) or "-",
                   leader=world.leader_guid, loot_method=world.loot_method)
        emit_data(world, "group_roster", {"group": group, "updated_slot": slot, "removed": roster is None})

    def _ready_start(self, world, group_guid, initiator, duration):
        group = next((row for row in self.rosters.values() if row["guid"] == group_guid), None)
        if group is None:
            return
        names = {row["guid"]: row["name"] for row in group["members"]}
        check = self.checks[group_guid] = {"group_guid": group_guid, "initiator_guid": initiator,
                                           "duration_ms": duration, "status": "active",
                                           "deadline": time.monotonic() + duration / 1000,
                                           "names": names, "answers": {initiator: "ready"}}
        world.emit("readycheck", event="start", group=group_guid, initiator=initiator, duration_ms=duration)
        emit_data(world, "group_ready_check_started", _describe_ready_check(check))

    def _ready_reply(self, world, group_guid, responder, ready):
        check = self.checks.get(group_guid)
        if check and check["status"] == "active":
            check["names"].setdefault(responder, None)
            check["answers"][responder] = "ready" if ready else "not_ready"
        world.emit("readycheck", event="confirm", status=int(ready), player=responder, group=group_guid)

    def _ready_end(self, world, group_guid):
        check = self.checks.get(group_guid)
        if check and check["status"] == "active":
            check["status"] = "completed"
            emit_data(world, "group_ready_check_completed", _describe_ready_check(check))
        world.events.append(("readycheck_done", None))
        world.emit("readycheck", event="done", group=group_guid)

    def _rolled(self, world, roll):
        own = roll["guid"] == str(world.char_guid)
        members = self.group["members"] if self.group else []
        name = world.char_name if own else next((m["name"] for m in members if m["guid"] == roll["guid"]), None)
        event = dict(roll, name=name, own=own)
        if own:
            self.own_roll = event
        emit_data(world, "random_roll", event)

    def random_roll(self, world, args):
        if len(args) > 2 or any(not arg.isdecimal() for arg in args):
            raise ValueError("usage: random-roll [MAX | MIN MAX]")
        low = int(args[0]) if len(args) == 2 else 1
        high = int(args[-1]) if args else 100
        if not 0 <= low <= high <= 10000:
            raise ValueError("expected 0 <= MIN <= MAX <= 10000")
        slot = self.group["slot"] if self.group else 0
        self.own_roll = None
        world.send_packet(packets.ROLL_REQUEST, struct.pack("<IIB", high, low, slot))

        def matched():
            row = self.own_roll
            return row is not None and row["minimum"] == low and row["maximum"] == high

        if world.play._wait(matched, 4.0):
            return dict(self.own_roll, status="received")
        return {"status": "unconfirmed", "minimum": low, "maximum": high}

    def receive(self, world, opcode, reader):
        if opcode == packets.ROSTER:
            self._set_roster(world, *packets.decode_roster(reader))
        elif opcode in packets.NOTICES:
            # No group GUID on these packets. Only a roster can change membership.
            self.last_notice = packets.decode_notice(opcode, reader)
            emit_data(world, "group_notice", self.last_notice)
        elif opcode == minimap_ping.UPDATE:
            self.pings.receive(world, reader)
        elif opcode == packets.RANDOM_ROLL:
            self._rolled(world, packets.decode_random_roll(reader))
        elif opcode == raid_markers.UPDATE:
            raid_markers.receive(world, reader)
        elif opcode == packets.ICON_LIST:
            slot, targets = packets.decode_icons(reader)
            if group := self.rosters.get(slot):
                self.icons_for(group).replace(targets)
        elif opcode == packets.ICON_CHANGE:
            slot, symbol, target, who = packets.decode_icon_change(reader)
            if group := self.rosters.get(slot):
                self.icons_for(group).update(world, group, symbol, target, who)
        elif opcode == party_stats.UPDATE:
            self.stats.receive(world, reader)
        elif opcode == packets.INVITE:
            self.invitation = packets.decode_invitation(reader)
            emit_data(world, "group_invitation", self.invitation)
        elif opcode == packets.DECLINE:
            self.last_decline = packets.decode_decline(reader)
            emit_data(world, "group_declined", {"member": self.last_decline})
        elif opcode == packets.PARTY_RESULT:
            result = packets.decode_party_result(reader)
            result["reason"] = RESULT_REASONS.get(result["result_code"], "unknown")
            self.results[result["operation"]] = result
            emit_data(world, "group_command_result", result)
        elif opcode == packets.ROLE_CHANGE:
            self._role_change(world, packets.decode_role_change(reader))
        elif opcode == packets.POLL_INFORM:
            self._poll_start(world, *packets.decode_role_poll(reader))
        elif opcode == packets.READY_START:
            self._ready_start(world, *packets.decode_ready_start(reader))
        elif opcode == packets.READY_REPLY:
            self._ready_reply(world, *packets.decode_ready_reply(reader))
        elif opcode == packets.READY_END:
            self._ready_end(world, packets.decode_ready_end(reader))


def _respond(world, state, args, accepting):
    invite = state.invitation
    if invite is None or not invite["can_accept"] or invite["invited_guid"] != str(world.char_guid):
        raise ValueError("there is no actionable group invitation")
    if args and args[0].casefold() != invite["inviter"].casefold():
        raise ValueError("the pending invitation is from a different character")
    state.invitation = None
    if not accepting:
        world.group_decline()
        return {"status": "decline_sent", "inviter": invite["inviter"]}
    state.results.pop(INVITE_OPERATION, None)
    world.group_accept()

    def joined():
        group = state.rosters.get(0)
        return group is not None and any(row["guid"] == str(world.char_guid) for row in group["members"])

    world.play._wait(lambda: joined() or INVITE_OPERATION in state.results, 5.0)
    error = state.results.get(INVITE_OPERATION)
    status = "joined" if joined() else "rejected" if error and error["result_code"] else "unconfirmed"
    return {"status": status, "inviter": invite["inviter"], "result": error}


def _invite(world, state, member):
    if not 0 < len(member.encode("utf-8")) <= 63 or "\x00" in member:
        raise ValueError("enter one character name")
    state.results.pop(INVITE_OPERATION, None)
    state.last_decline = None
    world.invite_to_group(member)

    def matching():
        result = state.results.get(INVITE_OPERATION)
        return result and (not result["member"] or result["member"].casefold() == member.casefold())

    reply = state.results[INVITE_OPERATION] if world.play._wait(matching, 5.0) else None
    status = "unconfirmed" if reply is None else "rejected" if reply["result_code"] else "invited"
    return {"status": status, "member": member, "result": reply}


def _uninvite(world, state, args):
    group = state.group
    if not group:
        return {"status": "not_grouped", "request_sent": False}
    guid = world.resolve_target(args[0])
    if not guid or not 0 < guid < 1 << 64:
        raise ValueError("select a member by name or GUID")
    if guid == world.char_guid:
        raise ValueError("use leave to leave the group")
    if group.get("lfg") and not group["raid"] and group.get("lfg_dungeon_id"):
        reply = lfg_vote.execute(world, ["start", *args])
        return {**reply, "status": "vote_started" if reply["status"] == "started" else reply["status"],
                "target_guid": str(guid), "request_sent": reply["status"] != "vote_in_progress"}

    target = str(guid)
    # A raw GUID can also refer to a pending invite outside the roster.
    member = any(m["guid"] == target for m in group["members"])
    state.results.pop(UNINVITE_OPERATION, None)
    world.group_uninvite(guid, " ".join(args[1:]))

    def outcome():
        result = state.results.get(UNINVITE_OPERATION)
        if result and result["result_code"]:
            return "rejected"
        current = state.rosters.get(group["slot"])
        if not current or current["guid"] != group["guid"]:
            return "group_changed"
        if member and current is not group and all(m["guid"] != target for m in current["members"]):
            return "removed"
        return None

    world.play._wait(outcome, 5.0)
    return {"status": outcome() or "unconfirmed", "request_sent": True,
            "target_guid": target, "result": state.results.get(UNINVITE_OPERATION)}


def _leave(world, state):
    group = state.group
    if group is None:
        return {"status": "not_grouped"}
    state.results.pop(LEAVE_OPERATION, None)
    world.group_disband()
    departed = world.play._wait(
        lambda: state.rosters.get(group["slot"], {}).get("guid") != group["guid"], 5.0
    )
    return {"status": "left" if departed else "unconfirmed", "result": state.results.get(LEAVE_OPERATION)}


def _leader(world, state, target):
    group = state.group
    if group is None:
        raise ValueError("join a group first")
    guid = world.resolve_target(target)
    if guid is None or str(guid) not in {row["guid"] for row in group["members"]}:
        raise ValueError("select a member of the current group by name or GUID")
    if group["leader_guid"] == str(guid):
        return {"status": "already_leader", "leader_guid": str(guid)}
    if group["leader_guid"] != str(world.char_guid):
        raise ValueError("only the current leader can transfer leadership")
    world.group_set_leader(guid)
    changed = world.play._wait(lambda: world.leader_guid == guid, 5.0)
    return {"status": "leader_changed" if changed else "unconfirmed", "leader_guid": str(guid)}


def _start_role_poll(world, state):
    group = state.group
    if group is None:
        return {"status": "not_grouped"}
    if group["lfg"] or group["group_type"] & 0x01:
        return {"status": "managed_group"}
    before = state.role_poll

    def observed():
        poll = state.role_poll
        return (poll is not None and poll is not before and poll["group_guid"] == group["guid"]
                and poll["initiator_guid"] == str(world.char_guid))

    world.send_packet(packets.POLL_BEGIN, bytes([group["slot"]]))
    return {"status": "started" if world.play._wait(observed, 5.0) else "unconfirmed"}


def _set_role(world, state, role, target=None):
    group = state.group
    result = {"requested_role": role, "request_sent": False}
    if group is None:
        return dict(result, status="not_grouped")
    if group["lfg"] or group["group_type"] & 0x01:
        return dict(result, status="managed_group")
    me = str(world.char_guid)
    recipient = me
    if target is not None:
        member = next((row for row in group["members"]
                       if target == row["guid"] or target.casefold() == row["name"].casefold()), None)
        if member is None:
            return dict(result, status="member_not_found")
        recipient = member["guid"]
        result["target_guid"] = recipient
        if recipient != me and group["leader_guid"] != me:
            return dict(result, status="not_leader")
        if not member["online"]:
            return dict(result, status="member_offline")

    def current_roles():
        current = state.group
        if not current or current["guid"] != group["guid"]:
            return None
        return next((row["roles"] for row in current["members"] if row["guid"] == recipient), None)

    previous = current_roles()
    if previous is None:
        return dict(result, status="group_changed")
    # The roster also carries the Dungeon Finder leader bit.
    mask = (previous & ~DUTY_MASK) | DUTIES[role]
    if previous == mask:
        poll = state.role_poll
        if recipient != me or not poll or me in poll["responses"]:
            return dict(result, status="unchanged")
        # The existing roster alone cannot confirm an unchanged answer.
        world.group_set_role(group["slot"], mask)
        observed = world.play._wait(lambda: state.role_poll is not poll or me in poll["responses"], 5.0)
        answered = observed and state.role_poll is poll and poll["responses"].get(me) == mask
        return dict(result, status="answered" if answered else "unconfirmed", request_sent=True)
    if recipient == me:
        world.group_set_role(group["slot"], mask)
    else:
        world.group_set_role(group["slot"], mask, int(recipient))
    result["request_sent"] = True
    world.play._wait(lambda: current_roles() in (mask, None), 5.0)
    actual = current_roles()
    if actual is None:
        return dict(result, status="group_changed")
    return dict(result, status="changed" if actual == mask else "unconfirmed")


def _convert(world, state, to_raid):
    group = state.group
    if group is None:
        return "not_grouped"
    if group["raid"] == to_raid:
        return "unchanged"
    if group["group_type"] & 0x01:  # GROUPTYPE_BG
        return "battleground_group"
    if group["lfg"]:
        return "lfg_group"
    if group["leader_guid"] != str(world.char_guid):
        return "not_leader"
    if len(group["members"]) < 2:
        return "too_few_members"
    if not to_raid and len(group["members"]) > 5:
        return "too_many_members"

    # The realm sends PARTY_OP_INVITE success before ConvertToGroup checks
    # the party size. Only the same group's new roster confirms conversion.
    def changed():
        current = state.group
        return current is None or current["guid"] != group["guid"] or current["raid"] == to_raid

    world.group_raid_convert(to_raid)
    if not world.play._wait(changed, 5.0):
        return "unconfirmed"
    if state.group is None or state.group["guid"] != group["guid"]:
        return "group_changed"
    return "converted"


def _start_check(world, state):
    group = state.group
    if group is None:
        raise ValueError("join a group first")
    who = str(world.char_guid)
    if who != group["leader_guid"] and not any(row["guid"] == who and row["assistant"] for row in group["members"]):
        return {"status": "not_sent", "reason": "not_leader_or_assistant", "request_sent": False}
    before = state.ready_check
    if before and before["status"] == "active":
        raise ValueError("a ready check is already active")

    def started():
        check = state.ready_check
        return (check is not None and check is not before and check["group_guid"] == group["guid"]
                and check["initiator_guid"] == who)

    world.ready_check()
    world.play._wait(lambda: started() or not state.group or state.group["guid"] != group["guid"], 5.0)
    return {"status": "started" if started() else "unconfirmed", "request_sent": True}


def _ready_command(world, state, args):
    if not args:
        return _start_check(world, state)
    check = state.ready_check
    if args == ["status"]:
        return {"status": check["status"] if check else "no_check", "request_sent": False}
    if args[0] != "wait" or len(args) > 2 or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError(READY_USAGE)
    timeout = float(args[1][8:]) if len(args) == 2 else READY_WAIT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("ready check timeout must be finite and positive")
    if check is None:
        return {"status": "no_check", "request_sent": False}

    world.play._wait(lambda: check["status"] == "completed" or state.ready_check is not check, timeout)
    if check["status"] == "completed":
        status = "completed"
    elif state.group is None or state.group["guid"] != check["group_guid"]:
        status = "group_changed"
    elif state.ready_check is not check:
        status = "replaced"
    else:
        status = "timed_out"
    return {"status": status, "request_sent": False, "awaited_check": _describe_ready_check(check)}


def _answer_check(world, state, args):
    check = state.ready_check
    if not check or check["status"] != "active":
        raise ValueError("there is no active ready check")
    whom = str(world.char_guid)
    if whom in check["answers"]:
        return {"status": "already_answered", "answer": check["answers"][whom]}
    value = args[0].lower() if args else "yes"
    choices = {"yes": True, "1": True, "accept": True, "no": False, "0": False, "decline": False}
    if value not in choices:
        raise ValueError("usage: ready [yes|no]")
    answer = "ready" if choices[value] else "not_ready"
    world.ready_check_confirm(choices[value])
    confirmed = world.play._wait(lambda: check["answers"].get(whom) == answer, 5.0)
    return {"status": "answered" if confirmed else "unconfirmed", "answer": answer}


def execute(world, command, args):
    state = world.party
    if command == "minimap-ping":
        emit_data(world, "minimap_ping_result", state.pings.run(world, args))
        return
    if command == "random-roll":
        emit_data(world, "random_roll_result", state.random_roll(world, args))
        return
    if command == "raid-marker":
        raid_markers.execute(world, args)
        return
    if command == "icon":
        result = raid_icons.execute(world, args)
        emit_data(world, "group_icon_result", dict(result, target_icons=state.target_icons()))
        return
    if command == "group-state":
        valid = not args or args == ["refresh"]
    elif command == "uninvite":
        valid = bool(args)
    elif command in {"invite", "leader", "group-member"}:
        valid = len(args) == 1
    elif command == "group-role":
        valid = (1 <= len(args) <= 2 and args[0].casefold() in DUTIES
                 and (len(args) == 1 or args[1].startswith("target=") and bool(args[1][7:])))
    elif command == "raid":
        valid = not args or (len(args) == 1 and args[0].lower() in {"raid", "group"})
    elif command in {"accept", "decline", "ready"}:
        valid = len(args) <= 1
    elif command == "ready-check":
        valid = True  # _ready_command parses the status and wait forms.
    else:
        valid = not args
    if not valid:
        raise ValueError(f"invalid arguments for {command}. Use help for the command syntax.")

    if command == "group-member":
        emit_data(world, "group_member", state.stats.query(world, state, args[0]))
        return
    if command == "group-state":
        status = raid_icons.refresh(world) if args else "observed"
        emit_data(world, "group_state", dict(state.snapshot(), refresh=status))
        return
    if command == "invite":
        result = _invite(world, state, args[0])
    elif command in {"accept", "decline"}:
        result = _respond(world, state, args, command == "accept")
    elif command == "uninvite":
        result = _uninvite(world, state, args)
    elif command in {"leave", "disband"}:
        result = _leave(world, state)
    elif command == "leader":
        result = _leader(world, state, args[0])
    elif command == "group-role":
        result = _set_role(world, state, args[0].casefold(), args[1][7:] if len(args) == 2 else None)
    elif command == "raid":
        to_raid = not args or args[0].lower() == "raid"
        result = {"requested_raid": to_raid, "status": _convert(world, state, to_raid)}
    elif command == "role-poll":
        result = _start_role_poll(world, state)
    elif command == "ready-check":
        result = _ready_command(world, state, args)
    else:
        result = _answer_check(world, state, args)
    emit_data(world, "group_action", {"command": command, **result, **state.snapshot()})
