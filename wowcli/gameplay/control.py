"""Personal loss-of-control notices for build 18414."""

import math
from collections import deque

from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


UNIT_FLAG_SILENCED = 0x2000
UNIT_FLAG_PACIFIED = 0x20000
UNIT_FLAG_STUNNED = 0x40000
UNIT_FLAG_CONFUSED = 0x400000
UNIT_FLAG_FLEEING = 0x800000
CASTER_FLAGS = ((UNIT_FLAG_SILENCED, "silenced"), (UNIT_FLAG_PACIFIED, "pacified"),
                (UNIT_FLAG_STUNNED, "stunned"), (UNIT_FLAG_CONFUSED, "confused"), (UNIT_FLAG_FLEEING, "fleeing"))

AURA, ADD, REMOVE = 0x049A, 0x0C13, 0x1E13
CLIENT_CONTROL, ACTIVE_MOVER = 0x1043, 0x0C6D
OPCODES = (AURA, ADD, REMOVE, ACTIVE_MOVER)
TYPES = ("none", "possess", "confuse", "charm", "fear", "lost_control", "pacify",
         "root", "silence", "pacify_and_silence", "disarm", "interrupt", "stun")
MECHANICS = ("none", "charm", "disoriented", "disarm", "distract", "fear", "grip", "root",
             "slow_attack", "silence", "sleep", "snare", "stun", "freeze", "knockout", "bleed",
             "bandage", "polymorph", "banish", "shield", "shackle", "mount", "infected", "turn",
             "horror", "invulnerability", "interrupt", "daze", "discovery", "immune_shield",
             "sapped", "enraged", "wounded")


def _effect(kind, mechanic):
    return {"type_id": kind, "type": TYPES[kind] if kind < len(TYPES) else None,
            "mechanic_id": mechanic, "mechanic": MECHANICS[mechanic] if mechanic < len(MECHANICS) else None}


def _aura_rows(reader):
    count = reader.read_bits(22)
    if not 1 <= count <= 64:
        raise ValueError("invalid control effect count")
    headers = [(reader.read_bits(8), reader.read_bits(8)) for _ in range(count)]
    # AuraApplication::ClientUpdate checks both spell and effect mechanics.
    rows = [(kind, mechanic, reader.read_u8(), reader.read_u8()) for kind, mechanic in headers]
    if reader.remaining() or any(index >= 32 for _, _, index, _ in rows):
        raise ValueError("invalid control effect data")
    return list(dict.fromkeys(rows))


def _direct(reader, add):
    guid = PacketGuid()
    if add:
        spell, damage_class = reader.read_u32(), reader.read_u32()
        base, maximum = reader.read_i32(), reader.read_i32()
        guid.masks(reader, (5,))
        mechanic = reader.read_bits(8)
        guid.masks(reader, (7, 2, 1, 6, 3, 4))
        kind = reader.read_bits(8)
        guid.masks(reader, (0,))
        guid.seqs(reader, (4, 2, 5, 6, 0, 7, 1, 3))
        result = dict(_effect(kind, mechanic), event="added", caster_guid=str(guid.value()),
                      spell_id=spell, base_duration_ms=base, max_duration_ms=maximum)
    else:
        guid.masks(reader, (1, 3, 2, 5, 4))
        mechanic = reader.read_bits(8)
        guid.masks(reader, (7, 0, 6))
        guid.seqs(reader, (1, 0, 3, 6, 2, 4))
        damage_class = reader.read_u32()
        guid.seqs(reader, (5, 7))
        result = {"event": "removed", "target_guid": str(guid.value()), "mechanic_id": mechanic,
                  "mechanic": MECHANICS[mechanic] if mechanic < len(MECHANICS) else None}
    if reader.remaining():
        raise ValueError("unexpected control notice trailer")
    return dict(result, damage_class=damage_class)


def decode_control(reader):
    guid = PacketGuid()
    guid.masks(reader, (2, 7))
    allow = bool(reader.read_bit())
    guid.masks(reader, (0, 3, 6, 5, 1, 4))
    guid.seqs(reader, (1, 5, 7, 4, 2, 6, 3, 0))
    if not guid.value() or reader.remaining():
        raise ValueError("invalid client control update")
    return guid.value(), allow


class MovementControl:
    """Observe SetClientControl and SetMover without changing outbound movement."""

    def __init__(self):
        self.guid = None
        self.allowed = None
        self.active = None

    def suspended(self, world):
        """Wait only for a known loss of control or a grant awaiting SetMover."""
        return (self.guid is not None and self.active is None
                and self.guid == (world.move_guid or world.char_guid))

    def snapshot(self, world):
        local = world.move_guid or world.char_guid
        if self.guid is None:
            status = "not_observed"
        elif self.allowed is False:
            status = "revoked"
        elif self.active is None:
            status = "pending"
        else:
            status = "active" if self.active == local else "mismatch"
        return {"status": status, "guid": str(self.guid) if self.guid else None,
                "allow_move": self.allowed, "active_guid": str(self.active) if self.active else None,
                "client_guid": str(local) if local else None}

    def update(self, world, guid, allow=None):
        previous = self.guid, self.allowed, self.active
        if allow is None:
            # Login assigns a mover without a separate grant. Drivers may get it twice.
            if guid != self.guid or self.allowed is False:
                self.allowed = None
            self.active = guid
        elif allow:
            self.allowed = True
            if self.guid != guid:
                self.active = None
        else:
            # On exit the realm can restore the character before revoking the old vehicle.
            if self.guid is not None and guid != self.guid:
                return
            self.allowed, self.active = False, None
        self.guid = guid
        if previous != (self.guid, self.allowed, self.active):
            emit_data(world, "movement_control", self.snapshot(world))

    def wait(self, world, timeout):
        guid = world.move_guid or world.char_guid

        def changed():
            return (world.move_guid or world.char_guid) != guid

        if not world.play._wait(lambda: changed() or guid is not None and self.active == guid, timeout):
            return "timed_out"
        return "mover_changed" if changed() else "active"


class ControlState:
    def __init__(self):
        self.history = deque(maxlen=50)
        self.movement = MovementControl()

    def receive(self, world, opcode, reader):
        if opcode == ACTIVE_MOVER:
            guid = PacketGuid()
            guid.masks(reader, (5, 1, 4, 2, 3, 7, 0, 6))
            guid.seqs(reader, (4, 6, 2, 0, 3, 7, 5, 1))
            if not guid.value() or reader.remaining():
                raise ValueError("invalid active mover")
            self.movement.update(world, guid.value())
            return
        if opcode == AURA:
            rows = _aura_rows(reader)
            slots = world.play.combat.auras.get(world.char_guid, {})
            effects = []
            for kind, mechanic, index, slot in rows:
                effect = dict(_effect(kind, mechanic), effect_index=index)
                row = dict(effect, slot=slot, spell_id=None, caster_guid=None)
                if slot in slots:
                    _, aura = slots[slot]
                    if aura["flags"] & 0x10 and aura["effect_mask"] & (1 << index):
                        # Keep the annotation with this aura. Slot reuse or removal discards it.
                        controls = aura.setdefault("control_effects", [])
                        if effect not in controls:
                            controls.append(effect)
                        row.update(spell_id=aura["spell_id"], caster_guid=aura["caster_guid"])
                effects.append(row)
            notice = {"event": "aura", "effects": effects}
        else:
            notice = _direct(reader, opcode == ADD)
        self.history.append(notice)
        emit_data(world, "control_notice", notice)

    def execute(self, world, args):
        waits = [arg for arg in args if arg.startswith("wait-mover=")]
        limits = [arg for arg in args if arg not in waits]
        recent = recent_events(self.history, "control-state", limits)
        wait = None
        if waits:
            timeout = float(waits[0].split("=", 1)[1])
            if len(waits) != 1 or not math.isfinite(timeout) or timeout <= 0:
                raise ValueError("control-state requires one finite positive wait-mover duration")
            wait = self.movement.wait(world, timeout)
            recent = recent_events(self.history, "control-state", limits)
        state = world.play.combat.snapshot(world.char_guid)
        rows = [{key: aura[key] for key in ("slot", "spell_id", "caster_guid", "remaining_ms",
                                            "max_duration_ms", "control_effects")}
                for aura in state["auras"] if "control_effects" in aura]
        emit_data(world, "control_state", {"status": "observed" if rows else "not_observed",
                                           "guid": state["guid"], "auras": rows, "recent": recent,
                                           "movement": self.movement.snapshot(world), "wait_mover": wait})
