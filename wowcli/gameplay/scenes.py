"""Server-initiated scripted scenes for build 18414."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


PLAY, CANCEL = 0x1C3A, 0x120E
COMPLETE, SKIP = 0x0087, 0x1087
NOT_CANCELABLE = 0x04
USAGE = "scene status | complete [INSTANCE_ID] | skip [INSTANCE_ID]"


def decode_play(reader):
    # SceneMgr::PlaySceneByTemplate writes Y, Z, X and inverted presence bits.
    y, z, x = reader.read_f32(), reader.read_f32(), reader.read_f32()
    flags, instance, facing, scene, package = (not reader.read_bit() for _ in range(5))
    reader.read_bit()  # Reserved.
    transport = PacketGuid()
    transport.masks(reader, (3, 2, 6, 4, 7, 1, 5, 0))
    transport.seqs(reader, (6, 3, 5, 4, 1, 2, 0, 7))
    playback_flags = reader.read_u32() if flags else 0
    orientation = reader.read_f32() if facing else 0.0
    scene_id = reader.read_u32() if scene else 0
    instance_id = reader.read_u32() if instance else 0
    package_id = reader.read_u32() if package else 0
    if reader.remaining() or not instance_id or not package_id:
        raise ValueError("invalid play-scene packet")
    return {
        "scene_id": scene_id, "instance_id": instance_id, "package_id": package_id,
        "flags": playback_flags, "skippable": not (playback_flags & NOT_CANCELABLE),
        "position": (x, y, z), "orientation": orientation,
        "transport_guid": str(transport.value()) if transport.value() else None,
    }


class Scenes:
    """Track only the current character's outstanding playback requests."""

    def __init__(self):
        self.active = {}

    def receive(self, world, op, reader):
        if op == PLAY:
            scene = decode_play(reader)
            self.active[scene["instance_id"]] = scene
            emit_data(world, "scene_started", scene)
        else:
            instance_id = 0 if reader.read_bit() else reader.read_u32()
            if reader.remaining():
                raise ValueError("unexpected cancel-scene trailer")
            # CANCEL_AT_END also sends this after a normal completion.
            self.active.pop(instance_id, None)
            emit_data(world, "scene_stopped", {"instance_id": instance_id})

    def execute(self, world, args):
        if not args or args == ["status"]:
            emit_data(world, "scene_state", {"active": list(self.active.values())})
            return
        action = args[0]
        if action not in ("complete", "skip") or len(args) > 2:
            raise ValueError(f"usage: {USAGE}")
        if len(args) == 2:
            if not args[1].isdecimal() or not 0 < int(args[1]) <= 0xFFFFFFFF:
                raise ValueError("expected a positive scene instance ID")
            instance_id = int(args[1])
        elif len(self.active) > 1:
            emit_data(world, "scene_result", {"action": action, "status": "select_instance",
                                              "instance_ids": list(self.active)})
            return
        else:
            instance_id = next(iter(self.active), None)

        scene = self.active.get(instance_id)
        if scene is None:
            status = "not_active"
        elif action == "skip" and not scene["skippable"]:
            status = "not_skippable"
        else:
            # A zero presence bit precedes the nonzero little-endian ID.
            opcode = COMPLETE if action == "complete" else SKIP
            world.send_packet(opcode, struct.pack("<BI", 0, instance_id))
            del self.active[instance_id]
            status = "sent"
        emit_data(world, "scene_result", {"action": action, "instance_id": instance_id, "status": status})
