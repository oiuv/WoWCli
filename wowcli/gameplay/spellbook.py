"""Character spellbook and saved player action buttons for build 18414."""

import struct

from wowcli.session import emit_data


ACTION_BUTTONS = 0x081A
SET_ACTION_BUTTON = 0x1F8C
SLOT_COUNT = 132
SPELL_BUTTON = 0
ITEM_BUTTON = 0x80
LOADED_FOR_SPEC_CHANGE = 1
CLEAR_FOR_SPEC_CHANGE = 2

COMMANDS = {"spellbook", "action-bar", "action-set", "action-clear", "action-cast"}
BUTTON_KINDS = {0: "spell", 1: "click", 0x20: "equipment_set", 0x30: "dropdown",
                0x40: "macro", 0x41: "character_macro", ITEM_BUTTON: "item"}
MASK_ORDER = (4, 5, 3, 1, 6, 7, 0, 2)
VALUE_ORDER = (0, 1, 4, 6, 7, 2, 5, 3)
SET_MASK_ORDER = (7, 0, 5, 2, 1, 6, 3, 4)
SET_VALUE_ORDER = (6, 7, 3, 5, 2, 1, 4, 0)


def decode_buttons(reader):
    values = [bytearray(8) for _ in range(SLOT_COUNT)]
    # This packet groups the mask bits and the bytes by field, then by slot.
    for index in MASK_ORDER:
        for value in values:
            value[index] = reader.read_bit()
    for index in VALUE_ORDER:
        for value in values:
            value[index] = reader.read_byte_seq(value[index])
    state = reader.read_u8()
    if reader.remaining():
        raise ValueError("unexpected action button packet length")
    buttons = {}
    for slot, value in enumerate(values, 1):
        action = int.from_bytes(value[:4], "little")
        if action:
            buttons[slot] = (action, value[7])
    return state, buttons


def encode_change(slot, spell_id):
    value = spell_id.to_bytes(8, "little")
    mask = sum(1 << (7 - index) for index, byte in enumerate(SET_MASK_ORDER) if value[byte])
    return bytes((slot - 1, mask)) + bytes(value[index] ^ 1 for index in SET_VALUE_ORDER if value[index])


def _slot(value):
    slot = int(value)
    if not 1 <= slot <= SLOT_COUNT:
        raise ValueError(f"action slot must be between 1 and {SLOT_COUNT}")
    return slot


def _client_name(world, kind, action):
    try:
        record = world.client_catalog.lookup(kind, action)
    except (OSError, ValueError, struct.error):
        return None
    return record["name"] if record else None


class ActionBar:
    def __init__(self):
        self.buttons = None
        self.state = None
        self.pending = {}

    def receive(self, world, reader):
        state, buttons = decode_buttons(reader)
        self.state = state
        self.buttons = None if state == CLEAR_FOR_SPEC_CHANGE else buttons
        self.pending.clear()
        emit_data(world, "action_bar_update", {"state": state, "received": self.buttons is not None,
                                              "occupied": len(self.buttons or {})})

    def snapshot(self, world, slot=None):
        rows = []
        if self.buttons is not None:
            for index in [slot] if slot is not None else sorted(self.buttons):
                entry = self.buttons.get(index)
                if entry is None:
                    rows.append({"slot": index, "action_id": None, "type": None, "kind": "empty", "name": None})
                    continue
                action, button_type = entry
                kind = BUTTON_KINDS.get(button_type, "unknown")
                name = _client_name(world, kind, action) if kind in {"spell", "item"} else None
                rows.append({"slot": index, "action_id": action, "type": button_type, "kind": kind, "name": name})
        return {"received": self.buttons is not None, "state": self.state, "slot_count": SLOT_COUNT,
                "buttons": rows, "pending": [
                    {"slot": index, "spell_id": spell or None}
                    for index, spell in sorted(self.pending.items()) if slot is None or index == slot
                ]}

    def change(self, world, slot, spell):
        if self.buttons is None:
            raise ValueError("the player action bar has not arrived")
        if spell and spell not in world.play.known_spells:
            raise ValueError("the spell is not in the character's spellbook")
        world.send_packet(SET_ACTION_BUTTON, encode_change(slot, spell))
        self.pending[slot] = spell
        emit_data(world, "action_bar_change", {"slot": slot, "spell_id": spell or None, "status": "sent"})

    def cast(self, world, slot, args):
        if world.play.vehicle:
            raise ValueError("use vehicle-cast for the active vehicle buttons")
        if slot in self.pending:
            raise ValueError("the realm has not sent the updated button for this slot")
        if self.buttons is None:
            raise ValueError("the player action bar has not arrived")
        button = self.buttons.get(slot)
        if button is None or button[1] != SPELL_BUTTON:
            raise ValueError("the observed slot does not contain a spell")
        if button[0] not in world.play.known_spells:
            raise ValueError("the spell in this slot is not in the character's spellbook")
        world.casts.execute(world, [str(button[0]), *args])


def _describe_spell(world, spell, slots):
    name = _client_name(world, "spell", spell)
    try:
        passive = world.client_catalog.spell_passive(spell)
    except (OSError, ValueError, struct.error):
        passive = None
    return {"spell_id": spell, "name": name, "passive": passive, "action_slots": slots}


def describe_spellbook(world, query):
    buttons = world.player_actions.buttons
    slots = {}
    for index, (action, button_type) in (buttons or {}).items():
        if button_type == SPELL_BUTTON:
            slots.setdefault(action, []).append(index)
    spells = []
    query_id = int(query) if query.isdecimal() else None
    query_name = query.casefold()
    for spell in sorted(world.play.known_spells):
        if query_id is not None and spell != query_id:
            continue
        row = _describe_spell(world, spell, slots.get(spell, []))
        if query_id is not None or query_name in (row["name"] or "").casefold():
            spells.append(row)
    return {"received": world.play.spellbook_seen, "action_bar_received": buttons is not None,
            "spells": spells}


def execute(world, verb, args):
    bar = world.player_actions
    if verb == "spellbook":
        query = " ".join(args).strip().strip('"')
        emit_data(world, "spellbook", describe_spellbook(world, query))
    elif verb == "action-bar":
        if len(args) > 1:
            raise ValueError("usage: action-bar [SLOT]")
        emit_data(world, "action_bar", bar.snapshot(world, _slot(args[0]) if args else None))
    elif verb == "action-set":
        if len(args) != 2 or not 0 < int(args[1]) <= 0xFFFFFF:
            raise ValueError("usage: action-set SLOT SPELL_ID")
        bar.change(world, _slot(args[0]), int(args[1]))
    elif verb == "action-clear":
        if len(args) != 1:
            raise ValueError("usage: action-clear SLOT")
        bar.change(world, _slot(args[0]), 0)
    else:
        if not args:
            raise ValueError("usage: action-cast SLOT [GUID] [timeout=SECONDS]")
        bar.cast(world, _slot(args[0]), args[1:])
