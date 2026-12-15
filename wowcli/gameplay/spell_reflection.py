"""Activate warrior reflection and observe the realm's reflected spells."""

import math
from time import monotonic

from wowcli.gameplay import auras, group_healing, targeting
from wowcli.session import emit_data


SPELLS = {"personal": (23920, "Spell Reflection"), "group": (114028, "Mass Spell Reflection")}
AURA_IDS = {spell for spell, _ in SPELLS.values()}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: spell-reflect [personal|group [preview=1] [wait=SECONDS [watch=NAME_OR_GUID]] [timeout=SECONDS]]"


def _members(world, mode):
    roster = group_healing.group_members(world)
    if mode == "personal":
        return {world.char_guid: roster[world.char_guid]}
    return roster


def _member_state(world, guid, member):
    player = world.play
    unit = player.objs.get(guid)
    visible = unit is not None and unit.kind == "player"
    effects = [auras.reported_aura((slot, stamp, aura))
               for slot, (stamp, aura) in player.combat.auras.get(guid, {}).items()
               if visible and aura["spell_id"] in AURA_IDS]
    return {"guid": str(guid), "name": member["name"], "visible": visible, "auras": effects}


def _recent(world, guids, since=0):
    targets = {str(guid) for guid in guids}
    return [row for row in world.combat_log.events if row["sequence"] > since
            and row["type"] == "reflect" and row["target_guid"] in targets]


def _active(world, guid, spell, caster):
    return auras.observed_aura(world.play.combat.auras.get(guid, {}), spell, caster)


def _activate(world, members, data, timeout, wait, watch):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    spell = data["spell_id"]
    if not world.pos or player.pending_worldport is not None or player.is_dead() or player.on_taxi():
        return dict(data, status="unavailable")
    if player.cast_control.active is not None:
        return dict(data, status="busy_casting")
    if spell not in player.known_spells:
        return dict(data, status="spell_not_learned" if player.spellbook_seen else "spellbook_unavailable")
    equipment = player.spell_equipment(spell)
    data["equipment"] = equipment
    # The realm can accept Spell Reflection without a shield in some states.
    # Keep client equipment data as a preview and let the realm judge the cast.
    cooldown = player.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog)
    if cooldown:
        return dict(data, status="cooldown", cooldown=cooldown)
    if data["preview"]:
        return dict(data, status="ready")

    def same_session():
        return world.play is player and world.char_guid == caster and world.map_id == map_id

    baseline = {guid: _active(world, guid, spell, caster) for guid in members}
    mark = world.combat_log.sequence
    deadline = monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    data.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(data, status="session_changed")
    if cast["status"] != "executed":
        return dict(data, status=cast["status"])

    visible = {guid for guid in members if (unit := player.objs.get(guid)) is not None and unit.kind == "player"}
    hit_guids = {int(guid) for guid in cast["hits"]} & members.keys()
    expected = (hit_guids | {caster}) & visible
    applied = {}

    def observed():
        if not same_session():
            return True
        for guid in visible:
            aura = _active(world, guid, spell, caster)
            if aura and auras.observed_change(baseline[guid], aura):
                applied[guid] = aura
        return expected <= applied.keys()

    player._wait(observed, max(0.0, deadline - monotonic()), step=0.05)
    if not same_session():
        return dict(data, status="session_changed")

    watched = applied.keys() if watch is None else applied.keys() & {watch}
    wait_timed_out = False
    if wait and watched:
        observed_reflect = player._wait(lambda: not same_session() or bool(_recent(world, watched, since=mark)),
                                        wait, step=0.05)
        wait_timed_out = not observed_reflect
        if not same_session():
            return dict(data, status="session_changed")
    reflections = _recent(world, applied, since=mark)
    recipients = [{"guid": str(guid), "name": members[guid]["name"], "aura": auras.reported_aura(applied[guid])}
                  for guid in members if guid in applied]
    missed = [str(guid) for guid in members if guid in hit_guids | expected and guid not in applied]
    if reflections:
        status = "reflected"
    elif recipients:
        status = "partially_applied" if missed else "applied"
    else:
        status = "aura_unconfirmed"
    return dict(data, status=status, recipients=recipients, unconfirmed_guids=missed, reflections=reflections,
                reflection_wait_timed_out=wait_timed_out)


def execute(world, args, positional, options):
    if (len(positional) > 1 or (positional and positional[0] not in SPELLS)
            or len(args) != len(positional) + len(options) or (not positional and options)
            or options.keys() - {"preview", "wait", "watch", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("timeout must be finite and positive and wait must be finite and nonnegative")
    if "preview" in options and wait:
        raise ValueError("wait requires activating Spell Reflection")
    mode = positional[0] if positional else None
    if "watch" in options and (mode != "group" or not wait or not options["watch"]):
        raise ValueError("watch requires group reflection with a positive wait")
    members = _members(world, mode)
    data = {"members": [_member_state(world, guid, member) for guid, member in members.items()],
            "request_sent": False}
    if mode is None:
        data.update(status="observed", reflections=_recent(world, members)[-20:],
                    spells=[{"mode": key, "spell_id": spell, "name": name, "known": spell in world.play.known_spells}
                            for key, (spell, name) in SPELLS.items()])
    else:
        spell, name = SPELLS[mode]
        data.update(mode=mode, spell_id=spell, name=name, preview="preview" in options)
        token = options.get("watch")
        watch = targeting.resolve(world, token) if token else None
        if token and watch not in members:
            data.update(status="watch_target_outside_group", watch_target=token)
        else:
            if watch is not None:
                data["watch_target_guid"] = str(watch)
            data = _activate(world, members, data, timeout, wait, watch)
    emit_data(world, "spell_reflect", data)
