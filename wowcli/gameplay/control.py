"""Personal loss-of-control notices for build 18414."""

from collections import deque

from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


AURA, ADD, REMOVE = 0x049A, 0x0C13, 0x1E13
OPCODES = (AURA, ADD, REMOVE)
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


class ControlState:
    def __init__(self):
        self.history = deque(maxlen=50)

    def receive(self, world, opcode, reader):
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
        recent = recent_events(self.history, "control-state", args)
        state = world.play.combat.snapshot(world.char_guid)
        rows = [{key: aura[key] for key in ("slot", "spell_id", "caster_guid", "remaining_ms",
                                            "max_duration_ms", "control_effects")}
                for aura in state["auras"] if "control_effects" in aura]
        emit_data(world, "control_state", {"status": "observed" if rows else "not_observed",
                                           "guid": state["guid"], "auras": rows, "recent": recent})
