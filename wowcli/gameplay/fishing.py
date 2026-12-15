"""One ordinary fishing attempt using the realm's owned bobber and loot."""

import math
import struct
import time

from wowcli.gameplay import fish_pools, loot
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CUSTOM_ANIM, ESCAPED, NOT_HOOKED = 0x001F, 0x0227, 0x10BE
REPLIES = {CUSTOM_ANIM, ESCAPED, NOT_HOOKED}
COMMANDS = {"fish", "fish-state", "fish-pools"}
USAGE = "usage: fish [pool=GUID [preview=1]] [timeout=SECONDS]"
CANCEL_CHANNELING = 0x08C0
FISHING_CHANNELS = {131476, 131490}
FISHING_LOOT = 3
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
        self.pool = self.loot_source = None
        self.cast_sent = False

    def snapshot(self):
        return {"status": self.phase, "spell_id": self.spell,
                "bobber_guid": str(self.bobber) if self.bobber is not None else None,
                "bobber_position": self.position, "pool": self.pool, "loot_source_guid": self.loot_source,
                "cast_sent": self.cast_sent}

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

    def _cancel_fishing(self, world, play):
        if world.play is not play or world._mguid() != world.char_guid:
            return False
        activity = play.cast_control.active
        if activity is None or activity.kind != "channel" or activity.spell_id not in FISHING_CHANNELS:
            return False
        world.send_packet(CANCEL_CHANNELING, struct.pack("<I", activity.spell_id))
        return True

    def run(self, world, writer, money_field, timeout, *, pool_guid=None, preview=False):
        player = world.play
        if player.me() is None or player.is_dead():
            raise ValueError("the player must be alive and in the world")
        if world.loot_state.windows:
            raise ValueError("finish the current loot window before fishing")
        spell = next((value for value in FISHING_SPELLS if value in player.known_spells), None)
        if spell is None:
            raise ValueError("learn Fishing before casting a line")

        deadline = time.monotonic() + timeout
        pool = None
        if pool_guid is not None:
            status, pool = fish_pools.plan(world, self.bytes_field, pool_guid)
            if status != "ready" or preview:
                return {"status": status, "pool": pool, "cast_sent": False, "preview": preview}
            if world.play is not player or player.me() is None or player.is_dead() or world.loot_state.windows:
                return {"status": "character_unavailable", "pool": pool, "cast_sent": False}
            if time.monotonic() >= deadline:
                return {"status": "timed_out", "pool": pool, "cast_sent": False}
            world.move_face(math.atan2(pool["position"][1] - world.pos[1],
                                       pool["position"][0] - world.pos[0]) % math.tau)

        self.spell = spell
        self.phase = "casting"
        self.bobber = self.position = self.loot_source = None
        self.pool = pool
        self.previous_bobbers = {obj.guid for obj in player.objs.values() if self._owned_bobber(world, obj)}
        map_id = world.map_id if pool is not None else None
        self.cast_sent = True
        cast = world.casts.run(world, spell, None, min(5.0, max(0.0, deadline - time.monotonic())))
        if cast["status"] == "rejected":
            self.phase = "cast_rejected"
            return dict(self.snapshot(), reason=cast["reason"])
        def check():
            ended = self._cast_changed(world)
            if pool is not None and (self.phase in CAST_PHASES or self.phase == "bite"):
                reason = fish_pools.landing(world, self.bytes_field, pool_guid, map_id, pool["radius"], self.position)
                if reason is None and self.phase == "bite" and self.position is None:
                    reason = "bobber_position_unavailable"
                if reason:
                    self.phase = reason
                    return True
            return ended

        player._wait(check, max(0.0, deadline - time.monotonic()))
        if self.phase in CAST_PHASES:
            self.phase = "timed_out"
        if self.phase != "bite":
            if pool is not None and self.phase in {"missed_pool", "pool_unavailable",
                                                   "bobber_position_unavailable", "timed_out"}:
                return dict(self.snapshot(), cancel_requested=self._cancel_fishing(world, player))
            return self.snapshot()

        self.phase = "reeling"
        windows = world.loot_state
        windows.request(pool_guid if pool is not None else self.bobber)
        world.gameobject_use(self.bobber)
        player._wait(lambda: self.phase != "reeling" or windows.response == "rejected"
                     or (bool(windows.windows) and windows.pending_windows == 0), 5.0)
        if not windows.windows:
            if self.phase == "reeling":
                self.phase = "loot_rejected" if windows.response == "rejected" else "loot_unconfirmed"
            return self.snapshot()

        if pool is not None:
            sources = {window["source_guid"] for window in windows.windows.values()}
            self.loot_source = str(next(iter(sources))) if len(sources) == 1 else None
            if sources != {pool_guid} or any(window["loot_type"] != FISHING_LOOT for window in windows.windows.values()):
                self.phase = "different_loot_source"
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
        if command == "fish-pools":
            if len(args) > 1:
                raise ValueError("usage: fish-pools [RADIUS]")
            radius = float(args[0]) if args else 80.0
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius must be positive")
            emit_data(world, "fish_pools", fish_pools.nearby(world, self.bytes_field, radius))
            return
        try:
            options = dict(arg.split("=", 1) for arg in args)
            timeout = float(options.get("timeout", 30.0))
            pool_guid = int(options["pool"]) if "pool" in options else None
        except ValueError:
            raise ValueError(USAGE) from None
        preview = "preview" in options
        if (len(options) != len(args) or set(options) - {"pool", "preview", "timeout"}
                or preview and (options["preview"] != "1" or pool_guid is None)
                or pool_guid is not None and not 0 < pool_guid < 1 << 64):
            raise ValueError(USAGE)
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive")
        result = self.run(world, writer, money_field, timeout, pool_guid=pool_guid, preview=preview)
        emit_data(world, "fish_result", result)
