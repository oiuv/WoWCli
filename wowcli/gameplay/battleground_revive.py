"""Battleground spirit-guide queues and resurrection waves for build 18414."""

import math
import time

from wowcli.gameplay import aura_cancel, pvp, pvp_scoreboard
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


QUERY, QUEUE, TIMER = 0x03F1, 0x12D8, 0x188E
DEFAULT_TIMEOUT = 60
_COMMAND = "bg-resurrect"
_QUEUE_AURA = 2584
_SPIRIT_GUIDES = {"alliance": 13116, "horde": 13117}


def decode_timer(reader):
    guid = PacketGuid()
    guid.masks(reader, (5, 2, 7, 6, 1, 0, 3, 4))
    guid.seqs(reader, (2, 3, 5, 4, 6))
    milliseconds = reader.read_u32()
    guid.seqs(reader, (7, 0, 1))
    if reader.remaining() or not guid.value() or milliseconds > 30000:
        raise ValueError("invalid battleground resurrection timer")
    return guid.value(), milliseconds


class BattlegroundRevive:
    def __init__(self):
        self.reset()

    def reset(self):
        self.timer = None
        self.death_at = None
        self.request_at = None

    def observe_death(self):
        self.reset()
        self.death_at = time.monotonic()

    def receive(self, world, reader):
        if world.map_id not in pvp.BATTLEGROUND_MAPS:
            return
        guid, milliseconds = decode_timer(reader)
        self.timer = (guid, time.monotonic() + milliseconds / 1000)
        emit_data(world, "battleground_revive_timer", {"guide_guid": str(guid), "remaining_ms": milliseconds})

    @staticmethod
    def queue_aura_at(world):
        auras = world.play.combat.auras.get(world.char_guid, {}).values()
        return max((received for received, aura in auras if aura["spell_id"] == _QUEUE_AURA), default=None)

    def queued(self, world):
        last_aura = self.queue_aura_at(world)
        since = self.request_at or self.death_at or 0.0
        return last_aura is not None and last_aura >= since

    def recover(self, world, writer_type, encode_guid, timeout):
        play = world.play
        map_id = world.map_id
        if map_id not in pvp.BATTLEGROUND_MAPS:
            return {"status": "outside_battleground"}
        if play.me() is None:
            return {"status": "character_unavailable"}
        if not play.is_dead():
            return {"status": "already_alive"}

        deadline = time.monotonic() + timeout
        details = {}

        def remaining():
            return max(0.0, deadline - time.monotonic())

        def blocked():
            if world.map_id != map_id or play.pending_worldport is not None:
                return "left_battleground"
            if world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"]:
                return "match_finished"
            if not remaining():
                return "timed_out"
            return None

        def outcome():
            if world.map_id == map_id and not play.is_dead():
                return "resurrected"
            return blocked()

        def result(status):
            return dict(details, status=status, queued=play.is_dead() and self.queued(world))

        if error := blocked():
            return result(error)
        if not play.is_ghost():
            world.release_spirit()
            play._wait(lambda: outcome() or play.is_ghost(), min(12, remaining()))
            if state := outcome():
                return result(state)
            if not play.is_ghost():
                return result("release_unconfirmed")

        player = pvp_scoreboard.refresh_player(world, min(4.0, remaining()))
        if state := outcome():
            return result(state)
        if player is None:
            return result("team_unconfirmed")
        entry = _SPIRIT_GUIDES[player["team"]]

        def guide():
            # Battleground spirit guides are spawned with DEAD state by the realm.
            return play.nearest(entry, ("unit",), lambda obj: obj.position() is not None)

        play._wait(lambda: outcome() or guide() is not None, min(6, remaining()))
        if state := outcome():
            return result(state)
        healer = guide()
        if healer is None:
            return result("guide_unavailable")
        guid = healer.guid

        def destination():
            obj = play.objs.get(guid)
            return obj.position() if obj is not None else None

        walked = play.walk_to(destination, 4.0, _COMMAND, [], timeout=remaining(), abort_fn=outcome,
                              fail="return", require_path=True)
        if state := outcome():
            return result(state)
        pos = destination()
        if walked != "ok" or pos is None or math.dist(world.pos, pos) > 5.0:
            return result("guide_unreachable")
        details.update(guide_entry=entry, guide_guid=str(guid), team=player["team"])

        self.timer = None
        if self.request_at is None and not self.queued(world):
            # Some 18414 realms leave this aura behind when the previous wave resurrects the player.
            # Remove it before joining a new wave: replacing it can remove the newly added queue entry.
            if self.queue_aura_at(world) is not None:
                world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer_type, world.char_guid, _QUEUE_AURA))
                play._wait(lambda: outcome() or self.queue_aura_at(world) is None, min(3, remaining()))
                if state := outcome():
                    return result(state)
                if self.queue_aura_at(world) is not None:
                    return result("stale_queue_unconfirmed")
            self.request_at = time.monotonic()
            world.send_packet(QUEUE, encode_guid(guid, (5, 4, 0, 2, 7, 1, 6, 3), (1, 7, 6, 2, 4, 3, 0, 5)))
        world.send_packet(QUERY, encode_guid(guid, (5, 6, 0, 4, 1, 2, 7, 3), (0, 2, 6, 7, 1, 5, 3, 4)))

        def timer_ready():
            return self.timer is not None and self.timer[0] == guid

        play._wait(lambda: outcome() or (self.queued(world) and timer_ready()), min(4, remaining()))
        if state := outcome():
            return result(state)
        if timer_ready():
            details["wave_remaining_ms"] = max(0, math.ceil((self.timer[1] - time.monotonic()) * 1000))
        confirmed = self.queued(world)
        event = "battleground_revive_queued" if confirmed else "battleground_revive_requested"
        emit_data(world, event, dict(details, queued=confirmed))
        play._wait(outcome, remaining())
        return result(outcome() or "timed_out")

    def execute(self, world, writer_type, encode_guid, rest):
        if len(rest) > 1 or (rest and not rest[0].startswith("timeout=")):
            raise ValueError("usage: bg-resurrect [timeout=SECONDS]")
        timeout = float(rest[0].partition("=")[2]) if rest else DEFAULT_TIMEOUT
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("bg-resurrect timeout must be finite and positive")
        return self.report(world, writer_type, encode_guid, timeout)

    def report(self, world, writer_type, encode_guid, timeout):
        result = self.recover(world, writer_type, encode_guid, timeout)
        emit_data(world, "battleground_revive_result", result)
        return result
