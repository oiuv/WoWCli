"""Handle Reshape Life tank swaps and Mutated Construct abilities at Amber-Shaper Un'sok."""

import math
import time

from wowcli.gameplay.cast_control import SpellActivity, decode_failure
from wowcli.session import emit_data


MAP_ID = 1009
BOSS, MONSTROSITY, LIVING_AMBER, BURNING_AMBER = 62511, 62711, 62691, 62512
SCALPEL = 62510
RESHAPE, RESHAPE_CHANNEL = 122370, 122784
STRIKE, EXPLOSION, STRUGGLE = 122389, 122398, 122395
DESTABILIZE, BREAK_FREE, CONSUME, CONSUMED = 123059, 123060, 123156, 122516
CARAPACE, MUTATION, GROWTH = 122540, 122556, 122547
_TAUNTS = (355, 62124, 56222, 6795, 115546)
_WILLPOWER = 10
_IN_COMBAT = 0x00080000
_CONSUME_RANGE = 7.5
_EXPLOSION_BYTES = EXPLOSION.to_bytes(4, "little")
_USAGE = ("usage: unsok status | swap | strike [boss|monstrosity|GUID] | interrupt | struggle | consume | break-free "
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


def _willpower(world, guid=None):
    guid = world.char_guid if guid is None else guid
    reshape = _aura(world, guid, RESHAPE)
    combat = world.play.combat
    if reshape is None or combat.power_seen_at.get(guid, {}).get(_WILLPOWER, 0) < reshape[0]:
        return None
    return combat.power.get(guid, {}).get(_WILLPOWER)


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


def _party(world):
    for member in (world.party.group or {}).get("members", ()):
        guid = int(member["guid"])
        obj = world.play.objs.get(guid)
        if guid != world.char_guid and obj is not None and obj.kind == "player":
            yield obj, member["name"]


def _channel_ms(channel):
    seen, aura = channel
    duration = aura.get("remaining_ms")
    if duration is None:
        duration = 2500  # SpellDuration entry 66 for Reshape Life
    return max(0, duration - int((time.monotonic() - seen) * 1000))


def _move_out(world, boss, target_field, remaining):
    """Use the scalpel cast to leave room for the construct's first Willpower tick."""
    origin = boss.position()
    start = world.pos
    if math.dist(start[:2], origin[:2]) >= 32.:
        return {"movement": "held_position"}

    def stopped():
        return (not _ready(world) or boss.guid not in world.play.objs
                or not _casting_scalpel(boss, target_field) or _own(world, RESHAPE_CHANNEL) is not None)

    heading = math.atan2(start[1] - origin[1], start[0] - origin[0])
    for turn in (0, 45, -45, 90, -90):
        angle = heading + math.radians(turn)
        goal = (origin[0] + 34.5 * math.cos(angle), origin[1] + 34.5 * math.sin(angle), start[2])
        path, _ = world.play.nav_path(start, goal, allow_partial=False)
        if not path or math.dist(path[-1][:2], goal[:2]) > 1.:
            continue
        if sum(math.dist(a, b) for a, b in zip([start, *path], path)) > world.play.run_speed() * 6:
            continue
        destination = path[-1]
        movement = world.play.walk_to(lambda: destination, 1., "unsok", ["swap"], timeout=min(7., remaining()),
                                      abort_fn=stopped, fail="return", require_path=True, allow_ground_links=False)
        return {"movement": movement, "destination": destination}
    return {"movement": "route_unavailable"}


def _casting_scalpel(boss, target_field):
    return (boss.u64(target_field) >> 32) & 0xFFFFF == SCALPEL


def _taunt(world, boss, spell, channel, remaining):
    cooldown = world.play.combat.blocking_cooldown(world.char_guid, spell_id=spell)
    if cooldown:
        return {"status": "cooldown", "cooldown": cooldown}
    world.play.face(boss.position())
    world.set_selection(boss.guid)
    delay = _channel_ms(channel) if channel else 0
    cast = world.casts.run(world, spell, boss.guid, min(3., remaining()))
    result = {"cast": cast, "taunt_channel_ms": delay}
    if cast["status"] != "executed":
        result["status"] = cast["status"]
    elif str(boss.guid) not in cast["hits"]:
        result["status"] = "taunt_unconfirmed"
    return result


def _swap(world, target_field, remaining):
    """Cover the end of Reshape Life and verify aggro and a surviving construct."""
    boss = _target(world, BOSS)
    if _phase(world, boss) != 1:
        return {"status": "phase_one_required"}
    if not any(member.alive() for member, _ in _party(world)):
        return {"status": "teammate_required"}
    taunt = next((spell for spell in _TAUNTS if spell in world.play.known_spells), None)
    if taunt is None:
        return {"status": "taunt_not_known"}
    result = {"status": "reshape_unobserved", "taunt_spell_id": taunt}
    partner = None
    tanking = False
    while remaining() > 0:
        if not _ready(world):
            return dict(result, status="character_unavailable")
        if _own(world, RESHAPE_CHANNEL) or _own(world, RESHAPE):
            world.play._wait(lambda: not _ready(world) or (_willpower(world) or 0) > 0,
                             min(5., remaining()), step=.05)
            if not _ready(world):
                return dict(result, status="character_unavailable")
            return dict(result, status="construct_ready" if (_willpower(world) or 0) > 0 else "reshape_unconfirmed")
        boss = world.play.objs.get(boss.guid)
        if _phase(world, boss) != 1 or not boss.alive():
            return dict(result, status="phase_ended")
        if partner is None:
            for member, name in _party(world):
                if member.alive() and _aura(world, member.guid, RESHAPE_CHANNEL, caster=boss.guid):
                    partner = member.guid
                    result.update(ally_guid=str(partner), ally_name=name, status="swap_unconfirmed")
                    break
        if partner is None:
            if _casting_scalpel(boss, target_field):
                if tanking and "movement" not in result:
                    result.update(_move_out(world, boss, target_field, remaining))
            elif boss.u64(target_field):
                tanking = boss.u64(target_field) == world.char_guid
        else:
            ally = world.play.objs.get(partner)
            if ally is None or not ally.alive():
                return dict(result, status="ally_lost" if ally is None else "ally_dead")
            channel = _aura(world, partner, RESHAPE_CHANNEL, caster=boss.guid)
            transformed = _aura(world, partner, RESHAPE) is not None
            focused = boss.u64(target_field) == world.char_guid
            power = _willpower(world, partner)
            if transformed and focused and power is not None and power > 0:
                return dict(result, status="tank_swap_confirmed" if "cast" in result else "tank_held",
                            ally_willpower=power)
            # The end of Amber Scalpel restores the previous target. With room
            # to retreat, let that happen before using the three-second taunt.
            # At close range there is no time to wait for the transformation.
            in_reach = ally.position() is not None and math.dist(ally.position(), boss.position()) < 25.
            due = transformed or (channel and in_reach and _channel_ms(channel) <= 1250)
            if due and not focused and "cast" not in result:
                attempt = _taunt(world, boss, taunt, channel, remaining)
                result.update(attempt)
                if "status" in attempt:
                    return result
        world.pump(min(.05, remaining()))
    return result


def _status(world, target_field):
    boss = _target(world, BOSS)
    phase = _phase(world, boss)
    reshape = _own(world, RESHAPE)
    explosion = _player_explosion(world)
    self_obj = world.play.objs.get(world.char_guid)
    target_guid = boss.u64(target_field) if boss else None
    party = []
    for obj, name in _party(world):
        channel = _aura(world, obj.guid, RESHAPE_CHANNEL)
        party.append({"guid": str(obj.guid), "name": name, "alive": obj.alive(),
                      "reshape_channel_ms": _channel_ms(channel) if channel else None,
                      "construct": _aura(world, obj.guid, RESHAPE) is not None,
                      "willpower": _willpower(world, obj.guid)})
    targets = []
    for obj in _units(world, (BOSS, MONSTROSITY, LIVING_AMBER)):
        aura = _aura(world, obj.guid, DESTABILIZE)
        cast = world.unsok_observations.current(obj.guid)
        targets.append({"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(), "health": obj.health,
                        "destabilize_stacks": aura[1]["stacks_or_charges"] if aura else 0,
                        "amber_explosion": cast.fields() if cast else None})
    return {"phase": phase, "boss_target_guid": str(target_guid) if target_guid else None, "party": party,
            "reshape_in_progress": _own(world, RESHAPE_CHANNEL) is not None,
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
    if not args or args[0] not in ("swap", "strike", "interrupt", "struggle", "consume", "break-free"):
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
    default = 35.0 if action == "swap" else 20.0
    return action, label, default if timeout is None else timeout


def execute(world, args, target_field):
    action, label, timeout = _parse(args)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        if action == "status":
            result = {"status": "inside"}
        elif action != "swap" and not _construct_ready(world):
            result = {"status": "construct_unavailable"}
        else:
            deadline = time.monotonic() + timeout

            def remaining():
                return max(0.0, deadline - time.monotonic())

            if action == "swap":
                result = _swap(world, target_field, remaining)
            elif action in ("strike", "interrupt"):
                result = _strike(world, label, action == "interrupt", remaining)
            elif action == "struggle":
                result = _struggle(world, remaining)
            elif action == "consume":
                result = _consume(world, remaining)
            else:
                result = _break_free(world, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            result = dict(_status(world, target_field), **result)
    emit_data(world, "unsok_result", dict(result, action=action, map_id=world.map_id))
