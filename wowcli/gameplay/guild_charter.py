"""Buy, sign and turn in build 18414 guild charters through an ordinary session."""

import shlex

from wowcli.gameplay import guild_charter_packets as wire, inventory, merchant
from wowcli.gameplay.guild import membership
from wowcli.gameplay.guild_members import ERRORS
from wowcli.session import emit_data


CHARTER_ITEM = 5863
PETITIONER = 0x00040000
CREATE_RESULT, INVITE_RESULT = 0, 1
TURN_ERRORS = {2: "already_in_guild", 4: "needs_signatures", 11: "permission_denied", 12: "invalid_name"}
SIGN_ERRORS = {1: "already_signed", 2: "already_in_guild", 3: "own_charter", 4: "wrong_realm",
               5: "signature_limit", 6: "already_signed_another", 7: "restricted_account"}
USAGE = {
    "guild-charter-quote": "NPC_ENTRY",
    "guild-charter-buy": 'NPC_ENTRY "GUILD NAME" confirm=1 [replace=1]',
    "guild-charter": "[CHARTER_GUID]",
    "guild-charter-rename": '"GUILD NAME" [CHARTER_GUID]',
    "guild-charter-offer": "PLAYER_OR_GUID [CHARTER_GUID]",
    "guild-charter-offers": "",
    "guild-charter-sign": "[CHARTER_GUID]",
    "guild-charter-decline": "[CHARTER_GUID]",
    "guild-charter-turn-in": "NPC_ENTRY confirm=1 [CHARTER_GUID]",
}
COMMANDS = USAGE.keys()


def _numeric(token, limit, label):
    if not token.isdecimal() or not 0 < int(token) <= limit:
        raise ValueError(f"select a valid {label}")
    return int(token)


def _guild_name(name):
    encoded = name.encode("utf-8")
    if not name or name != name.strip() or not name.isprintable() or len(name.encode("utf-16-le")) > 48:
        raise ValueError("use a printable guild name of up to 24 characters")
    return encoded


def _carried(world):
    return sorted(guid for _, _, guid, entry, _ in world.play.inventory() if entry == CHARTER_ITEM)


def _choose(available, token):
    if not available:
        return None
    if token is not None:
        wanted = _numeric(token, 0xFFFFFFFFFFFFFFFF, "charter GUID")
        if wanted in available:
            return wanted
        raise ValueError("select a charter GUID from the carried charters or received offers")
    if len(available) != 1:
        raise ValueError("specify a charter GUID when there are multiple charters")
    return next(iter(available))


def _named(world, guids):
    keys = {int(guid) for guid in guids} - {0, world.char_guid}
    world.social.resolve_names(world, sorted(keys))
    return {str(guid): world.social.names.get(guid) for guid in keys} | {str(world.char_guid): world.char_name}


class GuildCharter:
    def __init__(self):
        self.quote = None
        self.details = {}
        self.signatures = None
        self.signed = None
        self.renamed = None
        self.turn_result = None
        self.offers = {}

    def receive(self, world, opcode, reader):
        if opcode == wire.LIST:
            self.quote = wire.decode_list(reader)
        elif opcode == wire.DETAILS:
            details = wire.decode_details(reader)
            self.details[details["charter_id"]] = details
        elif opcode == wire.SIGNATURES:
            listing = wire.decode_signatures(reader)
            guid = int(listing["charter_guid"])
            if guid in _carried(world):
                self.signatures = listing
            else:
                # Both the solicited list and the offer carry the recipient's player GUID.
                # The petition query identifies the actual owner of an incoming charter.
                offer = {key: listing[key] for key in ("charter_guid", "signatures")}
                self.offers[guid] = offer
                self.details.pop(guid & 0xFFFFFFFF, None)
                emit_data(world, "guild_charter_offer", offer)
        elif opcode == wire.SIGN_RESULT:
            self.signed = wire.decode_signed(reader)
            # This realm uses the same notification for signing and declining on the owner's side.
            emit_data(world, "guild_charter_signature_notice", self.signed)
        elif opcode == wire.RENAMED:
            self.renamed = wire.decode_renamed(reader)
        else:
            self.turn_result = wire.decode_turn(reader)

    @staticmethod
    def _clear_guild_error(world):
        for code in (CREATE_RESULT, INVITE_RESULT):
            world.guild_members.results.pop(code, None)

    @staticmethod
    def _guild_error(world):
        for code in (CREATE_RESULT, INVITE_RESULT):
            result = world.guild_members.results.get(code)
            if result and result["result_code"]:
                name = "name_taken" if result["result_code"] == 7 else ERRORS.get(result["result_code"], "unknown")
                return dict(result, status="rejected", reason=name)
        return None

    def _quote(self, world, pack, npc_field, verb, args):
        entry = _numeric(args[0], 0xFFFFFFFF, "petitioner entry")
        npc = world.play.goto_object(
            verb, args, entry, ("unit",), 3.5, 90.0, 15.0,
            pred=lambda obj: obj.alive() and bool(obj.u32(npc_field) & PETITIONER),
        )
        self.quote = None
        world.send_packet(wire.SHOW_LIST, wire.request_guid(pack, wire.SHOW_LIST, npc.guid))
        matched = world.play._wait(lambda: self.quote and self.quote["npc_guid"] == str(npc.guid), 5.0)
        if not matched:
            return {"status": "unconfirmed", "npc_entry": entry, "npc_guid": str(npc.guid)}
        return dict(self.quote, status="confirmed", npc_entry=entry)

    def _query(self, world, pack, guid, *, signatures=False):
        counter = guid & 0xFFFFFFFF
        self.details.pop(counter, None)
        world.send_packet(wire.QUERY, wire.request_guid(pack, wire.QUERY, guid))
        if signatures:
            self.signatures = None
            world.send_packet(wire.SHOW_SIGNATURES, wire.request_guid(pack, wire.SHOW_SIGNATURES, guid))

        def ready():
            details = self.details.get(counter)
            if details is None:
                return False
            return (not signatures or not details["found"]
                    or (self.signatures and self.signatures["charter_guid"] == str(guid)))

        world.play._wait(ready, 5.0)
        details = self.details.get(counter)
        if not details or not details["found"] or details["type"] != wire.CHARTER_TYPE:
            return None
        result = dict(details, charter_guid=str(guid), maximum_signatures=wire.CHARTER_TYPE)
        if signatures and self.signatures and self.signatures["charter_guid"] == str(guid):
            result["signatures"] = self.signatures["signatures"]
        return result

    def _purchase(self, world, writer, pack, npc_field, verb, args):
        name = _guild_name(args[1])
        old = set(_carried(world))
        if old and "replace=1" not in args[3:]:
            return {"status": "charter_already_carried", "charter_guids": [str(guid) for guid in sorted(old)]}
        quote = self._quote(world, pack, npc_field, verb, args)
        if quote["status"] != "confirmed":
            return quote
        before = world.play.money_copper()
        if before is None or before < quote["cost_copper"]:
            return dict(quote, status="insufficient_money", wallet_copper=before)
        self._clear_guild_error(world)
        world.inventory_failure = None
        world.npc_services.replies.pop(merchant.BUY_FAILED, None)
        npc_guid = int(quote["npc_guid"])
        world.send_packet(wire.BUY, wire.buy_packet(writer, pack, npc_guid, name))

        def failure():
            result = self._guild_error(world)
            if result:
                return result
            reply = world.npc_services.replies.get(merchant.BUY_FAILED)
            if reply and reply[0] and reply[1] in (0, npc_guid) and reply[2] == CHARTER_ITEM:
                return {"status": "rejected", "buy_error": reply[0]}
            err = world.inventory_failure
            if err and err[0]:
                return dict(inventory.failure_details(err[0]), status="rejected")
            return None

        def bought():
            return (len(set(_carried(world)) - old) == 1
                    and world.play.money_copper() == before - quote["cost_copper"])

        world.play._wait(lambda: bought() or failure(), 6.0)
        if not bought():
            return quote | (failure() or {"status": "unconfirmed"})
        guid, = set(_carried(world)) - old
        return dict(quote, status="purchased", charter_guid=str(guid), charter=self._query(world, pack, guid))

    def _offer(self, world, writer, guid, requested):
        candidates = {obj.guid for obj in world.play.objs.values() if obj.kind == "player" and obj.guid != world.char_guid}
        target = world.resolve_target(requested)
        if target not in candidates:
            names = _named(world, candidates)
            matches = [int(guid) for guid, name in names.items()
                       if int(guid) in candidates and name and name.casefold() == requested.casefold()]
            target = matches[0] if len(matches) == 1 else None
        if target not in candidates:
            raise ValueError("select an exact nearby character name or GUID from nearby kind=player")
        self._clear_guild_error(world)
        world.send_packet(wire.OFFER, wire.offer_packet(writer, guid, target))
        world.play._wait(lambda: self._guild_error(world), 1.0)
        return {"charter_guid": str(guid), "target_guid": str(target)} | (
            self._guild_error(world) or {"status": "offer_sent"}
        )

    def _offers(self, world, pack):
        missing = [guid for guid in self.offers if guid & 0xFFFFFFFF not in self.details]
        for guid in missing:
            world.send_packet(wire.QUERY, wire.request_guid(pack, wire.QUERY, guid))
        if missing:
            world.play._wait(lambda: all(guid & 0xFFFFFFFF in self.details for guid in missing), 5.0)
        offers = []
        for guid, row in self.offers.items():
            details = self.details.get(guid & 0xFFFFFFFF)
            owner = details.get("owner_guid") if details else None
            offers.append(dict(row, owner_guid=owner, charter=details))
        names = _named(world, (row["owner_guid"] for row in offers if row["owner_guid"]))
        return {"status": "observed", "offers": [dict(row, owner_name=names.get(row["owner_guid"])) for row in offers]}

    def _respond(self, world, pack, guid, signing):
        if not signing:
            world.send_packet(wire.DECLINE, wire.request_guid(pack, wire.DECLINE, guid))
            self.offers.pop(guid, None)
            return {"status": "decline_sent", "charter_guid": str(guid)}
        details = self._query(world, pack, guid)
        if details is None:
            return {"status": "charter_unconfirmed", "charter_guid": str(guid)}
        if details["owner_guid"] == str(world.char_guid):
            return {"status": "own_charter", "charter_guid": str(guid)}
        self.signed = None
        self._clear_guild_error(world)
        world.send_packet(wire.SIGN, wire.request_guid(pack, wire.SIGN, guid))

        def matched():
            return (self.signed and self.signed["charter_guid"] == str(guid)
                    and self.signed["player_guid"] == str(world.char_guid))

        world.play._wait(lambda: matched() or self._guild_error(world), 6.0)
        if matched():
            code = self.signed["result_code"]
            status = "signed" if code == 0 else SIGN_ERRORS.get(code, "rejected")
            if code in (0, 1):
                self.offers.pop(guid, None)
            return dict(self.signed, status=status, guild_name=details["guild_name"])
        return {"charter_guid": str(guid)} | (self._guild_error(world) or {"status": "unconfirmed"})

    def _rename(self, world, writer, pack, guid, name, current):
        encoded = _guild_name(name)
        result = {"charter_guid": str(guid), "guild_name": name}
        if current == name:
            return dict(result, status="unchanged")
        self.renamed = None
        self._clear_guild_error(world)
        world.send_packet(wire.RENAME, wire.rename_packet(writer, pack, guid, encoded))
        world.play._wait(lambda: self.renamed == result or self._guild_error(world), 5.0)
        return result | (self._guild_error(world) or {"status": "renamed" if self.renamed == result else "unconfirmed"})

    def _turn_in(self, world, pack, fields, npc_field, verb, args, guid, details):
        signature_count = len(details["signatures"])
        if details["required_signatures"] > details["maximum_signatures"]:
            return {"status": "realm_signature_limit", "charter": details}
        if signature_count < details["required_signatures"]:
            return {"status": "needs_signatures", "signature_count": signature_count,
                    "required_signatures": details["required_signatures"]}
        quote = self._quote(world, pack, npc_field, verb, args)
        if quote["status"] != "confirmed":
            return quote
        self.turn_result = None
        self._clear_guild_error(world)
        world.send_packet(wire.TURN_IN, wire.request_guid(pack, wire.TURN_IN, guid))

        def created():
            return self.turn_result == 0 and membership(world, fields[0]) != 0 and guid not in _carried(world)

        world.play._wait(lambda: created() or self._guild_error(world) or bool(self.turn_result), 8.0)
        if created():
            return {"status": "created", "guild_guid": str(membership(world, fields[0])),
                    "guild_name": details["guild_name"], "charter_guid": str(guid)}
        status = TURN_ERRORS.get(self.turn_result, "rejected") if self.turn_result else "unconfirmed"
        return self._guild_error(world) or {"status": status, "result_code": self.turn_result}

    def _execute(self, world, writer, pack, fields, npc_field, verb, args):
        if verb == "guild-charter-quote":
            return self._quote(world, pack, npc_field, verb, args)
        if verb == "guild-charter-offers":
            return self._offers(world, pack)
        if membership(world, fields[0]):
            return {"status": "already_in_guild"}
        if world.play.is_dead():
            return {"status": "character_unavailable"}
        if verb == "guild-charter-buy":
            return self._purchase(world, writer, pack, npc_field, verb, args)
        if verb in {"guild-charter-sign", "guild-charter-decline"}:
            guid = _choose(self.offers, args[0] if args else None)
            if guid is None:
                return {"status": "no_offer"}
            return self._respond(world, pack, guid, signing=verb == "guild-charter-sign")
        start = {"guild-charter": 0, "guild-charter-rename": 1, "guild-charter-offer": 1, "guild-charter-turn-in": 2}[verb]
        available = _carried(world)
        if len(available) > 1 and len(args) == start:
            return {"status": "choose_charter", "charter_guids": [str(guid) for guid in available]}
        guid = _choose(available, args[start] if len(args) > start else None)
        if guid is None:
            return {"status": "no_carried_charter"}
        include_signatures = verb in {"guild-charter", "guild-charter-turn-in"}
        details = self._query(world, pack, guid, signatures=include_signatures)
        if details is None or details["owner_guid"] != str(world.char_guid):
            return {"status": "charter_unconfirmed", "charter_guid": str(guid)}
        if include_signatures and "signatures" not in details:
            return {"status": "signatures_unconfirmed", "charter": details}
        if verb == "guild-charter":
            names = _named(world, details["signatures"])
            signers = [{"guid": guid, "name": names.get(guid)} for guid in details["signatures"]]
            remaining = max(0, details["required_signatures"] - len(signers))
            return {"status": "confirmed", "charter": dict(details, signers=signers,
                                                          signature_count=len(signers), remaining_signatures=remaining)}
        if verb == "guild-charter-rename":
            return self._rename(world, writer, pack, guid, args[0], details["guild_name"])
        if verb == "guild-charter-offer":
            return self._offer(world, writer, guid, args[0])
        return self._turn_in(world, pack, fields, npc_field, verb, args, guid, details)

    def execute(self, world, writer, pack, fields, npc_field, verb, line):
        args = shlex.split(line)[1:]
        size = len(args)
        valid = {
            "guild-charter-quote": size == 1,
            "guild-charter-buy": size in (3, 4) and args[2] == "confirm=1" and args[3:] in ([], ["replace=1"]),
            "guild-charter": size <= 1,
            "guild-charter-rename": 1 <= size <= 2,
            "guild-charter-offer": 1 <= size <= 2,
            "guild-charter-offers": not args,
            "guild-charter-sign": size <= 1,
            "guild-charter-decline": size <= 1,
            "guild-charter-turn-in": size in (2, 3) and args[1] == "confirm=1",
        }
        if not valid[verb]:
            raise ValueError(f"usage: {verb} {USAGE[verb]}".rstrip())
        result = self._execute(world, writer, pack, fields, npc_field, verb, args)
        emit_data(world, "guild_charter_result", dict(result, command=verb))
