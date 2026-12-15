"""Play native animations and observe one-shot gestures or held poses."""

from collections import deque
import math
import struct
import time

from wowcli.gameplay import targeting
from wowcli.session import emit_data


REQUEST, BROADCAST = 0x1924, 0x0987
COMMANDS = {"emote-animations", "emote-animate", "emote-animation-state"}


def decode_broadcast(reader):
    animation_id, guid = reader.read_u32(), reader.read_u64()
    if reader.remaining() or not animation_id or not guid:
        raise ValueError("invalid animation broadcast")
    return animation_id, guid


class Animations:
    def __init__(self):
        self.catalog = None
        self.recent = deque(maxlen=100)
        self.expected = None
        self.echo = None

    def _load(self, world):
        if self.catalog is None:
            try:
                self.catalog = world.client_catalog.emote_animations()
            except (OSError, ValueError, struct.error):
                self.catalog = {}
        return self.catalog

    def _animation(self, world, animation_id):
        return self._load(world).get(animation_id, {"id": animation_id, "name": None})

    def receive(self, world, reader):
        animation_id, guid = decode_broadcast(reader)
        now = time.monotonic()
        guid_text = str(guid)
        unit = world.play.objs.get(guid)
        # A working NPC can send the same animation on every world update.
        # Keep individual player gestures and the first NPC broadcast in a burst.
        if unit is not None and unit.kind == "unit":
            for previous_time, previous in reversed(self.recent):
                if now - previous_time >= 0.5:
                    break
                if previous["sender_guid"] == guid_text and previous["animation"]["id"] == animation_id:
                    return
        event = {"kind": "one_shot", "sender_guid": guid_text, "animation": self._animation(world, animation_id)}
        self.recent.append((now, event))
        if guid == world.char_guid and animation_id == self.expected:
            self.echo = event
        emit_data(world, "emote_animation", event)

    def _resolve(self, world, query):
        if query.isdecimal():
            value = int(query)
            if value > 0xFFFFFFFF:
                raise ValueError("animation ID is out of range")
            return value
        matches = [value for value, row in self._load(world).items() if row["name"].casefold() == query.casefold()]
        if len(matches) != 1:
            raise ValueError("use an animation ID or an exact name from emote-animations")
        return matches[0]

    def execute(self, world, pose_field, verb, args):
        if verb == "emote-animations":
            if len(args) > 1:
                raise ValueError("usage: emote-animations [NAME_OR_ID]")
            catalog = self._load(world)
            query = args[0].casefold() if args else ""
            if query.isdecimal():
                row = catalog.get(int(query))
                rows = [row] if row else []
            else:
                rows = [row for _, row in sorted(catalog.items()) if query in row["name"].casefold()]
            emit_data(world, "emote_animations", {"available": bool(catalog), "animations": rows})
            return

        if verb == "emote-animation-state":
            if len(args) > 1:
                raise ValueError("usage: emote-animation-state [NAME_OR_GUID]")
            unit = targeting.visible_unit(world, args[0] if args else None)
            guid = str(unit.guid)
            recent = [row for _, row in self.recent if row["sender_guid"] == guid]
            pose = unit.u32(pose_field)
            emit_data(world, "emote_animation_state", {
                "guid": guid, "pose": self._animation(world, pose) if pose else None, "recent": recent[-10:],
            })
            return

        if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("wait=")):
            raise ValueError("usage: emote-animate NAME_OR_ID [wait=SECONDS]")
        animation_id = self._resolve(world, args[0])
        wait = float(args[1][5:]) if len(args) == 2 else 3.0
        if not math.isfinite(wait) or wait <= 0:
            raise ValueError("animation wait must be finite and positive")
        unit = targeting.visible_unit(world, None)
        previous = unit.u32(pose_field)
        animation = self._animation(world, animation_id)
        if previous == animation_id and animation.get("mode") != "one_shot":
            result = {"status": "already_active", "kind": "pose", "sent": False}
        else:
            result = self._play(world, pose_field, animation_id, previous, wait)
        emit_data(world, "emote_animation_result", {"animation": animation, "previous_pose_id": previous, **result})

    def _play(self, world, pose_field, animation_id, previous, wait):
        self.expected, self.echo = animation_id, None
        kind = None

        def observed():
            nonlocal kind
            if self.echo is not None:
                kind = "one_shot"
                return True
            unit = world.play.objs.get(world.char_guid)
            if unit is not None and animation_id != previous and unit.u32(pose_field) == animation_id:
                kind = "pose"
                return True
            return False

        try:
            world.send_packet(REQUEST, struct.pack("<I", animation_id))
            confirmed = world.play._wait(observed, wait)
        finally:
            self.expected, self.echo = None, None
        return {"status": "confirmed" if confirmed else "unconfirmed", "kind": kind, "sent": True}
