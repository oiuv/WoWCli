"""Dungeon Finder proposals and confirmed instance transfers."""

import struct

from wowcli.gameplay import lfg_queue_packets as packets
from wowcli.session import emit_data


COMMANDS = {"lfg-accept", "lfg-teleport"}
REPLIES = {packets.PROPOSAL, packets.TELEPORT_DENIED, packets.PLAYER_REWARD}
TELEPORT = 0x1AA6


def _my_answer(proposal):
    return next((player["answer"] for player in proposal["players"] if player["self"]), None)


def _dungeon_info(world, dungeon_id):
    if dungeon_id is not None:
        try:
            return world.client_catalog.lookup("lfg-dungeon", dungeon_id) or {}
        except (OSError, ValueError, struct.error):
            pass
    return {}


def _instance(world):
    group = world.party.group
    if not group or not group.get("lfg"):
        return None
    dungeon_id = group.get("lfg_dungeon_id")
    info = _dungeon_info(world, dungeon_id)
    map_id = info.get("map_id")
    if map_id is not None and map_id < 0:
        map_id = None
    if map_id is None or world.map_id is None:
        position = "unknown"
    elif world.play.pending_worldport is not None:
        position = "loading"
    else:
        position = "inside" if world.map_id == map_id else "outside"
    return {"group_guid": group["guid"], "dungeon_id": dungeon_id, "name": info.get("name"),
            "map_id": map_id, "current_map_id": world.map_id, "position": position}


class LfgMatch:
    def __init__(self):
        self.pending = {}
        self.last_proposal = None
        self.last_completion = None
        self.teleport_denial = None

    def receive(self, world, opcode, reader):
        if opcode == packets.TELEPORT_DENIED:
            self.teleport_denial = packets.decode_teleport_denial(reader)
            emit_data(world, "lfg_teleport_denied", self.teleport_denial)
            return

        if opcode == packets.PLAYER_REWARD:
            completion = packets.decode_completion(reader)
            completion["name"] = _dungeon_info(world, completion["dungeon_id"]).get("name")
            completion["queue_name"] = _dungeon_info(world, completion["queue_dungeon_id"]).get("name")
            self.last_completion = completion
            world.events.append(("lfg_completed", completion["dungeon_id"]))
            emit_data(world, "lfg_completion", completion)
            return

        proposal = packets.decode_proposal(reader)
        proposal["name"] = _dungeon_info(world, proposal["dungeon_id"]).get("name")
        self.last_proposal = proposal
        if proposal["status"] == "pending":
            self.pending[proposal["id"]] = proposal
        else:
            self.pending.pop(proposal["id"], None)

        world.events.append(("lfg_proposal", proposal["id"]))
        world.emit("lfg", action="proposal", id=proposal["id"], state=proposal["code"],
                   players=len(proposal["players"]))
        emit_data(world, "lfg_proposal", proposal)

    def end_queue(self, queue_id):
        self.pending = {key: proposal for key, proposal in self.pending.items()
                        if proposal["queue_id"] != queue_id}

    def snapshot(self, world, queue_id):
        def matches(proposal):
            return queue_id is None or proposal["queue_id"] == queue_id

        last = self.last_proposal
        return {"proposals": [row for row in self.pending.values() if matches(row)],
                "last_proposal": last if last and matches(last) else None,
                "last_completion": self.last_completion if queue_id is None else None,
                "dungeon": _instance(world) if queue_id is None else None}

    def _find(self, proposal_id):
        if proposal_id in self.pending:
            return self.pending[proposal_id]
        if self.last_proposal and self.last_proposal["id"] == proposal_id:
            return self.last_proposal
        return None

    def answer(self, world, args):
        usage = "usage: lfg-accept PROPOSAL_ID|auto [decline]"
        if not 1 <= len(args) <= 2 or (args[0] != "auto" and not args[0].isdecimal()):
            raise ValueError(usage)
        choice = args[1].casefold() if len(args) == 2 else "yes"
        if choice not in {"yes", "accept", "1", "no", "decline", "0"}:
            raise ValueError(usage)
        accept = choice in {"yes", "accept", "1"}
        pending_ids = list(self.pending)
        if args[0] == "auto":
            if len(pending_ids) != 1:
                emit_data(world, "lfg_proposal_response",
                          {"status": "ambiguous" if pending_ids else "no_pending_proposal", "pending_ids": pending_ids})
                return
            proposal_id = pending_ids[0]
        else:
            proposal_id = int(args[0])

        proposal = self._find(proposal_id)
        result = {"proposal_id": proposal_id, "requested": "accepted" if accept else "declined"}
        if not proposal or proposal["status"] != "pending" or proposal_id not in self.pending:
            emit_data(world, "lfg_proposal_response", dict(result, status="no_pending_proposal", proposal=proposal))
            return
        if _my_answer(proposal) != "pending":
            emit_data(world, "lfg_proposal_response", dict(result, status="already_answered", proposal=proposal))
            return

        world.lfg_proposal_result(proposal, accept)

        def reply():
            current = self._find(proposal_id)
            if current and (_my_answer(current) != "pending" or current["status"] != "pending"):
                return current
            return None

        world.play._wait(reply, 5)
        updated = reply()
        status = "unconfirmed"
        if updated:
            if _my_answer(updated) == result["requested"]:
                status = result["requested"]
            elif updated["status"] == "failed":
                status = "failed"
        emit_data(world, "lfg_proposal_response", dict(result, status=status, proposal=updated))

    def teleport(self, world, args):
        if len(args) > 1 or (args and args[0] not in {"in", "out"}):
            raise ValueError("usage: lfg-teleport [in|out]")
        direction = args[0] if args else "in"
        before = _instance(world)
        result = {"direction": direction, "from_map_id": world.map_id}
        if before:
            if len(world.party.group["members"]) == 1:
                emit_data(world, "lfg_teleport", dict(result, status="group_has_one_member"))
                return
            if before["position"] == ("outside" if direction == "out" else "inside"):
                emit_data(world, "lfg_teleport", dict(result, status="already_there", dungeon=before))
                return

        previous_arrival, previous_denial = world.play.cross_map_arrival, self.teleport_denial
        world.send_packet(TELEPORT, b"\x80" if direction == "out" else b"\x00")
        world.emit("lfg", action="teleport", direction=direction)

        def arrival():
            landing = world.play.cross_map_arrival
            if not before or landing is None or landing is previous_arrival or landing["map_id"] != world.map_id:
                return None
            target = before["map_id"]
            if target is None or (landing["map_id"] == target) == (direction == "in"):
                return landing
            return None

        world.play._wait(lambda: arrival() is not None or self.teleport_denial is not previous_denial, 12)
        landed = arrival()
        denial = self.teleport_denial if self.teleport_denial is not previous_denial else None
        status = "arrived" if landed else "denied" if denial else "unconfirmed"
        emit_data(world, "lfg_teleport", dict(result, status=status, arrival=landed,
                                               denial=denial, dungeon=_instance(world)))
