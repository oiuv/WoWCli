"""Observe ranged automatic releases and cancellation in build 18414."""

import time

from wowcli.gameplay import targeting
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


SPELLS = (75, 5019)  # Auto Shot, Shoot (wand)
CANCEL = 0x1E0F
COMMANDS = {"auto-repeat-state", "auto-repeat-stop"}


def decode_cancel(reader):
    caster = PacketGuid()
    caster.masks(reader, (1, 3, 0, 4, 6, 7, 5, 2))
    caster.seqs(reader, (7, 6, 2, 5, 0, 4, 1, 3))
    guid = caster.value()
    if not guid or reader.remaining():
        raise ValueError("invalid auto-repeat cancellation")
    return guid


class AutoRepeat:
    def __init__(self):
        self.latest = {}

    def release(self, world, cast):
        if cast["spell_id"] not in SPELLS:
            return
        guid = int(cast["caster_guid"])
        if guid in world.play.objs:
            self.latest[guid] = (time.monotonic(), {
                "status": "fired", "spell_id": cast["spell_id"],
                "target_guid": cast["target_guid"], "server_time_ms": cast["server_time_ms"],
            })

    def cancelled(self, world, reader):
        guid = decode_cancel(reader)
        if guid in world.play.objs:
            self.latest[guid] = (time.monotonic(), {"status": "cancelled"})
            emit_data(world, "auto_repeat_cancelled", {"unit_guid": str(guid)})

    def forced_stop(self, world):
        guid = world.char_guid
        world.play.auto_shot.clear()
        previous = self.latest.get(guid)
        if previous and previous[1]["status"] in ("fired", "stop_requested"):
            self.latest[guid] = (time.monotonic(), {"status": "forced_stop"})

    def requested(self, guid):
        # SendAutoRepeatCancel broadcasts to other clients. Locally the send
        # alone cannot establish that the realm actually ended a repeat.
        if guid:
            self.latest[guid] = (time.monotonic(), {"status": "stop_requested"})

    def snapshot(self, world, args):
        unit, wait = targeting.watch_args(world, args, "auto-repeat-state")
        guid = unit.guid
        before = self.latest.get(guid)
        if wait:
            world.play._wait(lambda: world.play.objs.get(guid) is not unit or self.latest.get(guid) is not before,
                             wait, step=0.05)
            if world.play.objs.get(guid) is not unit:
                return {"status": "left_view", "unit_guid": str(guid)}
            if self.latest.get(guid) is before:
                return {"status": "timed_out", "unit_guid": str(guid)}
        if guid not in self.latest:
            return {"status": "unobserved", "unit_guid": str(guid)}
        observed_at, data = self.latest[guid]
        return dict(data, unit_guid=str(guid), age_ms=int((time.monotonic() - observed_at) * 1000))

    def execute(self, world, verb, args):
        if verb == "auto-repeat-state":
            emit_data(world, "auto_repeat_state", self.snapshot(world, args))
            return
        if args:
            raise ValueError("usage: auto-repeat-stop")
        world.cancel_auto_repeat()
        world.play.auto_shot.clear()
        emit_data(world, "auto_repeat_stop", {"status": "stop_requested", "request_sent": True})
