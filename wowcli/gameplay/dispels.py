"""Cast a learned direct dispel and check the affected auras in the realm log."""

import struct

from wowcli.gameplay import auras, targeting
from wowcli.session import emit_data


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


class Dispels:
    def __init__(self):
        self.pending = None
        self.logs = []

    def observe(self, event):
        if self.pending and (event["caster_guid"], event["target_guid"], event["spell_id"]) == self.pending:
            self.logs.append(event)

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
        timer = world.play.combat.blocking_cooldown(world.char_guid, spell_id=spell)
        if timer:
            return dict(result, status="cooldown", cooldown=timer)

        self.pending = (str(world.char_guid), str(unit.guid), spell)
        self.logs = []
        try:
            cast = world.casts.run(world, spell, unit.guid, 3.0)
            result.update(request_sent=True, cast=cast)
            if cast["status"] == "rejected":
                return dict(result, status="rejected")
            if any(miss["guid"] == str(unit.guid) for miss in cast.get("misses", [])):
                return dict(result, status="missed")
            if cast["status"] == "executed":
                # Individual effects of one spell can produce separate replies.
                def replied():
                    return any(expected is None or expected in log["aura_ids"] for log in self.logs)

                if not replied():
                    world.play._wait(replied, 1.5, step=0.05)
            return dict(result, status=_outcome(self.logs, expected), logs=self.logs)
        finally:
            self.pending = None
            self.logs = []

    def execute(self, world, verb, args):
        if verb == "dispels":
            if args:
                raise ValueError("usage: dispels")
            rows = [_describe(world, spell, effects) for spell, effects in _abilities(world).items()]
            emit_data(world, "dispels", {"spells": rows})
        else:
            emit_data(world, "dispel_result", self.attempt(world, args))
