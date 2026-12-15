"""Cast a group resurrection and track the offer through recipient recovery."""

import math
import time

from wowcli.gameplay import resurrection_packets, spell_info, targeting, unit_references
from wowcli.packet import ByteReader
from wowcli.session import emit_data


NORMAL = (2006, 2008, 7328, 50769, 115178)
COMBAT = (20484, 61999)
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
CORPSE_BONES = 1
DEFAULT_TIMEOUT = 15.0
USAGE = ("usage: resurrect NAME_OR_GUID|@party1 [spell=ID] [preview=1] "
         "[timeout=SECONDS] [wait=SECONDS]")
ANSWER_USAGE = "usage: res-accept [decline] [preview=1] [wait=SECONDS]"


def _choice(play, requested, in_combat):
    if requested is not None:
        return requested if requested in play.known_spells else None
    preference = (*NORMAL, *COMBAT) if not in_combat else COMBAT
    return next((spell for spell in preference if spell in play.known_spells), None)


def _member(world, token):
    group = world.party.group
    if not group:
        return None
    if token.startswith("@"):
        return unit_references.group_targets(group, world.char_guid).get(token.casefold())
    guid = targeting.resolve(world, token)
    return next((row for row in group["members"] if row["guid"] == str(guid)), None)


def _body(play, owner, owner_field, flags_field):
    player = play.objs.get(owner)
    if player is not None and player.kind == "player":
        if player.alive() or not player.is_ghost():
            return player
    return next((obj for obj in play.objs.values()
                 if obj.kind == "corpse" and obj.u64(owner_field) == owner and not obj.u32(flags_field) & CORPSE_BONES
                 and obj.position() is not None), None)


def _seconds(value, *, allow_zero=False):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0 or (not seconds and not allow_zero):
        raise ValueError("expected finite seconds" + (" >= 0" if allow_zero else " > 0"))
    return seconds


class PartyResurrection:
    def __init__(self):
        self.watching = None
        self.sent = False
        self.offer = None

    def observe_execute(self, body):
        if self.watching is None:
            return
        caster, spell, owners = resurrection_packets.execute_resurrections(ByteReader(body))
        expected_caster, expected_spell, owner = self.watching
        if caster == expected_caster and spell == expected_spell and owner in owners:
            self.sent = True

    def receive_offer(self, world, caster, spell):
        self.offer = {"caster_guid": str(caster), "spell_id": spell}
        emit_data(world, "resurrection_offer", self.offer)

    def _cast(self, world, token, requested, preview, timeout, wait, owner_field, flags_field):
        play, caster, map_id = world.play, world.char_guid, world.map_id
        result = {"preview": preview, "request_sent": False}
        me = play.me()
        if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
                or play.is_dead() or play.on_taxi() or world._mguid() != caster):
            return dict(result, status="unavailable")
        in_combat = play.in_combat()
        spell = _choice(play, requested, in_combat)
        result["caster_in_combat"] = in_combat
        if spell is None:
            if not play.spellbook_seen:
                return dict(result, status="spellbook_unavailable")
            if requested is None and in_combat and play.known_spells.intersection(NORMAL):
                return dict(result, status="combat_resurrection_not_learned")
            return dict(result, status="spell_not_learned")
        result.update(spell_id=spell, combat_resurrection=spell in COMBAT)
        if in_combat and spell in NORMAL:
            return dict(result, status="out_of_combat_required")

        member = _member(world, token)
        if member is None:
            return dict(result, status="group_member_unavailable")
        target = int(member["guid"])
        result.update(target_guid=str(target), target_name=member["name"])
        if target == caster:
            return dict(result, status="self_target")
        subject = _body(play, target, owner_field, flags_field)
        if subject is None or (position := subject.position()) is None:
            return dict(result, status="body_not_visible")
        if subject.kind == "player" and subject.alive():
            return dict(result, status="target_alive")

        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, me.combat_reach + subject.combat_reach, 0, FRIENDLY_RANGE, subject.entry)
        result.update(body_guid=str(subject.guid), body_kind=subject.kind, distance_yards=round(distance, 2), range=bounds)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        if cooldown := play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                       include_spell_estimates=preview):
            return dict(result, status="cooldown", cooldown=cooldown)
        if preview:
            return dict(result, status="ready")

        def same_session():
            return world.play is play and world.char_guid == caster and world.map_id == map_id

        def revived():
            obj = play.objs.get(target)
            return obj is not None and obj.kind == "player" and obj.alive()

        self.watching, self.sent = (caster, spell, target), False
        deadline = time.monotonic() + timeout
        try:
            cast = world.casts.run(world, spell, subject.guid, timeout, check_cooldown=True)
            result.update(cast=cast, request_sent=cast["status"] != "cooldown")
            if not same_session():
                return dict(result, status="session_changed")
            if cast["status"] != "executed":
                return dict(result, status=cast["status"])
            play._wait(lambda: not same_session() or self.sent, max(0.0, deadline - time.monotonic()))
            if not same_session():
                return dict(result, status="session_changed")
            if not self.sent:
                return dict(result, status="offer_unconfirmed")
        finally:
            self.watching = None

        if wait:
            play._wait(lambda: not same_session() or revived(), wait)
        if not same_session():
            return dict(result, status="session_changed")
        return dict(result, status="resurrected" if revived() else "offer_sent")

    def execute(self, world, args, positional, options, owner_field, flags_field):
        if (len(positional) != 1 or len(args) != len(positional) + len(options)
                or set(options) - {"spell", "preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        requested = int(options["spell"]) if "spell" in options else None
        if requested is not None and requested not in (*NORMAL, *COMBAT):
            raise ValueError("choose a supported group resurrection spell ID")
        timeout = _seconds(options.get("timeout", DEFAULT_TIMEOUT))
        wait = _seconds(options.get("wait", 0), allow_zero=True)
        result = self._cast(world, positional[0], requested, "preview" in options, timeout, wait, owner_field, flags_field)
        emit_data(world, "resurrect_result", result)

    def answer(self, world, args, positional, options):
        if (positional not in ([], ["accept"], ["yes"], ["1"], ["decline"], ["no"], ["0"])
                or len(args) != len(positional) + len(options)
                or set(options) - {"preview", "wait"} or options.get("preview", "1") != "1"):
            raise ValueError(ANSWER_USAGE)
        wait = _seconds(options.get("wait", 0), allow_zero=True)
        play, caster = world.play, world.char_guid
        offer = self.offer if world.resurrect_request_guid else None
        result = {"offer": offer, "request_sent": False, "preview": "preview" in options}
        if offer is None:
            result["status"] = "no_offer"
        elif play.death.state(world) == "alive":
            result["status"] = "already_alive"
        elif "preview" in options:
            result["status"] = "offer_pending"
        else:
            accept = not positional or positional[0] in {"accept", "yes", "1"}
            world.res_accept(accept=accept)
            self.offer = None
            result.update(status="accepted" if accept else "declined", request_sent=True)
            if accept and wait:
                play._wait(lambda: world.play is not play or world.char_guid != caster
                           or play.death.state(world) == "alive", wait)
                if world.play is not play or world.char_guid != caster:
                    result["status"] = "session_changed"
                else:
                    result["status"] = "resurrected" if play.death.state(world) == "alive" else "resurrection_unconfirmed"
        emit_data(world, "resurrection_response", result)
