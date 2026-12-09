"""Observe and change player posture through native 18414 packets."""

import struct

from wowcli.session import emit_data


CHANGE, UPDATE = 0x03E6, 0x1C12
STAND, SIT, SLEEP, KNEEL = 0, 1, 3, 8
ACTIONS = {"stand": STAND, "sit": SIT, "sleep": SLEEP, "kneel": KNEEL}
COMMANDS = ACTIONS.keys() | {"posture"}
SEATED = {SIT, 2, SLEEP, 4, 5, 6, KNEEL}
NAMES = ("standing", "sitting", "sitting_chair", "sleeping", "sitting_low_chair",
         "sitting_medium_chair", "sitting_high_chair", "dead", "kneeling", "submerged")


def describe(value):
    name = NAMES[value] if value is not None and 0 <= value < len(NAMES) else None
    return {"posture": name, "posture_id": value}


class Posture:
    def __init__(self, field):
        self.field = field
        self.updates = 0

    def current(self, world):
        player = world.play.me()
        return player.u32(self.field) & 0xFF if player is not None else None

    def receive(self, world, body):
        if len(body) != 1:
            raise ValueError("invalid stand-state update length")
        value = body[0]
        self.updates += 1
        player = world.play.me()
        if player is not None:
            # The other bytes carry separate unit properties.
            player.fields[self.field] = (player.u32(self.field) & ~0xFF) | value
        emit_data(world, "posture_observed", describe(value))

    def stand_for_movement(self, world):
        if world._mguid() == world.char_guid and self.current(world) in SEATED:
            world.send_packet(CHANGE, struct.pack("<I", STAND))

    def execute(self, world, verb, args):
        if args:
            raise ValueError(f"{verb} does not take arguments")
        before = self.current(world)
        if verb == "posture":
            emit_data(world, "posture", describe(before))
            return
        if before is None:
            raise ValueError("player state has not arrived yet")

        requested = ACTIONS[verb]
        status = "already_set"
        if before != requested:
            updates = self.updates
            world.send_packet(CHANGE, struct.pack("<I", requested))
            confirmed = world.play._wait(
                lambda: self.updates > updates and self.current(world) == requested, 3.0)
            status = "confirmed" if confirmed else "unconfirmed"
        result = dict(describe(self.current(world)), requested=verb, status=status)
        emit_data(world, "posture_result", result)
