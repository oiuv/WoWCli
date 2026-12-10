"""Master loot candidates and confirmed player-to-player loot awards."""

from collections import deque

from wowcli.gameplay import inventory, loot_packets as packets
from wowcli.session import emit_data


COMMANDS = {"loot-master-list", "master-give"}
MASTER_METHOD = 2
AWARD_TIMEOUT = 5.0


def _roster(world):
    group = world.party.group or {}
    master = group.get("looter_guid") if group.get("loot_method") == MASTER_METHOD else None
    names = {row["guid"]: row["name"] for row in group.get("members", ())}
    return master, names


class MasterLoot:
    def __init__(self):
        self.candidates = {}
        self.pushes = deque(maxlen=64)

    def receive(self, world, opcode, reader):
        if opcode == packets.MASTER_LIST:
            loot, recipients = packets.decode_master_list(reader)
            self.candidates[loot] = recipients
            if len(self.candidates) > 128:
                del self.candidates[next(iter(self.candidates))]
            _, names = _roster(world)
            emit_data(world, "loot_master_candidates", {
                "loot_guid": str(loot),
                "candidates": self._candidate_rows(recipients, names),
            })
        else:
            receipt = packets.decode_item_push(reader)
            self.pushes.append(receipt)
            emit_data(world, "loot_item_push", dict(receipt, is_self=receipt["recipient_guid"] == str(world.char_guid)))

    @staticmethod
    def _candidate_rows(recipients, names):
        return [{"guid": str(guid), "name": names.get(str(guid))} for guid in recipients]

    def _view(self, world, windows):
        master, names = _roster(world)
        rows = []
        for window in windows:
            loot = window["loot_guid"]
            candidates = self.candidates.get(loot)
            items = [dict(item, name=inventory.describe_item(world, 0, item["entry"], item["count"])["name"])
                     for item in window["items"] if item["slot_type"] == packets.MASTER_SLOT]
            rows.append({
                "loot_guid": str(loot), "source_guid": str(window["source_guid"]), "items": items,
                "candidates_observed": candidates is not None,
                "candidates": self._candidate_rows(candidates or (), names),
            })
        return {"master_guid": master, "can_assign": master == str(world.char_guid), "windows": rows}

    def _give(self, world, writer_type, loot, slot, recipient):
        if not 0 <= slot <= 255:
            raise ValueError("slot must be between 0 and 255")
        window = world.loot_state.windows.get(loot)
        if window is None:
            raise ValueError("use a loot GUID from a currently open window")
        item = next((row for row in window["items"]
                     if row["slot"] == slot and row["slot_type"] == packets.MASTER_SLOT), None)
        if item is None:
            raise ValueError("slot has no item marked for master loot")
        master, names = _roster(world)
        if master != str(world.char_guid):
            raise ValueError("the current character must be the group's assigned master looter")
        target = next((guid for guid, name in names.items()
                       if recipient == guid or recipient.casefold() == name.casefold()), None)
        candidates = self.candidates.get(loot)
        if candidates is None:
            raise ValueError("the realm has not supplied candidates for this loot window")
        if target is None or int(target) not in candidates:
            raise ValueError("recipient is not on the realm's candidate list for this loot window")

        self.pushes.clear()
        world.inventory_failure = None
        world.send_packet(packets.MASTER_GIVE, packets.master_give_packet(writer_type, loot, slot, int(target)))

        def receipt():
            return next((row for row in self.pushes if row["recipient_guid"] == target
                         and row["entry"] == item["entry"] and row["count"] == item["count"]
                         and row["random_property_id"] == item["random_property_id"]
                         and not (row["received"] or row["created"] or row["bonus"])), None)

        def rejection():
            failure = world.inventory_failure
            return failure[0] if failure and failure[1] == (0, 0) else None

        world.play._wait(lambda: (slot in window["removed"] and receipt() is not None) or rejection(), AWARD_TIMEOUT)
        awarded = receipt()
        slot_removed = slot in window["removed"]
        result = {"loot_guid": str(loot), "source_guid": str(window["source_guid"]),
                  "slot": slot, "entry": item["entry"], "count": item["count"],
                  "recipient_guid": target, "recipient_name": names[target], "slot_removed": slot_removed}
        if slot_removed and awarded is not None:
            return dict(result, status="awarded", receipt=awarded)
        if rejection():
            return dict(result, status="rejected", **inventory.failure_details(rejection()))
        return dict(result, status="unconfirmed", receipt=awarded)

    def execute(self, world, writer_type, command, args):
        if command == "loot-master-list":
            if len(args) > 1:
                raise ValueError("usage: loot-master-list [LOOT_GUID]")
            windows = world.loot_state.windows
            if args:
                window = windows.get(int(args[0]))
                if window is None:
                    raise ValueError("use a loot GUID from a currently open window")
                windows = (window,)
            else:
                windows = windows.values()
            emit_data(world, "loot_master_list", self._view(world, windows))
            return
        if len(args) != 3:
            raise ValueError("usage: master-give LOOT_GUID SLOT NAME_OR_GUID")
        result = self._give(world, writer_type, int(args[0]), int(args[1]), args[2])
        emit_data(world, "master_give_result", result)
