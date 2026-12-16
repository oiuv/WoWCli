"""Start Zen Meditation and observe protection, charges and incoming hits."""

import math
import time

from wowcli.gameplay import auras, group_healing
from wowcli.session import emit_data


SPELL, REDIRECT_AURA = 115176, 131523
RADIUS = 30.0
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: zen-meditation [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _charges(world):
    effect = auras.active_self_aura(world, REDIRECT_AURA)
    return effect[2]["stacks_or_charges"] if effect is not None else None


def _party_auras(play, caster, members):
    result = []
    for guid, member in members.items():
        if guid == caster or guid not in play.objs:
            continue
        current = auras.observed_aura(play.combat.auras.get(guid, {}), SPELL, caster)
        if current is not None and current[2]["effect_mask"] & 1:
            aura = auras.reported_aura(current)
            if aura["remaining_ms"] != 0:
                result.append({"guid": str(guid), "name": member["name"], "aura": aura})
    return result


def _watch(world, activity, checkpoint, wait, same_context):
    play, log, guid = world.play, world.combat_log, str(world.char_guid)
    last_charges = _charges(world)
    changes, damage = [], []
    end, ended_at = "window_elapsed", None

    def sample():
        nonlocal checkpoint, last_charges, end, ended_at
        if not same_context():
            end = "session_changed"
            return True
        for event in log.events:
            if event["sequence"] > checkpoint and event["type"] == "damage" and event["target_guid"] == guid:
                damage.append(event)
        checkpoint = log.sequence
        current = _charges(world)
        if current is not None and current != last_charges:
            changes.append({"before": last_charges, "after": current})
            last_charges = current
        if activity.outcome is None:
            return False
        # The final melee damage and interrupt can follow the channel-end packet.
        ended_at = time.monotonic() if ended_at is None else ended_at
        end = activity.outcome
        return time.monotonic() - ended_at >= 0.3

    play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "redirect_charge_changes": changes,
            "last_observed_redirect_charges": last_charges, "incoming_damage": damage}


def _run(world, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False, "base_duration_ms": 8000,
              "expected_damage_reduction_pct": 90, "base_redirect_charges": 5, "party_radius_yards": RADIUS}
    if (play.me() is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    members = group_healing.group_members(world)
    candidates = [row for row in group_healing.preview_candidates(world, members, world.pos, RADIUS)
                  if row["guid"] != str(caster)]
    if preview:
        result["party_candidates"] = candidates
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    checkpoint = world.combat_log.sequence
    previous_channel = play.cast_control.ended_channel
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    activity = own_aura = None
    party_auras = []
    party_deadline = None
    expected = {row["guid"] for row in candidates}

    def observed():
        nonlocal activity, own_aura, party_auras, party_deadline
        if not same_context():
            return True
        for current in (play.cast_control.active, play.cast_control.ended_channel):
            if (current is not None and current is not previous_channel and current.kind == "channel"
                    and current.matches(SPELL, cast["cast_sequence"])):
                activity = current
                activity.sequence = cast["cast_sequence"]
                break
        own_aura = auras.active_self_aura(world, SPELL) or own_aura
        party_auras = _party_auras(play, caster, members) or party_auras
        if activity and activity.outcome:
            return True
        if activity is None or own_aura is None:
            return False
        if expected <= {row["guid"] for row in party_auras}:
            return True
        now = time.monotonic()
        party_deadline = now + 0.35 if party_deadline is None else party_deadline
        return now >= party_deadline

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    result.update(aura=auras.reported_aura(own_aura) if own_aura is not None else None, party_auras=party_auras,
                  redirect_charges=_charges(world))
    if activity is None:
        return dict(result, status="channel_unconfirmed", activity=None)
    result.update(status=activity.outcome or "channeling", activity=activity.fields())
    if wait:
        result["observation"] = _watch(world, activity, checkpoint, wait, same_context)
    return result


def execute(world, args, positional, options):
    preview = "preview" in options
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1" or (preview and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "zen_meditation", _run(world, preview, timeout, wait))
