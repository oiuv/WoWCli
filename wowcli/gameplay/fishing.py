"""One ordinary fishing attempt using the realm's owned bobber and loot."""

import math
import time

from wowcli.gameplay import loot
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CUSTOM_ANIM, ESCAPED, NOT_HOOKED = 0x001F, 0x0227, 0x10BE
REPLIES = {CUSTOM_ANIM, ESCAPED, NOT_HOOKED}
COMMANDS = {"fish", "fish-state"}
BOBBER_TYPE = 17
FISHING_SPELLS = (131474, 110410, 88868, 51294, 33095, 18248, 7732, 7731, 7620)
CAST_PHASES = {"casting", "waiting"}


def decode_animation(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 7, 1, 0, 5, 3, 2))
    despawn = bool(reader.read_bit())
    guid.masks(reader, (6,))
    animation = reader.read_u32()
    guid.seqs(reader, (5, 6, 7, 3, 4, 0, 2, 1))
    if reader.remaining():
        raise ValueError("unexpected game object animation length")
    return guid.value(), animation, despawn


class Fishing:
    def __init__(self, owner_field, bytes_field):
        self.owner_field = owner_field
        self.bytes_field = bytes_field
        self.phase = "idle"
        self.spell = None
        self.bobber = None
        self.position = None
        self.previous_bobbers = set()

    def snapshot(self):
        return {"status": self.phase, "spell_id": self.spell,
                "bobber_guid": str(self.bobber) if self.bobber is not None else None,
                "bobber_position": self.position}

    def _owned_bobber(self, world, obj):
        return (obj.kind == "go" and (obj.u32(self.bytes_field) >> 8) & 0xFF == BOBBER_TYPE
                and obj.u64(self.owner_field) == world.char_guid)

    def _bind(self, obj):
        self.bobber = obj.guid
        self.position = obj.position()

    def receive(self, world, opcode, reader):
        if opcode != CUSTOM_ANIM:
            if self.phase in CAST_PHASES or self.phase in {"bite", "reeling"}:
                self.phase = "escaped" if opcode == ESCAPED else "not_hooked"
            return
        if self.phase not in CAST_PHASES:
            return
        guid, animation, despawn = decode_animation(reader)
        obj = world.play.objs.get(guid)
        if (not despawn and obj and guid not in self.previous_bobbers
                and self._owned_bobber(world, obj) and self.bobber in (None, guid)):
            self._bind(obj)
            self.phase = "bite"
            emit_data(world, "fishing_bite", dict(self.snapshot(), animation=animation))

    def _cast_changed(self, world):
        if self.phase == "casting":
            for obj in world.play.objs.values():
                if obj.guid not in self.previous_bobbers and self._owned_bobber(world, obj):
                    self._bind(obj)
                    self.phase = "waiting"
                    break
        if self.phase == "waiting" and self.bobber not in world.play.objs:
            self.phase = "interrupted"
        return self.phase not in CAST_PHASES

    def run(self, world, writer, money_field, timeout):
        player = world.play
        if player.me() is None or player.is_dead():
            raise ValueError("the player must be alive and in the world")
        if world.loot_state.windows:
            raise ValueError("finish the current loot window before fishing")
        spell = next((value for value in FISHING_SPELLS if value in player.known_spells), None)
        if spell is None:
            raise ValueError("learn Fishing before casting a line")

        self.spell = spell
        self.phase = "casting"
        self.bobber = self.position = None
        self.previous_bobbers = {obj.guid for obj in player.objs.values() if self._owned_bobber(world, obj)}
        deadline = time.monotonic() + timeout
        cast = world.casts.run(world, spell, None, min(5.0, timeout))
        if cast["status"] == "rejected":
            self.phase = "cast_rejected"
            return dict(self.snapshot(), reason=cast["reason"])
        player._wait(lambda: self._cast_changed(world), max(0.0, deadline - time.monotonic()))
        if self.phase in CAST_PHASES:
            self.phase = "timed_out"
        if self.phase != "bite":
            return self.snapshot()

        self.phase = "reeling"
        windows = world.loot_state
        windows.request(self.bobber)
        world.gameobject_use(self.bobber)
        player._wait(lambda: self.phase != "reeling" or windows.response == "rejected"
                     or (bool(windows.windows) and windows.pending_windows == 0), 5.0)
        if not windows.windows:
            if self.phase == "reeling":
                self.phase = "loot_rejected" if windows.response == "rejected" else "loot_unconfirmed"
            return self.snapshot()

        collected = loot.collect_all(world, writer, 0.0, money_field, keep_incomplete=True)
        caught = sum(row["count"] for row in collected["items"] if row["status"] == "taken")
        if collected["close_status"] == "open":
            self.phase = "loot_pending"
        else:
            self.phase = "caught" if caught else "empty"
        return dict(self.snapshot(), items_caught=caught, loot=collected)

    def execute(self, world, writer, money_field, command, args):
        if command == "fish-state":
            if args:
                raise ValueError("usage: fish-state")
            emit_data(world, "fish_state", self.snapshot())
            return
        if len(args) > 1 or (args and not args[0].startswith("timeout=")):
            raise ValueError("usage: fish [timeout=SECONDS]")
        timeout = float(args[0].split("=", 1)[1]) if args else 30.0
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        emit_data(world, "fish_result", self.run(world, writer, money_field, timeout))
