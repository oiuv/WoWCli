"""Read an actual quest-giver dialog from build 18414, including party shares."""

import time

from wowcli.gameplay import npc_approach, quest_acceptance
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


DETAILS = 0x134C


def _signed(value):
    return value if value < 0x80000000 else value - 0x100000000


def _rewards(fields):
    # SendQuestGiverQuestDetails uses a different layout from the turn-in offer.
    def items(ids, counts, displays):
        return [{"entry": fields[i], "count": fields[c], "display_id": fields[d]}
                for i, c, d in zip(ids, counts, displays) if fields[i]]

    return {
        "choices": items((17, 51, 2, 61, 65, 52), (67, 28, 12, 18, 25, 26), (24, 69, 29, 20, 1, 14)),
        "items": items((21, 50, 56, 45), (15, 13, 58, 0), (64, 68, 49, 16)),
        "currencies": [{"id": fields[i], "count": fields[i - 1]} for i in (4, 6, 8, 10) if fields[i]],
        # The third field in each triple repeats the faction ID on this realm.
        "reputations": [{"faction_id": fields[i], "override": _signed(fields[i + 1])}
                        for i in range(30, 45, 3) if fields[i]],
        "xp": fields[47], "money": _signed(fields[57]), "spell_id": fields[53] or None,
        "title_id": fields[55] or None, "skill_id": fields[46] or None, "skill_points": fields[63],
        "package_id": fields[66] or None,
    }


def decode(reader):
    if reader.remaining() < 71 * 4:
        raise ValueError("short quest details header")
    fields = [reader.read_u32() for _ in range(71)]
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
    reader.read_bit()  # Reserved.
    giver.masks(reader, (4,))
    sender.masks(reader, (3, 5, 4))
    turnin_text = reader.read_bits(10)
    auto_launched = reader.read_bit()
    sender.masks(reader, (6,))
    giver.masks(reader, (7,))
    description, learned = reader.read_bits(12), reader.read_bits(22)
    objectives, log_text = reader.read_bits(20), reader.read_bits(12)
    strings = giver_name + giver_text + turnin_name + turnin_text + title_length + description + log_text
    guid_bytes = sum(sender.parts) + sum(giver.parts)
    if learned or reader.remaining() != guid_bytes + strings + 13 * objectives + 8 * emotes:
        raise ValueError("invalid quest details length")

    def text(length):
        return reader.read_string(length).decode("utf-8", errors="replace")

    sender.seqs(reader, (0,))
    first_name, last_text, title = text(giver_name), text(turnin_text), text(title_length)
    giver.seqs(reader, (6,))
    summary = text(log_text)
    sender.seqs(reader, (2,))
    first_text = text(giver_text)
    rows = [{"type": reader.read_u8(), "id": reader.read_u32(), "amount": reader.read_i32(),
             "object": reader.read_u32()} for _ in range(objectives)]
    last_name, story = text(turnin_name), text(description)
    sender.seqs(reader, (5, 7))
    giver.seqs(reader, (7, 3, 0))
    gestures = []
    for _ in range(emotes):
        delay, animation = reader.read_u32(), reader.read_u32()
        if animation:
            gestures.append({"delay_ms": delay, "emote_id": animation})
    sender.seqs(reader, (4, 3))
    giver.seqs(reader, (5, 1, 2))
    sender.seqs(reader, (1, 6))
    giver.seqs(reader, (4,))
    return {
        "quest": fields[22], "title": title, "summary": summary, "description": story,
        "giver_guid": str(giver.value()), "sender_guid": str(sender.value()) if sender.value() else None,
        "from_area_trigger": bool(from_area), "auto_launched": bool(auto_launched),
        "suggested_players": fields[23], "flags": fields[54], "flags_ex": fields[59],
        "giver_portrait": {"id": fields[19], "name": first_name, "text": first_text},
        "turnin_portrait": {"id": fields[70], "name": last_name, "text": last_text},
        "objectives": rows, "rewards": _rewards(fields), "emotes": gestures,
    }


def receive(player, reader):
    details = decode(reader)
    world = player.w
    if world.quest_sharing.receive_details(world, details):
        return
    player.quest_window_t = time.time()
    player.quest_window_guid = details["giver_guid"]
    player.quest_details = details
    emit_data(world, "quest_details", details)


def execute(world, args):
    player = world.play
    if player.is_dead():
        raise ValueError("the player must be alive")
    with npc_approach.dialogue_source(world, "quest-dialog", args, with_quest=True) as (giver, requested, go, quest):
        before = player.quest_status(quest)
        player.quest_details = player.quest_invalid = player.request_items = None

        def matches(record):
            return quest_acceptance.matches(record, giver.guid, quest)

        def answered():
            return matches(player.quest_details) or matches(player.request_items) or player.quest_invalid is not None

        if not go:
            player.face(giver.position())
        player.questgiver_query(giver.guid, quest)
        player._wait(answered, 5.0)
        # Some quests are automatically added by the realm during the query.
        world.pump(0.25)
        after = player.quest_status(quest)
        result = {"quest": quest, "entry": giver.entry, "giver_guid": str(giver.guid),
                  "requested_guid": requested, "previous_status": before, "quest_status": after,
                  "added_to_log": before not in quest_acceptance.IN_LOG and after in quest_acceptance.IN_LOG}
        if matches(player.quest_details):
            result.update(status="details", details=player.quest_details)
        elif matches(player.request_items):
            result.update(status="request_items", requirements=player.request_items)
        elif player.quest_invalid is not None:
            result.update(quest_acceptance.rejection(player.quest_invalid[1]))
        else:
            result["status"] = "unconfirmed"
        emit_data(world, "quest_dialog", result)
