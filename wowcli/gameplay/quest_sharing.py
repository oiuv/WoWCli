"""Explicit shares and party quest invitations for build 18414."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


DETAILS, PUSH_RESULT = 0x134C, 0x074D
SEND_PUSH_RESULT = 0x1370
PARTY_INVITE, CONFIRM_ACCEPT = 0x13C7, 0x124B
COMMANDS = {"quest-share", "quest-share-state", "quest-share-accept", "quest-share-decline"}
SHARABLE = 0x08
ACCEPTED, DECLINED = 2, 3
RESULTS = {
    0: "sharing", 1: "ineligible", ACCEPTED: "accepted", DECLINED: "declined",
    4: "busy", 5: "log_full", 6: "already_has_quest", 7: "already_completed",
    8: "cannot_share_today", 9: "expired", 10: "not_in_party", 11: "ineligible_today",
}


def decode_invitation(reader):
    # The quest ID is word 22 of the 71-word details header.
    reader.skip(22 * 4)
    quest = reader.read_u32()
    reader.skip(48 * 4)
    sender, giver = PacketGuid(), PacketGuid()
    sender.masks(reader, (7,))
    giver.masks(reader, (1,))
    turnin_name = reader.read_bits(8)
    giver.masks(reader, (2,))
    giver_text = reader.read_bits(10)
    from_area = reader.read_bit()
    sender.masks(reader, (2,))
    title_length, emotes = reader.read_bits(9), reader.read_bits(21)
    sender.masks(reader, (0,))
    giver.masks(reader, (6, 5))
    giver_name = reader.read_bits(8)
    giver.masks(reader, (3,))
    sender.masks(reader, (1,))
    giver.masks(reader, (0,))
    reader.read_bit()  # startQuestCheat
    giver.masks(reader, (4,))
    sender.masks(reader, (3, 5, 4))
    turnin_text = reader.read_bits(10)
    auto_launched = reader.read_bit()
    sender.masks(reader, (6,))
    giver.masks(reader, (7,))
    if not any(sender.parts) or from_area or not auto_launched:
        return None
    description, learned = reader.read_bits(12), reader.read_bits(22)
    objectives, log_text = reader.read_bits(20), reader.read_bits(12)

    sender.seqs(reader, (0,))
    reader.skip(giver_name + turnin_text)
    title = reader.read_string(title_length).decode("utf-8", errors="replace")
    giver.seqs(reader, (6,))
    reader.skip(log_text)
    sender.seqs(reader, (2,))
    reader.skip(giver_text + 13 * objectives + turnin_name + description)
    sender.seqs(reader, (5, 7))
    giver.seqs(reader, (7, 3, 0))
    reader.skip(8 * emotes)
    sender.seqs(reader, (4, 3))
    giver.seqs(reader, (5, 1, 2))
    sender.seqs(reader, (1, 6))
    giver.seqs(reader, (4,))
    if learned or reader.remaining():
        raise ValueError("invalid shared quest details length")
    return {"quest": quest, "title": title, "sender_guid": str(sender.value()), "giver_guid": str(giver.value())}


def decode_party_invitation(reader):
    """Read the compact party acceptance prompt sent when another member takes a quest."""
    sender = PacketGuid()
    sender.masks(reader, (0, 3))
    no_title = reader.read_bit()
    sender.masks(reader, (2, 5, 6, 4, 1))
    size = 0 if no_title else reader.read_bits(10)
    sender.masks(reader, (7,))
    sender.seqs(reader, (6,))
    title = reader.read_string(size).decode("utf8")
    sender.seqs(reader, (0, 5, 3, 1, 4, 2, 7))
    quest = reader.read_u32()
    if not sender.value() or not quest or reader.remaining():
        raise ValueError("invalid party quest invitation")
    return {"quest": quest, "title": title, "sender_guid": str(sender.value()), "giver_guid": None}


def decode_result(reader):
    member = PacketGuid()
    member.masks(reader, (3, 0, 1, 4, 7, 5, 6, 2))
    member.seqs(reader, (4,))
    code = reader.read_u8()
    member.seqs(reader, (1, 5, 3, 7, 6, 2, 0))
    if reader.remaining():
        raise ValueError("invalid quest share response length")
    return {"member_guid": str(member.value()), "code": code, "status": RESULTS.get(code, "unknown")}


def _quest_id(value):
    quest = int(value)
    if not 0 < quest <= 0xFFFFFFFF:
        raise ValueError("quest ID is out of range")
    return quest


def _member_name(world, guid):
    group = world.party.group
    return next((row["name"] for row in group["members"] if row["guid"] == guid), None) if group else None


def _send_response(world, invite, code):
    world.play._guid_packet(SEND_PUSH_RESULT, int(invite["sender_guid"]), (5, 3, 0, 6, 1, 2, 7, 4),
                            (1, 2, 0, 5, 6, 4, 7, 3), struct.pack("<IB", invite["quest"], code))


class QuestSharing:
    def __init__(self):
        self.invitation = None
        self.responses = {}

    def receive_details(self, world, reader):
        invite = decode_invitation(reader)
        # An explicit party share uses the receiving player's GUID as the nominal giver.
        if not invite or invite["giver_guid"] != str(world.char_guid):
            return False
        self._offer(world, invite, "manual")
        return True

    def receive_party(self, world, reader):
        self.invitation = None
        self._offer(world, decode_party_invitation(reader), "party_accept")

    def _offer(self, world, invite, source):
        invite["source"] = source
        invite["sender"] = _member_name(world, invite["sender_guid"])
        self.invitation = invite
        emit_data(world, "quest_share_invitation", invite)

    def receive_result(self, world, reader):
        result = decode_result(reader)
        member = result["member_guid"]
        result["member"] = _member_name(world, member)
        self.responses[member] = result
        emit_data(world, "quest_share_result", result)

    def share(self, world, quest):
        if quest not in world.play.quest_log():
            raise ValueError("the quest must be in your active journal")
        if world.party.group is None:
            raise ValueError("join a group before sharing quests")
        definition = world.quest_discovery.quest(world, quest)
        if not definition or not definition.get("found"):
            raise ValueError("quest details are unavailable")
        if not definition["flags"] & SHARABLE:
            raise ValueError("the quest does not support sharing")
        world.quest_share(quest)
        emit_data(world, "quest_share_request", {"quest": quest, "status": "sent"})

    def respond(self, world, quest, accept):
        invite = self.invitation
        if invite is None:
            raise ValueError("there is no pending shared quest")
        if quest is not None and quest != invite["quest"]:
            raise ValueError("the pending invitation is for a different quest")
        quest = invite["quest"]
        player = world.play
        if quest in player.quest_log():
            _send_response(world, invite, ACCEPTED)
            status = "already_in_log"
        elif not accept:
            _send_response(world, invite, DECLINED)
            status = "decline_sent"
        else:
            if invite.get("source") == "party_accept":
                if _member_name(world, invite["sender_guid"]) is None:
                    self.invitation = None
                    raise ValueError("the inviting player is no longer in the group")
                world.send_packet(CONFIRM_ACCEPT, struct.pack("<I", quest))
            else:
                world.quest_accept(quest, int(invite["sender_guid"]))
            added = player._wait(lambda: quest in player.quest_log(), 8.0)
            status = "accepted" if added else "unconfirmed"
        if self.invitation is invite:
            self.invitation = None
        emit_data(world, "quest_share_response", {"quest": quest, "sender_guid": invite["sender_guid"],
                                                  "status": status})

    def execute(self, world, command, args):
        if command == "quest-share-state":
            if args:
                raise ValueError("usage: quest-share-state")
            emit_data(world, "quest_share_state", {"invitation": self.invitation,
                                                  "responses": list(self.responses.values())})
        elif command == "quest-share":
            if len(args) != 1:
                raise ValueError("usage: quest-share QUEST_ID")
            self.share(world, _quest_id(args[0]))
        else:
            if len(args) > 1:
                raise ValueError(f"usage: {command} [QUEST_ID]")
            self.respond(world, _quest_id(args[0]) if args else None, command == "quest-share-accept")
