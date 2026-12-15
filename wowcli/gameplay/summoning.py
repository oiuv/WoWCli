"""Native player-summon offers and warlock ritual interactions."""

import math
from dataclasses import dataclass
from time import monotonic

from wowcli.gameplay import location, targeting, transport_deck, world_view
from wowcli.packet import BitWriter, ByteReader, PacketGuid, guid_byte_seq
from wowcli.session import emit_data


REQUEST = 0x081F
RESPONSE = 0x0A33
RITUAL_SPELL = 698
RITUAL_CIRCLE = 194108
RITUAL_PORTAL = 194097
PORTAL_CAST_SPELL = 61994
DEFAULT_TIMEOUT = 15.0
COMMANDS = {"summon-state", "summon-accept", "summon-ritual", "summon-assist", "summon-member"}


def _position(world):
    return {"map_id": world.map_id, "position": world.pos}


def _member(world, guid):
    group = world.party.group
    return next((member for member in group["members"] if member["guid"] == str(guid)), None) if group else None


@dataclass(frozen=True)
class Offer:
    guid: int
    zone: int
    timeout_ms: int
    expires: float

    def snapshot(self, world):
        member = _member(world, self.guid)
        return {"summoner_guid": str(self.guid), "summoner_name": member["name"] if member else None,
                "zone_id": self.zone, "zone_name": location.entry_name(world.client_catalog, "area", self.zone),
                "timeout_ms": self.timeout_ms,
                "remaining_ms": max(0, math.ceil((self.expires - monotonic()) * 1000))}


def decode_offer(body):
    reader = ByteReader(body)
    guid = PacketGuid()
    guid.masks(reader, (0, 6, 3, 2, 1, 4, 7, 5))
    guid.seqs(reader, (4,))
    zone = reader.read_u32()
    guid.seqs(reader, (7, 3, 1))
    timeout = reader.read_u32()
    guid.seqs(reader, (2, 6, 5, 0))
    if not guid.value():
        raise ValueError("summon request has no summoner")
    return Offer(guid.value(), zone, timeout, monotonic() + timeout / 1000)


def encode_response(guid, accept):
    writer = BitWriter()
    parts = guid.to_bytes(8, "little")
    for index in (1, 3, 5, 2):
        writer.bit(parts[index])
    writer.bit(accept)
    for index in (7, 0, 4, 6):
        writer.bit(parts[index])
    return writer.flush() + guid_byte_seq(guid, (0, 1, 6, 3, 5, 4, 2, 7))


class Summons:
    def __init__(self):
        self.offer = None

    def receive(self, world, body):
        self.offer = decode_offer(body)
        emit_data(world, "summon_request", self.snapshot(world))

    def snapshot(self, world):
        offer = self.offer.snapshot(world) if self.offer else None
        status = "pending" if offer and offer["remaining_ms"] else "expired" if offer else "none"
        return {"status": status, "offer": offer}

    def respond(self, world, accept, expected, timeout):
        state = self.snapshot(world)
        play, character = world.play, world.char_guid
        result = {"offer": state["offer"], "request_sent": False, "accept": accept}
        if state["status"] != "pending":
            return dict(result, status=state["status"])
        if expected is not None and self.offer.guid != expected:
            return dict(result, status="summoner_mismatch")
        if play.me() is None or play.pending_worldport is not None:
            return dict(result, status="unavailable")
        if play.is_dead():
            return dict(result, status="dead")
        if play.in_combat():
            return dict(result, status="in_combat")

        previous = play.teleport_arrival
        result["from"] = _position(world)
        world.send_packet(RESPONSE, encode_response(self.offer.guid, accept))
        self.offer = None
        result["request_sent"] = True
        if not accept:
            return dict(result, status="decline_sent")

        def landing():
            current = play.teleport_arrival
            if (current is not None and current is not previous
                    and play.pending_worldport is None and current["map_id"] == world.map_id):
                return current
            return None

        def same_character():
            return world.play is play and world.char_guid == character

        play._wait(lambda: not same_character() or landing() is not None, timeout)
        if not same_character():
            return dict(result, status="session_changed")
        arrival = landing()
        return dict(result, status="arrived" if arrival else "arrival_unconfirmed", arrival=arrival)


def _timeout(options):
    value = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(value) or value <= 0:
        raise ValueError("summon timeout must be finite and positive")
    return value


def _guid(token):
    guid = int(token, 16 if token.lower().startswith("0x") else 10)
    if not 0 < guid < 1 << 64:
        raise ValueError("enter a positive 64-bit GUID")
    return guid


def _actor_status(world):
    play = world.play
    if play.me() is None or world.pos is None or play.pending_worldport is not None:
        return "unavailable"
    if play.is_dead():
        return "dead"
    if play.in_combat():
        return "in_combat"
    return None

# Both temporary ritual objects are type 18. The opened portal uses the
# meeting-stone interaction and shows a second ritual for the selected member.
MEMBER_RITUAL = 179944
PORTALS = {RITUAL_CIRCLE: (18, "opening_ritual"), RITUAL_PORTAL: (23, "open_portal"),
           MEMBER_RITUAL: (18, "member_ritual")}
INTERACTION_RANGE = 5.0


def _portal(world, obj, owner_field):
    stage = PORTALS.get(obj.entry)
    if obj.kind != "go" or stage is None or obj.go_type != stage[0]:
        return None
    owner = obj.u64(owner_field)
    position = obj.position()
    distance = None
    if position is not None and world.pos is not None:
        distance = round(transport_deck.interaction_distance(world, obj), 2)
    return {"guid": str(obj.guid), "entry": obj.entry, "stage": stage[1],
            "owner_guid": str(owner) if owner else None, "distance": distance,
            "blocks": world_view.interaction_blocks(obj.go_flags)}


def _portals(world, owner_field):
    portals = (_portal(world, obj, owner_field) for obj in world.play.objs.values())
    return sorted((row for row in portals if row and row["distance"] is not None and row["distance"] <= 20),
                  key=lambda row: (row["distance"], row["guid"]))


def _new_portal(world, previous, entry, owner_field, timeout, rejection=lambda: None):
    play = world.play

    def find():
        return next((obj for obj in play.objects_of(entry, ("go",))
                     if obj.guid not in previous and obj.go_type == PORTALS[entry][0]
                     and obj.u64(owner_field) == world.char_guid), None)

    play._wait(lambda: world.play is not play or find() is not None or rejection() is not None, timeout)
    obj = find() if world.play is play else None
    return _portal(world, obj, owner_field) if obj else None


def _start(world, owner_field, preview, timeout):
    result = {"spell_id": RITUAL_SPELL, "preview": preview, "request_sent": False}
    if status := _actor_status(world):
        return dict(result, status=status)
    if RITUAL_SPELL not in world.play.known_spells:
        return dict(result, status="spell_not_known")
    if not world.party.group:
        return dict(result, status="not_grouped")
    if cooldown := world.play.combat.blocking_cooldown(world.char_guid, spell_id=RITUAL_SPELL,
                                                        catalog=world.client_catalog):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    previous = set(world.play.objs)
    deadline = monotonic() + timeout
    cast = world.casts.run(world, RITUAL_SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    portal = _new_portal(world, previous, RITUAL_CIRCLE, owner_field, max(0.0, deadline - monotonic()))
    return dict(result, status="ritual_opened" if portal else "ritual_unconfirmed", object=portal)


def _use(world, owner_field, target_field, guid, preview, timeout, member_token=None):
    result = {"object_guid": str(guid), "preview": preview, "request_sent": False}
    if status := _actor_status(world):
        return dict(result, status=status)
    if not world.party.group:
        return dict(result, status="not_grouped")
    obj = world.play.objs.get(guid)
    if not obj:
        return dict(result, status="object_not_visible")
    portal = _portal(world, obj, owner_field)
    if not portal or (obj.entry == RITUAL_PORTAL) != (member_token is not None):
        return dict(result, status="wrong_object")
    result["object"] = portal
    owner = obj.u64(owner_field)
    if owner != world.char_guid and not _member(world, owner):
        return dict(result, status="not_group_portal")
    if member_token is None and owner == world.char_guid:
        return dict(result, status="owner_already_participates")
    if portal["blocks"]:
        return dict(result, status="object_blocked")
    if portal["distance"] is None or transport_deck.interaction_distance(world, obj) > INTERACTION_RANGE:
        return dict(result, status="out_of_range")

    if member_token is None:
        if preview:
            return dict(result, status="ready")
        world.gameobject_use(guid)
        return dict(result, status="assist_sent", request_sent=True)

    member_guid = targeting.resolve(world, member_token)
    member = _member(world, member_guid)
    if not member or member_guid == world.char_guid or not member["online"]:
        return dict(result, status="choose_online_group_member")
    result["member"] = {"name": member["name"], "guid": member["guid"]}
    if preview:
        return dict(result, status="ready")
    selection = targeting.select(world, target_field, member_guid)
    result["selection"] = selection
    if selection["status"] not in ("selected", "unchanged"):
        return dict(result, status="selection_unconfirmed")

    return _request_member_ritual(world, obj, owner_field, member_guid, timeout, result)


def _request_member_ritual(world, obj, owner_field, member_guid, timeout, result):
    play = world.play
    deadline = monotonic() + timeout

    def ritual_cooldown():
        cooldowns = play.combat.cooldown_snapshot(world.char_guid)["estimated_global_cooldowns"]
        return next((timer for timer in cooldowns if timer["spell_id"] == RITUAL_SPELL), None)

    # A quick click immediately after the warlock's opening cast can hit its GCD.
    if ritual_cooldown() and not play._wait(lambda: ritual_cooldown() is None, timeout):
        return dict(result, status="cooldown", cooldown=ritual_cooldown())

    # Selection and readiness checks pump the network. Recheck the object and
    # roster before issuing the click.
    member = _member(world, member_guid)
    if (world.play is not play or play.objs.get(obj.guid) is not obj
            or not member or not member["online"] or _actor_status(world) or not obj.position()
            or transport_deck.interaction_distance(world, obj) > INTERACTION_RANGE):
        return dict(result, status="interaction_changed")

    prior_failure = play.combat.last_cast_failure

    def rejection():
        failure = play.combat.last_cast_failure
        if failure and failure is not prior_failure and failure["spell_id"] == PORTAL_CAST_SPELL:
            return failure
        return None

    previous = set(play.objs)
    world.gameobject_use(obj.guid)
    ritual = _new_portal(world, previous, MEMBER_RITUAL, owner_field,
                         max(0.0, deadline - monotonic()), rejection)
    result = dict(result, request_sent=True, ritual=ritual)
    if world.play is not play:
        return dict(result, status="session_changed")
    if not ritual and (failure := rejection()):
        return dict(result, status="rejected", failure=failure)
    return dict(result, status="member_ritual_opened" if ritual else "member_ritual_unconfirmed")


USAGES = {
    "summon-state": "summon-state",
    "summon-accept": "summon-accept [decline] [from=GUID] [timeout=SECONDS]",
    "summon-ritual": "summon-ritual [preview=1] [timeout=SECONDS]",
    "summon-assist": "summon-assist OBJECT_GUID [preview=1]",
    "summon-member": "summon-member PORTAL_GUID NAME_OR_GUID [preview=1] [timeout=SECONDS]",
}


def execute(world, verb, args, positional, options, owner_field, target_field):
    flags = {"summon-state": set(), "summon-accept": {"from", "timeout"},
             "summon-assist": {"preview"}}
    counts = {"summon-state": (0,), "summon-accept": (0, 1), "summon-ritual": (0,),
              "summon-assist": (1,), "summon-member": (2,)}
    if (len(args) != len(positional) + len(options) or len(positional) not in counts[verb]
            or set(options) - flags.get(verb, {"preview", "timeout"})
            or options.get("preview", "1") != "1"
            or (verb == "summon-accept" and positional and positional != ["decline"])):
        raise ValueError(f"usage: {USAGES[verb]}")
    timeout = _timeout(options)
    preview = "preview" in options
    if verb == "summon-state":
        emit_data(world, "summon_state", dict(world.summons.snapshot(world), objects=_portals(world, owner_field)))
    elif verb == "summon-accept":
        expected = _guid(options["from"]) if "from" in options else None
        emit_data(world, "summon_result", world.summons.respond(world, not positional, expected, timeout))
    elif verb == "summon-ritual":
        emit_data(world, "summon_ritual", _start(world, owner_field, preview, timeout))
    else:
        member = positional[1] if verb == "summon-member" else None
        result = _use(world, owner_field, target_field, _guid(positional[0]),
                      preview, timeout, member)
        emit_data(world, "summon_member" if member else "summon_assist", result)
