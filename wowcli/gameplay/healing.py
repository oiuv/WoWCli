"""Discover direct healing spells and confirm a selected ally's healing log."""

import math
import struct
import time

from wowcli.gameplay import spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 8.0
USAGE = "usage: heal SPELL_ID NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS]"


def _direct_heals(world):
    try:
        return world.client_catalog.direct_heals
    except (OSError, ValueError, struct.error) as exc:
        raise ValueError(f"healing spell data unavailable: {exc}") from exc


def _description(world, spell):
    try:
        return world.client_catalog.spell_details(spell) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _list(world):
    play = world.play
    if not play.spellbook_seen:
        return {"status": "spellbook_unavailable", "spells": []}
    direct = _direct_heals(world)
    rows = []
    for spell in sorted(play.known_spells.intersection(direct)):
        override = spell_override(world, spell)
        effective = override["spell_id"] if override else spell
        if effective in direct:
            data = _description(world, effective)
            limits = data.get("range") or {}
            rows.append({"spell_id": spell, "effective_spell_id": effective, "name": data.get("name"),
                         "base_cast_ms": data.get("base_cast_ms"), "range": limits.get("friendly")})
    return {"status": "observed", "spells": rows}


def _run(world, spell, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
    if (play.me() is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in _direct_heals(world):
        return dict(result, status="not_direct_heal")
    description = _description(world, effective)
    result.update(spell_id=effective, spell_name=description.get("name"))

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster:
        result["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return dict(result, status="outside_group")
        result["target_name"] = member["name"]
    if not unit.alive():
        return dict(result, status="target_dead")
    result.update(target_health=unit.health, target_max_health=unit.max_health,
                  missing_health=max(0, unit.max_health - unit.health))
    target_range = spell_info.target_range(world, effective, unit, description.get("range"))
    result["range"] = target_range
    if target_range.get("friendly", {}).get("status") in ("too_far", "too_close"):
        return dict(result, status="out_of_range")

    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    combat_log = world.combat_log
    previous = combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    effect = cast["spell_id"]
    if effect != effective:
        result.update(spell_id=effect, spell_name=_description(world, effect).get("name"))
    heal = None

    def observed():
        nonlocal heal
        if not same_session() or play.objs.get(guid) is not unit:
            return True
        for row in reversed(combat_log.events):
            if row["sequence"] <= previous:
                break
            if (row["type"] == "heal" and row["method"] == "spell" and row["spell_id"] == effect
                    and row["source_guid"] == str(caster) and row["target_guid"] == str(guid)):
                heal = row
                return True
        return False

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if heal is None:
        if play.objs.get(guid) is not unit:
            return dict(result, status="target_left_view")
        if str(guid) not in cast["hits"]:
            return dict(result, status="target_not_hit")
        return dict(result, status="heal_unconfirmed")
    if heal["effective_amount"] > 0:
        status = "healed"
    elif heal["overheal"] > 0:
        status = "overhealed"
    elif heal["absorbed"] > 0:
        status = "absorbed"
    else:
        status = "zero_healing"
    return dict(result, status=status, heal=heal)


def execute(world, verb, args, positional, options):
    if verb == "heals":
        if args:
            raise ValueError("usage: heals")
        emit_data(world, "heals", _list(world))
        return
    if (len(positional) != 2 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell, token = positional
    if not spell.isdecimal() or not 0 < int(spell) <= 0xFFFFFFFF:
        raise ValueError("expected a valid healing spell ID")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("heal timeout must be finite and positive")
    emit_data(world, "heal_result", _run(world, int(spell), token, "preview" in options, timeout))
