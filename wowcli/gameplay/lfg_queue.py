"""Character-scoped Dungeon Finder queue observations and commands."""

from wowcli.gameplay import lfg_eligibility, lfg_match, lfg_queue_packets as packets, lfg_vote
from wowcli.session import emit_data


REPLIES = {packets.OFFER_CONTINUE, packets.VOTE_UPDATE, packets.UPDATE, packets.WAIT, packets.JOIN_RESULT,
           packets.ROLE_CHOSEN, packets.ROLE_CHECK} | lfg_match.REPLIES
COMMANDS = {"lfg-vote", "lfg-status", "lfg-join", "lfg-leave", "lfg-roles"} | lfg_match.COMMANDS
UPDATE_STATES = {
    4: "role_check_aborted", 7: "role_check_failed", 8: "removed",
    9: "proposal_failed", 10: "proposal_declined", 11: "matched", 14: "matching",
    16: "member_offline", 17: "group_disbanded", 24: "joining", 25: "finished",
    43: "role_unavailable", 45: "join_failed", 52: "joining",
}
ACTIVE_STATES = {"joining", "queued", "matching"}
END_STATES = set(UPDATE_STATES.values()) - ACTIVE_STATES


def _roles(text):
    aliases = {"heal": "healer", "damage": "dps"}
    mask = 0
    for value in text.casefold().split(","):
        name = aliases.get(value, value)
        if name not in packets.ROLE_BITS:
            raise ValueError(f"unknown Dungeon Finder role {value!r}")
        mask |= packets.ROLE_BITS[name]
    if not mask & 0x0E:
        raise ValueError("choose at least one role from tank, healer, or dps")
    return mask


class LfgQueue:
    def __init__(self):
        self.queues = {}
        self.last_update = None
        self.join_result = None
        self.refresh_replies = None
        self.pending_leave = None
        self.role_check = None
        self.own_choice = None
        self.match = lfg_match.LfgMatch()
        self.last_continue_offer = None

    @property
    def current_id(self):
        return next(reversed(self.queues), None)

    def receive(self, world, opcode, reader):
        if opcode in lfg_match.REPLIES:
            self.match.receive(world, opcode, reader)
        elif opcode == packets.OFFER_CONTINUE:
            offer = packets.decode_continue_offer(reader)
            group = world.party.group or {}
            # The packet only carries a dungeon entry. Keep the matched
            # roster as context even if the leadership update arrives later.
            matches = group.get("lfg") and group.get("lfg_dungeon_id") == offer["dungeon_id"]
            offer["group_guid"] = group["guid"] if matches else None
            self.last_continue_offer = offer
            emit_data(world, "lfg_continue_offer", offer)
        elif opcode == packets.VOTE_UPDATE:
            lfg_vote.receive(world, packets.decode_vote(reader))
        elif opcode == packets.UPDATE:
            self._update(world, packets.decode_update(reader))
        elif opcode == packets.WAIT:
            wait = packets.decode_wait(reader)
            queue_id = wait["queue_id"]
            previous = self.queues.get(queue_id, {})
            self.queues[queue_id] = dict(previous, queue_id=queue_id, status="queued", wait=wait)
            emit_data(world, "lfg_queue_wait", wait)
        elif opcode == packets.JOIN_RESULT:
            self.join_result = packets.decode_join_result(reader)
            emit_data(world, "lfg_join_result", self.join_result)
        elif opcode == packets.ROLE_CHOSEN:
            choice = packets.decode_role_chosen(reader)
            members = (world.party.group or {}).get("members", ())
            choice["name"] = next((m["name"] for m in members if m["guid"] == choice["guid"]), None)
            choice["mine"] = choice["guid"] == str(world.char_guid)
            if choice["mine"]:
                self.own_choice = choice
            emit_data(world, "lfg_role_chosen", choice)
        elif opcode == packets.ROLE_CHECK:
            role_check = packets.decode_role_check(reader)
            group = world.party.group or {}
            names = {member["guid"]: member["name"] for member in group.get("members", ())}
            role_check["members"] = [dict(member, name=names.get(member["guid"])) for member in role_check["members"]]
            self.role_check = role_check
            world.emit("lfg", action="rolecheck")
            emit_data(world, "lfg_role_check", self.role_check)

    def _update(self, world, update):
        queue_id, code = update["queue_id"], update["update_code"]
        previous = self.queues.get(queue_id, {})
        status = "queued" if update["queued"] else UPDATE_STATES.get(code, "observed")
        self.last_update = dict(update, status=status)
        if status == "removed" and self.pending_leave and self.pending_leave["queue_id"] == queue_id:
            self.pending_leave["removal"] = self.last_update
        if code == packets.STATUS_UPDATE:
            if self.refresh_replies is not None:
                self.refresh_replies[queue_id] = self.last_update
            if not update["queued"] and previous.get("status") == "queued":
                self.queues.pop(queue_id, None)
        if status in ACTIVE_STATES:
            wait = previous.get("wait") if status == "queued" and previous.get("status") == "queued" else None
            self.queues[queue_id] = dict(self.last_update, wait=wait)
        elif status in END_STATES:
            self.queues.pop(queue_id, None)
            self.match.end_queue(queue_id)
        if update["queued"]:
            world.events.append(("lfg_queued", queue_id))
        world.emit("lfg", action="status", type=code, join=int(update["join"]), queued=int(update["queued"]),
                   dungeons=len(update["dungeon_ids"]), roles=update["role_mask"], queue_id=queue_id)
        emit_data(world, "lfg_queue_update", self.last_update)

    def _refresh(self, world, queue_id):
        # HandleLfgGetStatus sends one type-15 update per queue, without an
        # end marker. It sends nothing when the character is not using LFG.
        expected = set(self.queues) if queue_id is None else {queue_id}
        replies = {}
        self.refresh_replies = replies
        try:
            world.send_packet(packets.GET_STATUS)
            world.play._wait(lambda: bool(replies) and expected.issubset(replies), 3.0)
        finally:
            self.refresh_replies = None
        if queue_id is not None:
            replies = {key: row for key, row in replies.items() if key == queue_id}
        missing = sorted(expected.difference(replies))
        status = "unconfirmed" if not replies else "partial" if missing else "received"
        return {"status": status, "updates": list(replies.values()), "unconfirmed_queue_ids": missing}

    def _snapshot(self, world, queue_id):
        queues = list(self.queues.values())
        update, result, check = self.last_update, self.join_result, self.role_check
        if queue_id is not None:
            queues = [queue for queue in queues if queue["queue_id"] == queue_id]
            update = update if update and update["queue_id"] == queue_id else None
            result = result if result and result["queue_id"] == queue_id else None
            check = None  # The realm's role check packet has no queue ID.
        match = self.match.snapshot(world, queue_id)
        match["removal_vote"] = lfg_vote.snapshot(world) if queue_id is None else None
        group = world.party.group or {}
        offer = self.last_continue_offer
        show_offer = (queue_id is None and offer and offer["group_guid"] and group.get("lfg")
                      and group.get("guid") == offer["group_guid"]
                      and group.get("lfg_dungeon_id") == offer["dungeon_id"]
                      and group.get("leader_guid") == str(world.char_guid))
        match["last_continue_offer"] = offer if show_offer else None
        observed = queues or update or result or check or any(match.values())
        return {"status": "observed" if observed else "unobserved", "queues": queues,
                "last_update": update, "join_result": result, "role_check": check, **match}

    def _join(self, world, args):
        selectors = [arg for arg in args if not arg.startswith(("roles=", "preview="))]
        roles = [arg[6:] for arg in args if arg.startswith("roles=")]
        preview = [arg[8:] for arg in args if arg.startswith("preview=")]
        if len(selectors) != 1 or not selectors[0].isdecimal() or len(roles) != 1 or preview not in ([], ["0"], ["1"]):
            raise ValueError("usage: lfg-join DUNGEON_ID roles=ROLE[,ROLE] [preview=1]")
        dungeon_id = int(selectors[0])
        if not 0 < dungeon_id <= 0xFFFFFFFF or not dungeon_id & 0xFFFFFF:
            raise ValueError("invalid Dungeon Finder ID")
        dungeon_id &= 0xFFFFFF
        mask = _roles(roles[0])
        role_names = packets.role_names(mask)
        if preview == ["1"]:
            result = world.lfg_eligibility.preview_join(world, dungeon_id)
            emit_data(world, "lfg_join_preview", dict(result, roles=role_names))
            return
        if leader := lfg_eligibility.join_leader(world):
            emit_data(world, "lfg_join", {"status": "not_sent", "reason": "not_leader", "leader_guid": leader,
                                         "dungeon_id": dungeon_id, "roles": role_names, "result": None,
                                         "role_check": None})
            return
        old_result, old_check = self.join_result, self.role_check
        world.lfg_join(dungeon_id, roles=mask)

        def choosing_roles():
            return (self.role_check is not old_check and dungeon_id in self.role_check["dungeon_ids"] and
                    self.role_check["status"] == "choosing")

        world.play._wait(lambda: self.join_result is not old_result or choosing_roles(), 5)
        result = self.join_result if self.join_result is not old_result else None
        check = self.role_check if choosing_roles() else None
        status = result["status"] if result else "role_check" if check else "unconfirmed"
        emit_data(world, "lfg_join", {"status": status, "dungeon_id": dungeon_id, "roles": role_names,
                                     "result": result, "role_check": check})

    def _leave(self, world, args):
        if len(args) > 1 or (args and (not args[0].isdecimal() or not 0 < int(args[0]) <= 0xffffffff)):
            raise ValueError("usage: lfg-leave [QUEUE_ID]")
        queue_id = int(args[0]) if args else self.current_id
        result = {"queue_id": queue_id, "request_sent": False, "removal": None}
        if queue_id not in self.queues:
            return dict(result, status="not_sent", reason="queue_not_observed")
        leader = (world.party.group or {}).get("leader_guid")
        if leader and leader != str(world.char_guid):
            return dict(result, status="not_sent", reason="not_leader", leader_guid=leader)
        self.pending_leave = result
        try:
            world.lfg_leave(queue_id)
            result["request_sent"] = True
            world.play._wait(lambda: result["removal"] is not None, 4)
        finally:
            self.pending_leave = None
        return dict(result, status="removed" if result["removal"] else "unconfirmed")

    def _choose_roles(self, world, args):
        if len(args) != 1:
            raise ValueError("usage: lfg-roles ROLE[,ROLE]|none")
        mask = 0 if args[0].casefold() == "none" else _roles(args[0])
        check = self.role_check
        result = {"requested_roles": packets.role_names(mask), "requested_mask": mask,
                  "choice": None, "role_check_status": None}
        if not world.party.group:
            return dict(result, status="not_sent", reason="not_in_group")
        if not check or check["status"] != "choosing":
            return dict(result, status="not_sent", reason="no_role_check")

        previous = self.own_choice
        world.lfg_set_roles(mask)
        # Each member gets the individual selection followed by the group snapshot.
        world.play._wait(lambda: self.own_choice is not previous and self.role_check is not check, 3)
        if self.role_check is not check:
            result["role_check_status"] = self.role_check["status"]
        if self.own_choice is previous:
            return dict(result, status="unconfirmed")
        result["choice"] = self.own_choice
        if self.own_choice["role_mask"] != mask:
            return dict(result, status="unconfirmed", reason="different_roles")
        return dict(result, status="confirmed" if mask else "declined")

    def execute(self, world, verb, args):
        if verb == "lfg-join":
            self._join(world, args)
        elif verb == "lfg-leave":
            emit_data(world, "lfg_leave_result", self._leave(world, args))
        elif verb == "lfg-vote":
            emit_data(world, "lfg_vote", lfg_vote.execute(world, args))
        elif verb == "lfg-accept":
            self.match.answer(world, args)
        elif verb == "lfg-teleport":
            self.match.teleport(world, args)
        elif verb == "lfg-roles":
            emit_data(world, "lfg_roles_result", self._choose_roles(world, args))
        else:
            refresh = args[-1:] == ["refresh=1"]
            ids = args[:-1] if refresh else args
            if len(ids) > 1 or (ids and not ids[0].isdecimal()):
                raise ValueError("usage: lfg-status [QUEUE_ID] [refresh=1]")
            queue_id = int(ids[0]) if ids else None
            replies = self._refresh(world, queue_id) if refresh else None
            result = self._snapshot(world, queue_id)
            if replies is not None:
                result["refresh"] = replies
            emit_data(world, "lfg_status", result)
