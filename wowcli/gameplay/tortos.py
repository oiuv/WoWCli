"""Track Tortos and kick a blocked Whirl Turtle along the line to the boss."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1098
TORTOS, WHIRL_TURTLE = 67977, 67966
KICK_GRANT, KICK_SHELL, SHELL_BLOCK, SHELL_LAUNCHED = 134030, 134031, 133971, 134092
INTERRUPT, CONCUSSION, STONE_BREATH = 134091, 136431, 133939
_BREATH_PACKET = STONE_BREATH.to_bytes(4, "little")
CHANNEL_SPELL = 0x01C  # UNIT_FIELD_CHANNEL_SPELL
ENERGY = 3
BEHIND_SHELL = 3.0
AIM_TOLERANCE = 0.7
_USAGE = "usage: tortos status | aim [GUID] | kick [GUID] | interrupt [GUID], with optional timeout=SECONDS"


class Observations:
    def __init__(self):
        self.breath_cast = None
        self.last_interrupt = None

    def watches_spell(self, world, body):
        return world.map_id == MAP_ID and _BREATH_PACKET in body

    def observe_spell(self, world, cast):
        if cast["spell_id"] == STONE_BREATH:
            boss = world.play.objs.get(int(cast["caster_guid"]))
            if boss is not None and boss.entry == TORTOS:
                self.breath_cast = (boss.guid, time.monotonic())

    def observe_interrupt(self, world, receipt):
        if (world.map_id == MAP_ID and receipt["spell_id"] == INTERRUPT
                and receipt["interrupted_spell_id"] == STONE_BREATH):
            self.last_interrupt = receipt
            self.breath_cast = None

    def just_cast_breath(self, boss_guid):
        return (self.breath_cast is not None and self.breath_cast[0] == boss_guid
                and time.monotonic() - self.breath_cast[1] <= 0.8)


def _auras(play, unit):
    return [row for _, row in play.combat.auras.get(unit.guid, {}).values()]


def _has_aura(play, unit, spell):
    return any(aura["spell_id"] == spell for aura in _auras(play, unit))


def _breath(world, boss):
    return (boss.u32(CHANNEL_SPELL) == STONE_BREATH or _has_aura(world.play, boss, STONE_BREATH)
            or world.tortos_observations.just_cast_breath(boss.guid))


def _kick_available(world):
    play = world.play
    return (KICK_SHELL in play.known_spells
            or any(row["spell_id"] == KICK_GRANT
                   for _, row in play.combat.auras.get(world.char_guid, {}).values()))


def _ready(play, shell):
    return (shell.alive() and _has_aura(play, shell, SHELL_BLOCK)
            and not _has_aura(play, shell, SHELL_LAUNCHED))


def _target(world, entry):
    return world.play.nearest(entry, ("unit",), pred=lambda unit: unit.position() is not None)


def _shells(world):
    return sorted((obj for obj in world.play.objects_of(WHIRL_TURTLE, ("unit",))
                   if obj.alive() and obj.position() is not None),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _view(world, obj):
    return {"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(),
            "distance": round(math.dist(world.pos, obj.position()), 2), "health": obj.health}


def _status(world, boss):
    play = world.play
    reported_boss = None
    if boss is not None:
        reported_boss = dict(_view(world, boss), alive=boss.alive(), breathing=_breath(world, boss),
                             fury=play.combat.power.get(boss.guid, {}).get(ENERGY),
                             concussed=_has_aura(play, boss, CONCUSSION))
    return {"boss": reported_boss, "kick_available": _kick_available(world),
            "shells": [dict(_view(world, obj), ready=_ready(play, obj),
                            launched=_has_aura(play, obj, SHELL_LAUNCHED)) for obj in _shells(world)]}


def _aim_position(shell, boss):
    x, y, z = shell.position()
    tx, ty, _ = boss.position()
    dx, dy = x - tx, y - ty
    length = math.hypot(dx, dy)
    if length < 0.1:
        return None
    return x + dx / length * BEHIND_SHELL, y + dy / length * BEHIND_SHELL, z


def _unavailable(world):
    play = world.play
    return (world.map_id != MAP_ID or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi())


def _use_shell(world, boss, shell, action, remaining):
    play = world.play
    guid = shell.guid
    info = {"shell_guid": str(guid), "boss_guid": str(boss.guid)}

    def live_shell():
        unit = play.objs.get(guid)
        if unit is not None and unit.position() is not None and _ready(play, unit):
            return unit
        return None

    def aim_point():
        unit = live_shell()
        return _aim_position(unit, boss) if unit is not None else None

    def cannot_continue():
        return _unavailable(world) or not boss.alive() or not remaining()

    def aim():
        mark = aim_point()
        if mark is None:
            return "shell_unavailable"
        if math.dist(world.pos, mark) > AIM_TOLERANCE:
            play.walk_to(aim_point, AIM_TOLERANCE, "tortos", ["aim", str(guid)], timeout=remaining(),
                         abort_fn=cannot_continue, fail="return", require_path=True)
        if _unavailable(world) or not boss.alive():
            return "character_unavailable"
        if not remaining():
            return "timed_out"
        mark = aim_point()
        if mark is None:
            return "shell_unavailable"
        if math.dist(world.pos, mark) > 1.2:
            return "aim_unreachable"
        tx, ty, _ = boss.position()
        world.move_face(math.atan2(ty - world.pos[1], tx - world.pos[0]) % math.tau)
        return "aimed"

    status = aim()
    if status != "aimed" or action == "aim":
        return dict(info, status=status)
    if action == "interrupt" and not _breath(world, boss):
        play._wait(lambda: cannot_continue() or live_shell() is None or _breath(world, boss),
                   remaining(), step=0.05)
        if _unavailable(world) or not boss.alive():
            return dict(info, status="character_unavailable")
        if live_shell() is None:
            return dict(info, status="shell_unavailable")
        if not _breath(world, boss):
            return dict(info, status="breath_unconfirmed")
        status = aim()
        if status != "aimed":
            return dict(info, status=status)

    if not _kick_available(world):
        return dict(info, status="kick_unavailable")
    breathing = _breath(world, boss)
    if action == "interrupt" and not breathing:
        return dict(info, status="breath_ended")
    previous = {aura.get("caster_guid") for aura in _auras(play, boss) if aura["spell_id"] == CONCUSSION}
    observed = world.tortos_observations
    previous_interrupt = observed.last_interrupt
    cast = world.casts.run(world, KICK_SHELL, guid, min(5, remaining()))
    info.update(cast=cast, breath_before_kick=breathing)
    if cast["status"] != "executed":
        return dict(info, status=cast["status"])

    def hit_boss():
        return any(aura["spell_id"] == CONCUSSION and aura.get("caster_guid") == str(guid)
                   for aura in _auras(play, boss)) and str(guid) not in previous

    def interrupt_receipt():
        receipt = observed.last_interrupt
        if (receipt is not previous_interrupt and receipt is not None
                and receipt["target_guid"] == str(boss.guid) and receipt["caster_guid"] == str(guid)):
            return receipt
        return None

    play._wait(lambda: cannot_continue() or interrupt_receipt() or (not breathing and hit_boss()),
               min(5, remaining()), step=0.1)
    receipt = interrupt_receipt()
    hit = bool(receipt) or hit_boss()
    launched = _has_aura(play, shell, SHELL_LAUNCHED) or hit
    status = "breath_interrupted" if receipt else "boss_hit" if hit else (
        "shell_launched" if launched else "launch_unconfirmed"
    )
    return dict(info, status=status, shell_launched=launched, boss_hit=hit, interrupt=receipt)


def execute(world, args):
    arguments = list(args)
    timeout = 60.0
    if arguments and arguments[-1].startswith("timeout="):
        timeout = float(arguments.pop().partition("=")[2])
    if (not arguments or len(arguments) > 2 or arguments[0] not in ("status", "aim", "kick", "interrupt")
            or (len(arguments) == 2 and (arguments[0] == "status" or not arguments[1].isdecimal()
                                         or not 0 < int(arguments[1]) < 1 << 64))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(_USAGE)
    action = arguments[0]
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif _unavailable(world):
        result = {"status": "character_unavailable"}
    else:
        boss = _target(world, TORTOS)
        if action == "status":
            result = dict(_status(world, boss), status="inside")
        elif boss is None or not boss.alive():
            result = {"status": "boss_unavailable"}
        else:
            guid = int(arguments[1]) if len(arguments) == 2 else None
            target = next((obj for obj in _shells(world)
                           if (guid is None or obj.guid == guid) and _ready(world.play, obj)), None)
            deadline = time.monotonic() + timeout
            result = ({"status": "shell_unavailable"} if target is None else
                      _use_shell(world, boss, target, action, lambda: max(0.0, deadline - time.monotonic())))
    emit_data(world, "tortos_result", dict(result, action=action, map_id=world.map_id))
