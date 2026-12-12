"""Operate the Mutated Construct in Amber-Shaper Un'sok's encounter."""

import math
import time

from wowcli.gameplay.cast_control import SpellActivity, decode_failure
from wowcli.session import emit_data


MAP_ID = 1009
BOSS, MONSTROSITY, LIVING_AMBER, BURNING_AMBER = 62511, 62711, 62691, 62512
RESHAPE, RESHAPE_CHANNEL = 122370, 122784
STRIKE, EXPLOSION, STRUGGLE = 122389, 122398, 122395
DESTABILIZE, BREAK_FREE, CONSUME, CONSUMED = 123059, 123060, 123156, 122516
CARAPACE, MUTATION, GROWTH = 122540, 122556, 122547
_WILLPOWER = 10
_IN_COMBAT = 0x00080000
_CONSUME_RANGE = 7.5
_EXPLOSION_BYTES = EXPLOSION.to_bytes(4, "little")
_USAGE = ("usage: unsok status | strike [boss|monstrosity|GUID] | interrupt | struggle | consume | break-free "
          "(actions accept timeout=SECONDS)")


class Observations:
    """A Monstrosity's Amber Explosion is independent of the player's read bar."""

    def __init__(self):
        self.cast = None
        self.caster = None

    def observe_start(self, world, cast):
        if cast["spell_id"] != EXPLOSION or not cast["cast_time_ms"] or cast["flags"] & 1:
            return
        caster = world.play.objs.get(int(cast["caster_guid"]))
        if caster is None or caster.entry != MONSTROSITY:
            return
        if self.cast is not None:
            self.cast.outcome = "superseded"
        duration = cast["cast_time_ms"]
        self.cast = SpellActivity("cast", EXPLOSION, cast["cast_sequence"], duration, time.monotonic() + duration / 1000)
        self.caster = caster.guid

    def watches_spell(self, world, body):
        return world.map_id == MAP_ID and self.cast is not None and self.cast.outcome is None and _EXPLOSION_BYTES in body

    def observe_success(self, cast):
        self._finish(int(cast["caster_guid"]), cast["spell_id"], cast["cast_sequence"], "completed")

    def observe_failure(self, reader):
        if self.cast is not None and self.cast.outcome is None:
            self._finish(*decode_failure(reader), "interrupted")

    def _finish(self, guid, spell, sequence, outcome):
        if self.caster == guid and self.cast is not None and self.cast.outcome is None and self.cast.matches(spell, sequence):
            self.cast.outcome = outcome

    def current(self, guid):
        cast = self.cast
        if guid == self.caster and cast is not None and cast.outcome is None and cast.remaining_ms():
            return cast
        return None


def _aura(world, guid, spell, *, caster=None):
    return next(((seen, row) for seen, row in world.play.combat.auras.get(guid, {}).values()
                 if row["spell_id"] == spell and (caster is None or row["caster_guid"] == str(caster))), None)


def _own(world, spell):
    return _aura(world, world.char_guid, spell)


def _willpower(world):
    reshape = _own(world, RESHAPE)
    combat = world.play.combat
    if reshape is None or combat.power_seen_at.get(world.char_guid, {}).get(_WILLPOWER, 0) < reshape[0]:
        return None
    return combat.power.get(world.char_guid, {}).get(_WILLPOWER)


def _ready(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _construct_ready(world):
    return _ready(world) and _own(world, RESHAPE) is not None


def _target(world, entry):
    return world.play.nearest(entry, ("unit",), pred=lambda obj: obj.alive())


def _phase(world, boss):
    if boss is None or not boss.unit_flags & _IN_COMBAT:
        return None
    if _aura(world, boss.guid, MUTATION) or _aura(world, boss.guid, GROWTH):
        return 3
    if _aura(world, boss.guid, CARAPACE) or _target(world, MONSTROSITY) is not None:
        return 2
    return 1


def _player_explosion(world):
    cast = world.play.cast_control.active
    if (cast is not None and cast.spell_id == EXPLOSION and cast.kind == "cast"
            and cast.outcome is None and cast.remaining_ms()):
        return cast
    return None


def _break_available(world, phase):
    obj = world.play.objs.get(world.char_guid)
    if obj is None or not obj.max_health:
        return None
    return phase != 3 and obj.health * 5 <= obj.max_health


def _units(world, entries):
    return [obj for entry in entries for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _status(world):
    boss = _target(world, BOSS)
    phase = _phase(world, boss)
    reshape = _own(world, RESHAPE)
    explosion = _player_explosion(world)
    self_obj = world.play.objs.get(world.char_guid)
    targets = []
    for obj in _units(world, (BOSS, MONSTROSITY, LIVING_AMBER)):
        aura = _aura(world, obj.guid, DESTABILIZE)
        cast = world.unsok_observations.current(obj.guid)
        targets.append({"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(), "health": obj.health,
                        "destabilize_stacks": aura[1]["stacks_or_charges"] if aura else 0,
                        "amber_explosion": cast.fields() if cast else None})
    return {"phase": phase, "reshape_in_progress": _own(world, RESHAPE_CHANNEL) is not None,
            "construct": reshape is not None, "willpower": _willpower(world),
            "health": self_obj.health if self_obj else None, "max_health": self_obj.max_health if self_obj else None,
            "break_free_available": _break_available(world, phase) if reshape else False,
            "amber_explosion": explosion.fields() if explosion else None, "targets": targets,
            "burning_amber": [{"guid": str(obj.guid), "position": obj.position(),
                               "in_consume_range": math.dist(obj.position(), world.pos) <= _CONSUME_RANGE}
                              for obj in _units(world, (BURNING_AMBER,))]}


def _await_explosion(world, get_cast, remaining):
    world.play._wait(lambda: not _construct_ready(world) or get_cast() is not None, remaining(), step=0.05)
    return get_cast() if _construct_ready(world) else None


def _strike(world, label, interrupt, remaining):
    if interrupt or label == "monstrosity":
        target = _target(world, MONSTROSITY)
    elif label is None or label == "boss":
        target = _target(world, BOSS)
    else:
        target = next((obj for obj in _units(world, (BOSS, MONSTROSITY, LIVING_AMBER)) if str(obj.guid) == label), None)
    if target is None or not target.attackable():
        return {"status": "target_unavailable"}
    guid = target.guid
    result = {"target_guid": str(guid)}
    watch = world.unsok_observations
    pending = watch.current(guid)
    if interrupt and pending is None:
        pending = _await_explosion(world, lambda: watch.current(guid), remaining)
        if pending is None:
            return dict(result, status="explosion_unobserved")
    current = world.play.objs.get(guid)
    if current is None or not current.alive() or not current.attackable() or current.position() is None:
        return dict(result, status="target_unavailable")
    world.play.face(current.position())
    world.set_selection(guid)
    old = _aura(world, guid, DESTABILIZE, caster=world.char_guid)
    cast = world.casts.run(world, STRIKE, guid, min(5.0, remaining()))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="impact_unconfirmed")

    def applied():
        aura = _aura(world, guid, DESTABILIZE, caster=world.char_guid)
        return aura is not None and (old is None or aura[0] > old[0])

    world.play._wait(lambda: (pending is None or pending.outcome is not None) and applied(),
                     min(1.5, remaining()), step=0.05)
    result["destabilized"] = applied()
    if pending is not None:
        result["explosion_outcome"] = pending.outcome
        if pending.outcome == "interrupted":
            return dict(result, status="explosion_interrupted")
        if interrupt:
            return dict(result, status="interrupt_unconfirmed")
    return dict(result, status="destabilized" if result["destabilized"] else "hit")


def _struggle(world, remaining):
    cast_bar = _await_explosion(world, lambda: _player_explosion(world), remaining)
    if cast_bar is None:
        return {"status": "explosion_unobserved"}
    cast = world.casts.run(world, STRUGGLE, None, min(4.0, remaining()))
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}
    world.play._wait(lambda: cast_bar.outcome is not None, min(2.0, remaining()), step=0.05)
    return {"status": "explosion_interrupted" if cast_bar.outcome == "interrupted" else "interrupt_unconfirmed",
            "cast": cast, "explosion_outcome": cast_bar.outcome}


def _consume(world, remaining):
    pool = _target(world, BURNING_AMBER)
    if pool is None:
        return {"status": "no_burning_amber"}

    def at():
        obj = world.play.objs.get(pool.guid)
        return obj.position() if obj is not None and obj.alive() else None

    if math.dist(world.pos, pool.position()) > _CONSUME_RANGE:
        world.play.walk_to(at, 6.5, "unsok", ["consume"], timeout=remaining(), fail="return", require_path=True,
                           allow_ground_links=False, abort_fn=lambda: not _construct_ready(world)
                           or _player_explosion(world) is not None)
    if not _construct_ready(world):
        return {"status": "construct_unavailable"}
    if _player_explosion(world) is not None:
        return {"status": "amber_explosion_casting"}
    actual = _target(world, BURNING_AMBER)
    if actual is None or math.dist(world.pos, actual.position()) > _CONSUME_RANGE:
        return {"status": "burning_amber_out_of_range"}
    before = _willpower(world)
    aura_before = _own(world, CONSUMED)
    cast = world.casts.run(world, CONSUME, None, min(5.0, remaining()))
    result = {"pool_guid": str(actual.guid), "willpower_before": before, "cast": cast}
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def consumed():
        after = _willpower(world)
        aura = _own(world, CONSUMED)
        gained = before is not None and after is not None and after > before
        buff = aura is not None and (aura_before is None or aura[0] > aura_before[0])
        return _construct_ready(world) and actual.guid not in world.play.objs and (gained or buff)

    world.play._wait(consumed, min(2.0, remaining()), step=0.05)
    return dict(result, status="amber_consumed" if consumed() else "consume_unconfirmed")


def _break_free(world, remaining):
    phase = _phase(world, _target(world, BOSS))
    if phase == 3:
        return {"status": "break_free_unavailable_in_phase_three"}
    available = _break_available(world, phase)
    if available is not True:
        return {"status": "health_above_threshold" if available is False else "health_unobserved"}
    cast = world.casts.run(world, BREAK_FREE, None, min(5.0, remaining()))
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}
    world.play._wait(lambda: not _construct_ready(world), min(2.0, remaining()), step=0.05)
    confirmed = _ready(world) and _own(world, RESHAPE) is None
    return {"status": "broke_free" if confirmed else "break_free_unconfirmed", "cast": cast}


def _parse(args):
    args = list(args)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if args == ["status"] and timeout is None:
        return "status", None, 0.0
    if not args or args[0] not in ("strike", "interrupt", "struggle", "consume", "break-free"):
        raise ValueError(_USAGE)
    action = args[0]
    label = None
    if len(args) == 2 and action == "strike":
        label = args[1]
        if label not in ("boss", "monstrosity"):
            if not label.isascii() or not label.isdecimal() or not 0 < int(label) < 1 << 64:
                raise ValueError(_USAGE)
            label = str(int(label))
    elif len(args) != 1:
        raise ValueError(_USAGE)
    return action, label, 20.0 if timeout is None else timeout


def execute(world, args):
    action, label, timeout = _parse(args)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        if action == "status":
            result = {"status": "inside"}
        elif not _construct_ready(world):
            result = {"status": "construct_unavailable"}
        else:
            deadline = time.monotonic() + timeout

            def remaining():
                return max(0.0, deadline - time.monotonic())

            if action in ("strike", "interrupt"):
                result = _strike(world, label, action == "interrupt", remaining)
            elif action == "struggle":
                result = _struggle(world, remaining)
            elif action == "consume":
                result = _consume(world, remaining)
            else:
                result = _break_free(world, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            result = dict(_status(world), **result)
    emit_data(world, "unsok_result", dict(result, action=action, map_id=world.map_id))
