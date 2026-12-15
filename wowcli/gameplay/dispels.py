"""Cast a learned direct dispel and check the affected auras in the realm log."""

import math
import struct
from contextlib import contextmanager

from wowcli.gameplay import auras, spell_info, targeting
from wowcli.session import emit_data


CLEANSE_USAGE = "usage: cleanse NAME_OR_GUID|@party1|self [aura=ID] [preview=1]"
DETOX = 115450
INTERNAL_MEDICINE = 115451


def _abilities(world):
    if not world.play.spellbook_seen:
        raise ValueError("the spellbook has not arrived")
    try:
        effects = world.client_catalog.direct_dispels
    except (OSError, struct.error) as exc:
        raise ValueError(f"dispel data unavailable: {exc}") from exc
    return {spell: effects[spell] for spell in sorted(world.play.known_spells.intersection(effects))}


def _describe(world, spell, effects):
    try:
        data = world.client_catalog.lookup("spell", spell)
    except (OSError, ValueError, struct.error):
        data = None
    rows = [{"action": "steal" if effect == 126 else "dispel", "target": "enemy" if target == 6 else "ally",
             "dispel": auras.DISPEL_TYPES[kind]} for effect, target, kind in effects]
    return {"spell_id": spell, "name": data["name"] if data else None, "effects": rows}


def _outcome(logs, expected):
    successes = [log for log in logs if log["status"] in ("dispelled", "stolen")]
    for log in successes:
        if expected is None or expected in log["aura_ids"]:
            return log["status"]
    if successes:
        return "other_aura"
    if any(log["status"] == "failed" for log in logs):
        return "failed"
    return "unconfirmed"


def _friendly_range(world, me, unit, spell):
    if unit.guid == world.char_guid:
        return None
    position = unit.position()
    if world.pos is None or position is None:
        return None
    try:
        details = world.client_catalog.spell_details(spell)
    except (OSError, ValueError, struct.error):
        return None
    bounds = details["range"] if details else None
    if bounds is None or bounds["id"] == 1:
        return None
    return spell_info.range_bounds(math.dist(world.pos, position), me.combat_reach + unit.combat_reach,
                                   bounds["type"], bounds["friendly"], unit.entry)


class Dispels:
    def __init__(self):
        self.pending = None
        self.logs = []

    def observe(self, event):
        if self.pending is None:
            return
        caster, target, spells = self.pending
        if (event["caster_guid"] == caster and (target is None or event["target_guid"] == target)
                and event["spell_id"] in spells):
            self.logs.append(event)

    @contextmanager
    def record_cast(self, caster, spells, target=None):
        self.pending = (str(caster), str(target) if target is not None else None, spells)
        self.logs = []
        try:
            yield self.logs
        finally:
            self.pending = None
            self.logs = []

    def attempt(self, world, args):
        if len(args) not in (2, 3) or (len(args) == 3 and not args[-1].startswith("if-aura=")):
            raise ValueError("usage: dispel SPELL_ID NAME_OR_GUID [if-aura=ID]")
        spell = int(args[0])
        expected = int(args[2].split("=", 1)[1]) if len(args) == 3 else None
        if expected is not None and not 0 < expected <= 0xFFFFFFFF:
            raise ValueError("aura ID out of range")
        if spell not in _abilities(world):
            raise ValueError("choose a learned single-target spell from dispels")
        unit = targeting.visible_unit(world, args[1])
        result = {"spell_id": spell, "target_guid": str(unit.guid), "expected_aura_id": expected, "request_sent": False}
        if expected is not None:
            current = world.play.combat.auras.get(unit.guid, {})
            if not any(row["spell_id"] == expected for _, row in current.values()):
                status = "absent" if unit.guid in world.play.combat.complete_auras else "not_observed"
                return dict(result, status=status)
        return self._cast(world, spell, unit, expected, result)

    def _cast(self, world, spell, unit, expected, result):
        timer = world.play.combat.blocking_cooldown(world.char_guid, spell_id=spell)
        if timer:
            return dict(result, status="cooldown", cooldown=timer)

        with self.record_cast(world.char_guid, (spell,), unit.guid) as logs:
            cast = world.casts.run(world, spell, unit.guid, 3.0)
            result.update(request_sent=True, cast=cast)
            if cast["status"] == "rejected":
                return dict(result, status="rejected")
            if any(miss["guid"] == str(unit.guid) for miss in cast.get("misses", [])):
                return dict(result, status="missed")
            if cast["status"] == "executed":
                # Individual effects of one spell can produce separate replies.
                def replied():
                    return any(expected is None or expected in log["aura_ids"] for log in logs)

                if not replied():
                    world.play._wait(replied, 1.5, step=0.05)
            return dict(result, status=_outcome(logs, expected), logs=logs)

    def cleanse(self, world, args):
        tokens, options = [], {}
        for arg in args:
            if "=" in arg:
                key, value = arg.split("=", 1)
                if key in options:
                    raise ValueError(CLEANSE_USAGE)
                options[key] = value
            else:
                tokens.append(arg)
        if len(tokens) != 1 or set(options) - {"aura", "preview"} or options.get("preview", "1") != "1":
            raise ValueError(CLEANSE_USAGE)
        expected = None
        if "aura" in options:
            value = options["aura"]
            if not value.isdecimal() or not 0 < int(value) <= 0xFFFFFFFF:
                raise ValueError("aura ID out of range")
            expected = int(value)
        preview = "preview" in options
        result = {"preview": preview, "request_sent": False, "expected_aura_id": expected}
        play, caster = world.play, world.char_guid
        me = play.me()
        if (me is None or play.pending_worldport is not None or play.is_dead()
                or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        guid = targeting.resolve(world, tokens[0])
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "player":
            return dict(result, status="target_not_visible")
        result["target_guid"] = str(guid)
        group = world.party.group
        if guid != caster and (not group or all(row["guid"] != str(guid) for row in group["members"])):
            return dict(result, status="outside_group")
        if not unit.alive():
            return dict(result, status="target_dead")

        harmful, baseline, _ = auras.matching(world, guid, {}, side="harmful", spell=expected)
        result.update(aura_baseline_received=baseline, harmful_auras=harmful)
        if not harmful:
            return dict(result, status="absent" if baseline else "not_observed")

        choices = []
        for spell, effects in _abilities(world).items():
            kinds = {category for effect, target, category in effects if effect == 38 and target == 21}
            if spell == DETOX and INTERNAL_MEDICINE not in play.known_spells:
                kinds.discard(1)
            dispel_types = {auras.DISPEL_TYPES[kind] for kind in kinds}
            matches = [aura for aura in harmful if aura["dispel"] in dispel_types]
            if not matches:
                continue
            details = _describe(world, spell, effects)
            choice = {"spell_id": spell, "name": details["name"], "eligible_aura_ids": sorted({a["spell_id"] for a in matches})}
            bounds = _friendly_range(world, me, unit, spell)
            if bounds:
                choice["range"] = bounds
            timer = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                  include_spell_estimates=preview)
            if bounds and bounds["status"] != "in_range":
                choice["status"] = "out_of_range"
            elif timer:
                choice.update(status="cooldown", cooldown=timer)
            else:
                choice["status"] = "ready"
            choices.append(choice)

        if not choices:
            status = "data_unavailable" if any(aura["dispel"] is None for aura in harmful) else "no_matching_spell"
            return dict(result, status=status, choices=[])
        priority = {"ready": 0, "cooldown": 1, "out_of_range": 2}
        choices.sort(key=lambda row: (priority[row["status"]], -len(row["eligible_aura_ids"]), row["spell_id"]))
        selected = choices[0]
        result.update(choices=choices, spell_id=selected["spell_id"])
        if preview or selected["status"] != "ready":
            return dict(result, status=selected["status"])
        return self._cast(world, selected["spell_id"], unit, expected, result)

    def execute(self, world, verb, args):
        if verb == "cleanse":
            emit_data(world, "cleanse_result", self.cleanse(world, args))
        elif verb == "dispels":
            if args:
                raise ValueError("usage: dispels")
            rows = [_describe(world, spell, effects) for spell, effects in _abilities(world).items()]
            emit_data(world, "dispels", {"spells": rows})
        else:
            emit_data(world, "dispel_result", self.attempt(world, args))
