"""Ordinary player death recovery using the realm's corpse and ghost state."""

from dataclasses import asdict, dataclass
import math
import time

from wowcli.gameplay.death_recap import DeathRecap
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CORPSE_QUERY_REQUEST = 0x1FBE
CORPSE_QUERY_REPLY = 0x0E0B
DEATH_RELEASE_LOCATION = 0x1063
RETURN_TO_GRAVEYARD = 0x12EA
SELF_RES = 0x0360
CORPSE_RECLAIM_DELAY = 0x022A
DURABILITY_DAMAGE = 0x1E3E
PRE_RESURRECT = 0x19C0
AUTO_RELEASE_SECONDS = 6 * 60
REPLIES = {PRE_RESURRECT, CORPSE_QUERY_REPLY, DEATH_RELEASE_LOCATION, CORPSE_RECLAIM_DELAY, DURABILITY_DAMAGE}
COMMANDS = {"death-state", "death-recap", "self-res", "release-spirit", "graveyard-return",
            "corpse-location", "corpse-return", "corpse-reclaim"}
WATER_WALKING = 0x04000000
RECLAIM_RADIUS = 39.0
RETURN_RANGE = 30.0


@dataclass(frozen=True)
class CorpseLocation:
    map_id: int
    corpse_map_id: int
    position: tuple[float, float, float]


def decode_corpse_location(reader):
    guid = PacketGuid()
    guid.masks(reader, (0, 3, 2))
    found = reader.read_bit()
    guid.masks(reader, (5, 4, 1, 7, 6))
    guid.seqs(reader, (5,))
    z = reader.read_f32()
    guid.seqs(reader, (1,))
    map_id = reader.read_u32()
    guid.seqs(reader, (6, 4))
    x = reader.read_f32()
    guid.seqs(reader, (3, 7, 2, 0))
    corpse_map_id, y = reader.read_i32(), reader.read_f32()
    if reader.remaining():
        raise ValueError("unexpected corpse location trailer")
    return CorpseLocation(map_id, corpse_map_id, (x, y, z)) if found else None


class DeathRecovery:
    def __init__(self):
        self.recap = DeathRecap()
        self.corpse = None
        self.graveyard = None
        self.query_revision = 0
        self.graveyard_revision = 0
        self.reclaim_until = None
        self.durability_notice = None
        self.last_release = None
        self.requested_at = None
        self.release_remaining = None
        self.release_started = None

    def observe_life(self, *, unreleased, timer_flag, died_now):
        """Track the realm's six-minute timer only across an observed alive-to-dead transition."""
        if not unreleased:
            self.release_remaining = self.release_started = self.requested_at = None
            return
        if died_now:
            self.release_remaining = AUTO_RELEASE_SECONDS
            self.release_started = None
        if self.release_remaining is None:
            return
        if timer_flag and self.release_started is None:
            self.release_started = time.monotonic()
        elif not timer_flag and self.release_started is not None:
            self.release_remaining = max(0, self.release_remaining - (time.monotonic() - self.release_started))
            self.release_started = None

    def auto_release(self, world):
        if self.state(world) != "dead":
            return None
        estimate = None
        if self.release_started is not None:
            remaining = self.release_remaining - (time.monotonic() - self.release_started)
            estimate = max(0, math.ceil(remaining * 1000))
        return {"timer_visible": world.play.me().release_timer_visible, "estimated_remaining_ms": estimate}

    def _pre_resurrect(self, world, reader):
        guid = PacketGuid()
        guid.masks(reader, (1, 7, 5, 2, 6, 0, 3, 4))
        guid.seqs(reader, (5, 1, 7, 0, 6, 4, 2, 3))
        if reader.remaining():
            raise ValueError("unexpected spirit release trailer")
        # BuildPlayerRepop sends a zero GUID before ghost state, corpse creation and the graveyard transfer.
        now = time.monotonic()
        row = {"map_id": world.map_id, "position": world.pos,
               "request_age_ms": int((now - self.requested_at) * 1000) if self.requested_at is not None else None}
        self.last_release = row, now
        self.release_remaining = self.release_started = self.requested_at = None
        emit_data(world, "spirit_release_started", row)

    def receive(self, world, opcode, reader):
        if opcode == CORPSE_QUERY_REPLY:
            self.corpse = decode_corpse_location(reader)
            self.query_revision += 1
        elif opcode == DEATH_RELEASE_LOCATION:
            map_id = reader.read_u32()
            y, x, z = reader.read_f32(), reader.read_f32(), reader.read_f32()
            if reader.remaining():
                raise ValueError("unexpected graveyard location trailer")
            self.graveyard_revision += 1
            self.graveyard = None if map_id == 0xFFFFFFFF else (map_id, x, y, z)
            if self.graveyard is None:
                self.corpse = None
                self.reclaim_until = None
        elif opcode == PRE_RESURRECT:
            self._pre_resurrect(world, reader)
        elif opcode == DURABILITY_DAMAGE:
            percent = reader.read_u32()
            if reader.remaining():
                raise ValueError("unexpected durability notice trailer")
            # A reported zero can still accompany actual item durability loss.
            row = {"map_id": world.map_id, "reported_percent": percent}
            self.durability_notice = row, time.monotonic()
            emit_data(world, "death_durability", row)
        elif opcode == CORPSE_RECLAIM_DELAY:
            # A zero delay can arrive without its pending marker bit being flushed.
            remaining_ms = reader.read_u32() if reader.remaining() and not reader.read_bit() else 0
            if reader.remaining():
                raise ValueError("unexpected corpse reclaim delay trailer")
            self.reclaim_until = time.monotonic() + remaining_ms / 1000
            emit_data(world, "corpse_reclaim_delay", {"remaining_ms": remaining_ms})

    def query(self, world, timeout=6.0):
        revision = self.query_revision
        world.play.corpse_query()
        if not world.play._wait(lambda: self.query_revision != revision, timeout):
            return "timed_out"
        return "found" if self.corpse is not None else "not_found"

    def state(self, world):
        play = world.play
        if play.me() is None:
            return "unknown"
        if play.is_ghost():
            return "ghost"
        return "dead" if play.is_dead() else "alive"

    def distance(self, world):
        corpse = self.corpse
        if corpse and world.pos is not None and corpse.map_id == corpse.corpse_map_id == world.map_id:
            return math.dist(world.pos, corpse.position)
        return None

    def remaining_ms(self):
        if self.reclaim_until is None:
            return None
        return max(0, math.ceil((self.reclaim_until - time.monotonic()) * 1000))

    def snapshot(self, world):
        distance = self.distance(world)
        def recent(event):
            if event is not None:
                row, received = event
                return dict(row, age_ms=int((time.monotonic() - received) * 1000))
            return None

        return {
            "state": self.state(world), "self_res_spell_id": self.self_res_spell(world),
            "corpse": asdict(self.corpse) if self.corpse else None,
            "graveyard": {"map_id": self.graveyard[0], "position": self.graveyard[1:]} if self.graveyard else None,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "auto_release": self.auto_release(world), "last_spirit_release": recent(self.last_release),
            "reclaim_remaining_ms": self.remaining_ms(), "last_durability_notice": recent(self.durability_notice),
        }

    def self_res_spell(self, world):
        if self.state(world) != "dead":
            return None
        return world.play.me().self_res_spell_id

    def self_res(self, world, requested):
        state = self.state(world)
        if state != "dead":
            return state
        spell = self.self_res_spell(world)
        if not spell:
            return "unavailable"
        if requested is None:
            return "available"
        if spell != requested:
            return "spell_changed"
        # The wire request has no spell ID. The realm clears the offer even
        # if the cast fails, so a cleared field alone cannot confirm success.
        world.send_packet(SELF_RES, b"")
        if world.play._wait(lambda: self.state(world) == "alive", 12.0):
            return "resurrected"
        return "unconfirmed"

    def release(self, world):
        state = self.state(world)
        if state != "dead":
            return "already_released" if state == "ghost" else state
        world.release_spirit()
        if not world.play._wait(lambda: self.state(world) in ("ghost", "alive"), 12.0):
            return "timed_out"
        return "released" if self.state(world) == "ghost" else "resurrected"

    def return_to_graveyard(self, world):
        state = self.state(world)
        if state != "ghost":
            return state
        play = world.play
        arrival = play.teleport_arrival
        revision = self.graveyard_revision

        def returned():
            if self.state(world) == "alive":
                return True
            # The marker and teleport can arrive in either order, including
            # a new marker at exactly the same coordinates as the last one.
            return (self.state(world) == "ghost" and self.graveyard_revision != revision
                    and self.graveyard is not None and play.teleport_arrival is not arrival
                    and play.pending_worldport is None and world.map_id == self.graveyard[0]
                    and world.pos is not None and math.dist(world.pos, self.graveyard[1:]) < 2.0)

        world.send_packet(RETURN_TO_GRAVEYARD, b"")
        if not play._wait(returned, 12.0):
            return "unconfirmed"
        return "resurrected" if self.state(world) == "alive" else "returned"

    def return_via_entrance(self, world, timeout, preview):
        from wowcli.gameplay import travel

        state = self.state(world)
        if state != "ghost":
            return {"status": state}
        if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
            return {"status": "position_unavailable"}
        budget = travel.TravelDeadline(timeout)
        status = self.query(world, timeout=min(6.0, budget.remaining()))
        if status != "found":
            return {"status": status}
        if self.state(world) != "ghost" or world.play.pending_worldport is not None:
            return {"status": "context_changed"}
        body = self.corpse
        result = {"corpse_map_id": body.corpse_map_id, "marker_map_id": body.map_id,
                  "marker_position": body.position}
        if world.map_id == body.corpse_map_id:
            return dict(result, status="already_on_map")
        entrance = travel.corpse_entrance(world, body, budget.remaining, preview=preview)
        result["entrance"] = entrance
        status = entrance["status"]
        if status == "arrived":
            def recovered():
                return (world.play.pending_worldport is None and world.map_id == body.corpse_map_id
                        and self.state(world) == "alive")

            if not recovered() and budget.remaining():
                world.play._wait(recovered, min(5.0, budget.remaining()))
            status = "resurrected" if recovered() else "resurrection_unconfirmed"
        return dict(result, status=status)

    def return_or_reclaim(self, world, verb, timeout, *, via=None):
        state = self.state(world)
        if state != "ghost":
            return state
        if self.corpse is None:
            result = self.query(world)
            if result != "found":
                return result
        if self.state(world) != "ghost":
            return "resurrected"
        distance = self.distance(world)
        if distance is None:
            return "corpse_on_other_map" if world.pos is not None else "position_unavailable"
        if verb == "corpse-return":
            if distance >= RECLAIM_RADIUS:
                if via == "water":
                    from wowcli.gameplay import high_seas_ghost
                    result = high_seas_ghost.return_to_ship(world, self.corpse.position, timeout)
                    return result if self.state(world) == "ghost" else "resurrected"
                goal = self.corpse.position
                result = world.play.walk_to(lambda: goal, RETURN_RANGE, verb, [], timeout=timeout, fail="return",
                                            abort_fn=lambda: not world.play.is_ghost())
                if result == "no_path" and self.state(world) == "ghost":
                    return "no_path"
            if self.state(world) != "ghost":
                return "resurrected"
            distance = self.distance(world)
            return "in_range" if distance is not None and distance < RECLAIM_RADIUS else "not_in_range"
        if distance >= RECLAIM_RADIUS:
            return "too_far"
        if self.remaining_ms():
            return "waiting"
        # The realm finds the corpse by player ownership, even if the query omits a corpse GUID.
        world.reclaim_corpse(world.char_guid)
        if world.play._wait(lambda: self.state(world) == "alive", 10.0):
            return "resurrected"
        return "timed_out"

    def execute(self, world, verb, args, options):
        if verb == "death-recap":
            self.recap.execute(world, args, options)
            return
        if verb == "self-res":
            if (options or len(args) > 1 or
                    (args and (not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF))):
                raise ValueError("usage: self-res [SPELL_ID]")
            requested = int(args[0]) if args else None
            status = self.self_res(world, requested)
            emit_data(world, "self_res_result", dict(self.snapshot(world), status=status, requested_spell_id=requested))
            return
        is_return = verb == "corpse-return"
        entrance = is_return and options.get("via") == "entrance"
        accepted = {"timeout", "via"} if is_return else set()
        if entrance:
            accepted.add("preview")
        if (args or options.keys() - accepted or options.get("via") not in (None, "water", "entrance")
                or "preview" in options and options["preview"] != "1"):
            modes = " [via=water|via=entrance [preview=1]] [timeout=SECONDS]"
            raise ValueError("usage: " + verb + (modes if is_return else ""))
        timeout = float(options.get("timeout", 300))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("corpse-return timeout must be finite and positive")
        if entrance:
            preview = "preview" in options
            result = self.return_via_entrance(world, timeout, preview)
            emit_data(world, "corpse_return_result",
                      dict(self.snapshot(world), via="entrance", preview=preview, **result))
            return
        if verb == "death-state":
            emit_data(world, "death_state", self.snapshot(world))
            return
        if verb == "release-spirit":
            status = self.release(world)
        elif verb == "graveyard-return":
            status = self.return_to_graveyard(world)
        elif verb == "corpse-location":
            status = self.query(world)
        else:
            status = self.return_or_reclaim(world, verb, timeout, via=options.get("via"))
        emit_data(world, verb.replace("-", "_") + "_result", dict(self.snapshot(world), status=status))
