"""Inspect and use carried combat and preparation consumables."""

import math
import struct
from time import monotonic

from wowcli.gameplay import healthstone, inventory, item_info, item_use
from wowcli.session import emit_data


COMMANDS = {"consumables", "consume"}
SUBCLASSES = {1: "potion", 2: "elixir", 3: "flask", 7: "bandage"}
CATEGORIES = {*SUBCLASSES.values(), "healthstone"}


def _kind(entry, base):
    if entry == healthstone.ITEM:
        return "healthstone"
    return SUBCLASSES.get(base.subclass) if base and base.item_class == 0 else None


def _charges(player, guid, field):
    obj = player.objs.get(guid)
    return inventory.item_charges(obj, field)[healthstone.HEAL_CHARGE_SLOT] if obj is not None else None


def _own_auras(world, spells):
    return {slot: (stamp, aura) for slot, (stamp, aura) in world.play.combat.auras.get(world.char_guid, {}).items()
            if aura["spell_id"] in spells and aura["caster_guid"] == str(world.char_guid)}


def _cooldown(world, entry, spells, timers):
    observed = timers["observed"]
    estimates = timers["estimated_items"]
    if not observed and not estimates:
        return None
    categories = set()
    for spell in spells:
        try:
            data = world.client_catalog.item_use_cooldown(entry, spell)
        except (OSError, ValueError, struct.error):
            break
        if data and data[0] and data[2]:
            categories.add(data[0])
    def matches(row):
        return (row["item_id"] == entry or row["spell_id"] in spells
                or (row["category"] in categories and (row["on_hold"] or row["category_remaining_ms"])))

    for rows, estimated in ((observed, False), (estimates, True)):
        timer = max(filter(matches, rows), key=lambda row: (row["on_hold"], row["remaining_ms"] or 0), default=None)
        if timer is not None:
            return dict(timer, estimated=estimated)
    return None


def describe(world, picked, skills_field, charge_field, timers):
    bag, slot, guid, entry, count = picked
    templates = world.item_templates
    template = templates.records.get(entry)
    base = templates.appearances.get(entry)
    if template is None or (base is None and entry != healthstone.ITEM):
        return {"item_guid": str(guid), "item_id": entry, "status": "item_data_unavailable"}
    kind = _kind(entry, base)
    if not kind or not template.use_spells:
        return {"item_guid": str(guid), "item_id": entry, "status": "unsupported_item"}

    requirements = item_info.requirements(world, template, skills_field)
    cooldown = _cooldown(world, entry, template.use_spells, timers)
    charges = _charges(world.play, guid, charge_field) if kind == "healthstone" else None
    status = "ready"
    if not world.play.player_level():
        status = "character_state_unavailable"
    elif requirements["unmet"]:
        status = "requirements_not_met"
    elif template.required_faction and requirements["current_reputation_rank"] is None:
        status = "reputation_unavailable"
    elif kind == "healthstone" and charges is None:
        status = "charges_unavailable"
    elif charges == 0:
        status = "no_charges"
    elif cooldown:
        status = "cooldown"
    return {"item_guid": str(guid), "item_id": entry, "name": template.name, "kind": kind,
            "bag": bag, "slot": slot, "stack_count": count, "charges": charges, "status": status,
            "requirements": requirements, "spell_ids": template.use_spells, "cooldown": cooldown,
            "active_auras": [aura for _, aura in _own_auras(world, template.use_spells).values()]}


def _resources(player, power_field):
    me = player.me()
    if me is None:
        return None
    return {"health": me.health, "max_health": me.max_health, "primary_power": me.fields.get(power_field)}


def _use(world, picked, data, charge_field, power_field, deadline):
    player = world.play
    if player.is_dead() or picked not in player.inventory():
        return dict(data, status="target_changed")
    bag, slot, guid, entry, _ = picked
    before = _resources(player, power_field)
    aura_before = _own_auras(world, data["spell_ids"])
    log_start = world.combat_log.sequence
    result = item_use.confirm(world, bag, slot, guid, entry, deadline=deadline)
    spells = {*data["spell_ids"], result.get("spell_id")}
    after = _resources(player, power_field)
    character = str(world.char_guid)
    heals = []
    auras = []
    if result["status"] in {"executed", "consumed"}:
        heals = [row for row in world.combat_log.events if row["sequence"] > log_start
                 and row["type"] == "heal" and row["spell_id"] in spells
                 and row["source_guid"] == row["target_guid"] == character]
        auras = [aura for index, (stamp, aura) in _own_auras(world, spells).items()
                 if aura_before.get(index) != (stamp, aura)]
    current = next((row[4] for row in player.inventory() if row[2:4] == (guid, entry)), 0)
    charges_after = None
    if data["kind"] == "healthstone":
        charges_after = _charges(player, guid, charge_field) if current else 0
    return dict(data, status=result["status"], item_use=result, selected_stack_after=current,
                charges_after=charges_after, resources_before=before, resources_after=after,
                healing_events=heals, applied_auras=auras)


def list_items(world, writer, skills_field, charge_field, category=None):
    player = world.play
    picked = [row for row in player.inventory() if row[3]]
    world.item_templates.fetch(world, writer, [(guid, entry) for _, _, guid, entry, _ in picked],
                               appearance=True, allow_missing=True)
    timers = player.combat.cooldown_snapshot(world.char_guid)
    rows = [describe(world, row, skills_field, charge_field, timers) for row in picked]
    return {
        "items": [row for row in rows if row.get("kind") and (category is None or row["kind"] == category)],
        "unavailable_item_ids": sorted({row["item_id"] for row in rows
                                        if row["status"] == "item_data_unavailable"}),
    }


def execute(world, writer, fields, verb, args, positional, options):
    skills_field, charge_field, power_field = fields
    player = world.play
    if player.me() is None:
        raise ValueError("wait for the character")
    templates = world.item_templates
    if verb == "consumables":
        if options or len(args) > 1 or (args and args[0] not in CATEGORIES):
            raise ValueError("usage: consumables [potion|elixir|flask|healthstone|bandage]")
        emit_data(world, "consumables", list_items(world, writer, skills_field, charge_field,
                                                  args[0] if args else None))
        return

    if (len(positional) not in (1, 2) or len(args) != len(positional) + len(options)
            or options.keys() - {"confirm", "timeout"} or options.get("confirm", "0") not in {"0", "1"}):
        raise ValueError("usage: consume ITEM_GUID | BAG SLOT [confirm=1] [timeout=SECONDS]")
    timeout = float(options.get("timeout", 10))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("item use timeout must be finite and positive")
    deadline = monotonic() + timeout
    picked = inventory.find_carried(player, positional)
    _, _, guid, entry, _ = picked
    templates.fetch(world, writer, [(guid, entry)], appearance=True, allow_missing=True,
                    timeout=min(5.0, max(0.0, deadline - monotonic())))
    timers = player.combat.cooldown_snapshot(world.char_guid)
    data = describe(world, picked, skills_field, charge_field, timers)
    data["preview"] = options.get("confirm") != "1"
    if data.get("kind") == "bandage":
        data["status"] = "use_bandage_command"
    elif data["status"] == "ready" and not data["preview"]:
        data = _use(world, picked, data, charge_field, power_field, deadline)
    emit_data(world, "consume_result", data)
