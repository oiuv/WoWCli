"""Send and observe native text emotes in a 18414 world session."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


SEND, BROADCAST = 0x07E9, 0x002E
COMMANDS = {"emote", "emotes"}


def decode_broadcast(reader):
    sender, target = PacketGuid(), PacketGuid()
    for guid, index in (
        (sender, 1), (target, 7), (sender, 6), (target, 5), (sender, 3), (target, 6),
        (target, 2), (sender, 7), (target, 0), (target, 1), (sender, 4), (sender, 2),
        (target, 3), (target, 4), (sender, 0), (sender, 5),
    ):
        guid.masks(reader, (index,))

    target.seqs(reader, (2, 1))
    sender.seqs(reader, (7, 4))
    target.seqs(reader, (7,))
    sender.seqs(reader, (5, 2))
    emote_id = reader.read_u32()
    for guid, order in (
        (sender, (6,)), (target, (0, 3)), (sender, (1,)), (target, (6,)),
        (sender, (0, 3)), (target, (5, 4)),
    ):
        guid.seqs(reader, order)
    variant = reader.read_u32()
    if reader.remaining():
        raise ValueError("invalid text emote broadcast length")
    return sender.value(), target.value(), emote_id, variant


def _search(value):
    return value.lstrip("/").casefold()


class Emotes:
    def __init__(self):
        self.names = None
        self.last_sent = None

    def _load_names(self, world):
        if self.names is None:
            try:
                self.names = world.client_catalog.emote_names()
            except (OSError, ValueError, struct.error):
                self.names = {}
        return self.names

    def receive(self, world, reader):
        sender, target, emote_id, variant = decode_broadcast(reader)
        event = {"sender_guid": str(sender), "target_guid": str(target) if target else None,
                 "emote_id": emote_id, "name": self._load_names(world).get(emote_id), "variant": variant}
        if sender == world.char_guid:
            self.last_sent = event
        emit_data(world, "emote_observed", event)

    def _resolve(self, world, query):
        if query.isdecimal():
            emote_id = int(query)
            if not 0 < emote_id <= 0xFFFFFFFF:
                raise ValueError("emote ID is out of range")
            return emote_id
        names = self._load_names(world)
        if not names:
            raise ValueError("emote names require EmotesText.dbc; use a numeric emote ID")
        match = next((emote_id for emote_id, name in names.items() if name == _search(query)), None)
        if match is None:
            raise ValueError("unknown emote name; use emotes FILTER to search")
        return match

    def execute(self, world, pack_guid, verb, args):
        if verb == "emotes":
            if len(args) > 1:
                raise ValueError("usage: emotes [NAME_OR_ID]")
            names = self._load_names(world)
            search = _search(args[0]) if args else ""
            if search.isdecimal():
                emote_id = int(search)
                matches = [(emote_id, names[emote_id])] if emote_id in names else []
            else:
                matches = [(emote_id, name) for emote_id, name in sorted(names.items()) if search in name]
            rows = [{"emote_id": emote_id, "name": name} for emote_id, name in matches]
            emit_data(world, "emotes", {"available": bool(names), "emotes": rows})
            return

        if not 1 <= len(args) <= 2:
            raise ValueError("usage: emote NAME_OR_ID [TARGET_GUID|self]")
        emote_id = self._resolve(world, args[0])
        target = 0
        if len(args) == 2:
            target = world.char_guid if args[1].casefold() == "self" else int(args[1])
            if not 0 < target <= 0xFFFFFFFFFFFFFFFF:
                raise ValueError("target GUID is out of range")
        target_guid = str(target) if target else None

        packed = pack_guid(target, (6, 7, 3, 2, 0, 5, 1, 4), (0, 5, 1, 4, 2, 3, 7, 6))
        self.last_sent = None
        world.send_packet(SEND, struct.pack("<II", emote_id, 0) + packed)
        observed = world.play._wait(lambda: self.last_sent is not None and self.last_sent["emote_id"] == emote_id, 3.0)
        result = {"status": "unconfirmed", "emote_id": emote_id,
                  "name": self._load_names(world).get(emote_id), "requested_target_guid": target_guid}
        if observed:
            result.update(self.last_sent)
            result["status"] = "confirmed" if result["target_guid"] == target_guid else "target_unconfirmed"
        emit_data(world, "emote_result", result)
