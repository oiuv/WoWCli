"""Class specialization selection and personal loot preferences."""

import struct

from wowcli.gameplay import spellbook, talent_changes
from wowcli.session import emit_data


COMMANDS = {"specializations", "spec-select", "spec-switch", "loot-spec"}
GROUP_NAMES = {"primary": 0, "secondary": 1, "0": 0, "1": 1}
SWITCH_SPELLS = (63645, 63644)
SELECT_PRIMARY, SET_LOOT_SPECIALIZATION = 0x06C6, 0x1260
MINIMUM_LEVEL = 10
DEFAULT_DAMAGE_TAB = {1: 0, 2: 2, 3: 0, 4: 0, 5: 2, 6: 1, 7: 0, 8: 0, 9: 0, 10: 1, 11: 0}


def class_choices(world):
    try:
        return world.client_catalog.specialization_choices(world.play.char_class)
    except (OSError, ValueError, struct.error):
        return None


def active_specialization(layout):
    if layout is None or layout.active_group is None:
        return 0
    return layout.groups[layout.active_group].specialization_id


def resolve_choice(choices, query):
    if choices is None:
        raise ValueError("the extracted ChrSpecialization.dbc is required to select by name or ID")
    needle = query.casefold()
    if needle.isdecimal():
        matches = [choice for choice in choices if choice["id"] == int(needle)]
    else:
        exact = [choice for choice in choices if needle == choice["name"].casefold()]
        matches = exact or [choice for choice in choices if needle in choice["name"].casefold()]
    if len(matches) > 1:
        raise ValueError("specialization name is ambiguous. Use its exact name or ID.")
    if not matches:
        raise ValueError("specialization is unavailable to this class")
    return matches[0]


def loot_preference(world, loot_field, choices):
    selected = world.play.me().u32(loot_field)
    effective = selected or active_specialization(world.play.talent_layout)
    name = next((choice["name"] for choice in choices or () if choice["id"] == effective), None)
    return {"mode": "fixed" if selected else "current", "selected_id": selected or None,
            "effective_id": effective or None, "effective_name": name}


def select_primary(world, level_field, tab, expected):
    player = world.play.me()
    layout = world.play.talent_layout
    if player is None or layout is None or layout.active_group is None:
        raise ValueError("talent state has not arrived from the realm")
    prior = active_specialization(layout)
    result = {"requested_id": expected, "tab": tab, "active_id": prior or None, "learned_spell_ids": []}
    if player.u32(level_field) < MINIMUM_LEVEL:
        return dict(result, status="locked")
    if prior:
        return dict(result, status="already_selected" if prior == expected else "trainer_required")

    group = layout.active_group
    before = set(world.play.known_spells)
    world.send_packet(SELECT_PRIMARY, struct.pack("<I", tab))

    def confirmed():
        after = world.play.talent_layout
        actual = active_specialization(after)
        return after.active_group == group and bool(actual) and (expected is None or actual == expected)

    selected = world.play._wait(confirmed, 6.0)
    if selected:
        # The realm sends the specialization snapshot before its learned spells.
        world.pump(0.35)
    active = active_specialization(world.play.talent_layout)
    return dict(result, status="selected" if selected else "unconfirmed", active_id=active or None,
                learned_spell_ids=sorted(world.play.known_spells - before))


def switch_group(world, requested):
    play = world.play
    layout = play.talent_layout
    spell = SWITCH_SPELLS[requested]
    result = {"requested_group": requested, "previous_group": layout.active_group, "spell_id": spell,
              "active_group": layout.active_group, "active_id": active_specialization(layout) or None}
    if requested >= len(layout.groups):
        return dict(result, status="group_locked")
    if requested == layout.active_group:
        return dict(result, status="already_active")
    if not play.spellbook_seen or world.player_actions.buttons is None:
        raise ValueError("wait for the spellbook and action bar")
    if spell not in play.known_spells:
        return dict(result, status="spell_unavailable")
    if not talent_changes.available(world):
        return dict(result, status="character_unavailable")

    # ActivateSpec clears the bar, updates the spellbook and talent layout,
    # then sends the saved buttons. An empty, freshly loaded bar is valid.
    bar = world.player_actions
    prior_buttons = bar.buttons
    prior_spells = set(play.known_spells)

    def refreshed():
        return (bar.state == spellbook.LOADED_FOR_SPEC_CHANGE and
                bar.buttons is not None and bar.buttons is not prior_buttons)

    def finished():
        if world.casts.result and world.casts.result["status"] == "rejected":
            return True
        current = play.talent_layout
        return (current is not None and current is not layout and
                current.active_group == requested and refreshed())

    with world.casts.expect(spell=spell) as sequence:
        world.cast(spell, sequence=sequence)
        confirmed = play._wait(finished, 12.0)
        reply = world.casts.result
    if reply and reply["status"] == "rejected":
        status = "rejected"
    else:
        status = "switched" if confirmed else "unconfirmed"
    current = play.talent_layout
    return dict(result, status=status, cast=reply, cast_sequence=sequence,
                active_group=current.active_group if current else None,
                active_id=active_specialization(current) or None, action_bar_refreshed=refreshed(),
                learned_spell_ids=sorted(play.known_spells - prior_spells),
                removed_spell_ids=sorted(prior_spells - play.known_spells))


def legacy_select(world, level_field, args):
    if len(args) > 1:
        raise ValueError("usage: spec [TAB]")
    class_id = world.play.char_class
    tab = int(args[0]) if args else DEFAULT_DAMAGE_TAB.get(class_id, 0)
    if not 0 <= tab < (4 if class_id == 11 else 3):
        raise ValueError("specialization tab is unavailable to this class")
    choices = class_choices(world)
    choice = next((row for row in choices or () if row["tab"] == tab), None)
    if choices is not None and choice is None:
        raise ValueError("specialization tab is unavailable to this class")
    result = select_primary(world, level_field, tab, choice["id"] if choice else None)
    emit_data(world, "spec_select", result)
    return result


def execute(world, level_field, loot_field, command, args):
    player = world.play.me()
    layout = world.play.talent_layout
    if player is None or layout is None:
        raise ValueError("talent state has not arrived from the realm")
    if command == "spec-switch":
        if len(args) != 1 or args[0].casefold() not in GROUP_NAMES:
            raise ValueError("usage: spec-switch primary|secondary|0|1")
        emit_data(world, "spec_switch", switch_group(world, GROUP_NAMES[args[0].casefold()]))
        return
    choices = class_choices(world)
    if command == "specializations":
        if args:
            raise ValueError("usage: specializations")
        active = active_specialization(layout)
        result = {
            "active_group": layout.active_group,
            "active_id": active or None,
            "groups": [{"index": index, "specialization_id": group.specialization_id or None}
                       for index, group in enumerate(layout.groups)],
            "minimum_level": MINIMUM_LEVEL,
            "choices": [dict(choice, active=choice["id"] == active) for choice in choices] if choices is not None else None,
            "loot": loot_preference(world, loot_field, choices),
        }
        emit_data(world, "specializations", result)
        return

    query = " ".join(args).strip().strip('"').strip()
    if command == "spec-select":
        if not query:
            raise ValueError("usage: spec-select ID_OR_NAME")
        choice = resolve_choice(choices, query)
        result = select_primary(world, level_field, choice["tab"], choice["id"])
        emit_data(world, "spec_select", dict(result, name=choice["name"]))
        return

    result = loot_preference(world, loot_field, choices)
    if query:
        requested = 0 if query.casefold() in ("current", "0") else resolve_choice(choices, query)["id"]
        if player.u32(loot_field) == requested:
            status = "already_selected"
        else:
            world.send_packet(SET_LOOT_SPECIALIZATION, struct.pack("<I", requested))
            confirmed = world.play._wait(lambda: world.play.me().u32(loot_field) == requested, 5.0)
            status = "selected" if confirmed else "unconfirmed"
        result = dict(loot_preference(world, loot_field, choices), status=status, requested_id=requested or None)
    emit_data(world, "loot_spec", result)
