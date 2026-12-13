"""Party minimap pings for 5.4.8, including PlayerBots gathering signals."""

import math
import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


SEND, UPDATE = 0x0837, 0x168F
LIMIT = 32 * 533.3333 - 0.5  # GridDefines.h, IsValidMapCoord
USAGE = "usage: minimap-ping [here|X,Y|wait=SECONDS]"


def _valid(x, y):
    return all(math.isfinite(v) and abs(v) <= LIMIT for v in (x, y))


def decode(reader):
    y, x = reader.read_f32(), reader.read_f32()
    sender = PacketGuid()
    sender.masks(reader, (0, 5, 2, 7, 1, 3, 6, 4))
    sender.seqs(reader, (6, 5, 7, 2, 0, 3, 1, 4))
    if reader.remaining() or not sender.value() or not _valid(x, y):
        raise ValueError("invalid minimap ping")
    return str(sender.value()), x, y


def _objects(play, x, y):
    # RevealGatheringItemAction sends the node's world X and Y. A ping
    # contains no height or object ID, so report candidates only.
    rows = []
    for obj in play.objs.values():
        if obj.kind != "go":
            continue
        point = obj.position()
        if point and math.hypot(point[0] - x, point[1] - y) <= 1:
            rows.append({"guid": str(obj.guid), "entry": obj.entry, "position": point})
    return rows


def _parse(args):
    if not args:
        return None, None
    if len(args) != 1:
        raise ValueError(USAGE)
    arg = args[0]
    if arg.startswith("wait="):
        seconds = float(arg[5:])
        if math.isfinite(seconds) and seconds > 0:
            return None, seconds
    elif arg == "here":
        return arg, None
    elif arg.count(",") == 1:
        point = tuple(map(float, arg.split(",")))
        if _valid(*point):
            return point, None
    raise ValueError(USAGE)


class MinimapPings:
    def __init__(self):
        self.latest = None
        self.received = 0.0

    def roster_changed(self, group):
        if self.latest and (not group or self.latest["group_guid"] != group["guid"] or
                            not any(m["guid"] == self.latest["sender_guid"] for m in group["members"])):
            self.latest = None

    def receive(self, world, reader):
        sender, x, y = decode(reader)
        group = world.party.group
        if not group or sender == str(world.char_guid):
            return
        member = next((m for m in group["members"] if m["guid"] == sender), None)
        if not member:
            return
        unit = world.play.objs.get(int(sender))
        # No map ID on the wire. Only associate a map when the sender is in view.
        visible = unit is not None and unit.kind == "player" and world.play.pending_worldport is None
        self.latest = {"group_guid": group["guid"], "sender_guid": sender, "sender": member["name"],
                       "x": x, "y": y, "map_id": world.map_id if visible else None,
                       "possible_objects": _objects(world.play, x, y) if visible else []}
        self.received = time.monotonic()
        emit_data(world, "minimap_ping", self.latest)

    def run(self, world, args):
        point, seconds = _parse(args)
        group = world.party.group
        if not group:
            return {"status": "not_grouped"}
        if point is not None:
            if point == "here":
                if not world.pos or world.play.pending_worldport is not None or not _valid(*world.pos[:2]):
                    return {"status": "position_unavailable"}
                point = world.pos[:2]
            x, y = point
            # The realm broadcasts to the other group members without an acknowledgement.
            world.send_packet(SEND, struct.pack("<ffB", y, x, group["slot"]))
            return {"status": "sent", "group_guid": group["guid"], "x": x, "y": y}

        if seconds is not None:
            before = self.latest

            def changed():
                active = world.party.group
                return (not active or active["guid"] != group["guid"]
                        or self.latest is not None and self.latest is not before)

            world.play._wait(changed, seconds)
            if not world.party.group or world.party.group["guid"] != group["guid"]:
                return {"status": "group_changed"}
            if self.latest is None or self.latest is before:
                return {"status": "timed_out"}
        if self.latest is None:
            return {"status": "empty"}
        return dict(self.latest, status="observed", age_ms=int((time.monotonic() - self.received) * 1000))
