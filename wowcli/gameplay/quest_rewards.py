"""Quest turn-in windows and reward receipts for client build 18414."""

from wowcli.gameplay import inventory, item_info, npc_approach, professions, quest_acceptance
from wowcli.packet import PacketGuid
from wowcli.gameplay.story_journal import emit_story
from wowcli.session import ActionDeadlineExceeded, emit_data


OFFER, REQUEST_ITEMS, RECEIPT = 0x074F, 0x0277, 0x0346
REPLIES = {OFFER, REQUEST_ITEMS, RECEIPT}
COMMANDS = {"quest-offer", "quest-claim"}


def _text(reader, length):
    if length > reader.remaining():
        raise ValueError("truncated quest reward text")
    return reader.read_string(length).decode("utf-8", errors="replace")


def _finished(reader):
    if reader.remaining():
        raise ValueError("unexpected data at the end of a quest reward packet")


def _items(values, ids, counts):
    return [
        {"entry": values[item], "count": values[count]}
        for item, count in zip(ids, counts) if values[item]
    ]


def decode_offer(reader):
    fields = [reader.read_u32() for _ in range(72)]
    # The fixed header interleaves choice items, guaranteed items and rewards.
    choices = _items(fields, (37, 40, 55, 23, 58, 65), (61, 30, 67, 38, 39, 28))
    items = _items(fields, (70, 22, 60, 2), (19, 35, 0, 20))
    currencies = [{"id": fields[i], "count": fields[i + 1]} for i in (43, 45, 47, 49) if fields[i]]
    if len(choices) != fields[25] or len(items) != fields[56]:
        raise ValueError("quest reward counts differ from header")
    money = fields[64] if fields[64] < 0x80000000 else fields[64] - 0x100000000

    guid = PacketGuid()
    turnin_text_length, giver_name_length = reader.read_bits(10), reader.read_bits(8)
    guid.masks(reader, (6,))
    emotes = reader.read_bits(21)
    if emotes > 16:
        raise ValueError("invalid quest reward emote count")
    guid.masks(reader, (3, 7))
    title_length = reader.read_bits(9)
    guid.masks(reader, (4,))
    turnin_name_length, giver_text_length, reward_length = reader.read_bits(8), reader.read_bits(10), reader.read_bits(12)
    guid.masks(reader, (1, 2, 0, 5))
    next_quest = bool(reader.read_bit())
    _text(reader, giver_name_length)
    title = _text(reader, title_length)
    reader.skip(emotes * 8)
    guid.seqs(reader, (2,))
    reward_text = _text(reader, reward_length)
    _text(reader, turnin_text_length)
    _text(reader, turnin_name_length)
    guid.seqs(reader, (5, 1))
    _text(reader, giver_text_length)
    guid.seqs(reader, (0, 7, 6, 4, 3))
    _finished(reader)
    return {"quest": fields[1], "giver_guid": str(guid.value()), "giver_entry": fields[59],
            "title": title, "reward_text": reward_text, "choices": choices, "items": items,
            "currencies": currencies, "xp": fields[53], "money_copper": money,
            "spell": fields[69] or None, "package": fields[33] or None, "may_offer_next_quest": next_quest}


def decode_requirements(reader):
    fields = [reader.read_u32() for _ in range(9)]
    currency_count = reader.read_bits(21)
    close_on_cancel = bool(reader.read_bit())
    guid = PacketGuid()
    guid.masks(reader, (2, 5, 1))
    title_length, text_length = reader.read_bits(9), reader.read_bits(12)
    guid.masks(reader, (6, 0))
    item_count = reader.read_bits(20)
    guid.masks(reader, (4, 7, 3))
    if item_count + currency_count > 64:
        raise ValueError("invalid quest requirements count")
    guid.seqs(reader, (0, 2))
    title = _text(reader, title_length)
    currencies = [{"count": reader.read_u32(), "id": reader.read_u32()} for _ in range(currency_count)]
    items = [{"display_id": reader.read_u32(), "entry": reader.read_u32(), "count": reader.read_u32()}
             for _ in range(item_count)]
    guid.seqs(reader, (3, 1))
    details = _text(reader, text_length)
    guid.seqs(reader, (4, 5, 7, 6))
    _finished(reader)
    return {"quest": fields[8], "giver_guid": str(guid.value()), "giver_entry": fields[5],
            "title": title, "text": details, "can_complete": fields[3] == 0x5F,
            "required_copper": fields[4], "currencies": currencies, "items": items,
            "close_on_cancel": close_on_cancel}


def decode_receipt(reader):
    reader.read_bits(2)
    reader.read_u32()
    money = reader.read_i32()
    quest, skill, xp, points = (reader.read_u32() for _ in range(4))
    _finished(reader)
    return {"quest": quest, "reported_money_copper": money, "xp": xp, "skill": skill or None,
            "skill_points": points}


def _display(world, record):
    result = dict(record)
    for field in ("items", "choices"):
        if field in record:
            result[field] = [
                dict(row, name=inventory.describe_item(world, 0, row["entry"], row["count"])["name"])
                for row in record[field]
            ]
    return result


def receive(player, opcode, reader):
    if opcode == OFFER:
        record = decode_offer(reader)
        player.offer = record
        emit_data(player.w, "quest_reward_offer", _display(player.w, record))
        return record
    elif opcode == REQUEST_ITEMS:
        record = decode_requirements(reader)
        player.request_items = record
        emit_data(player.w, "quest_reward_requirements", _display(player.w, record))
        return record
    else:
        receipt = decode_receipt(reader)
        quest = receipt["quest"]
        player.quest_receipts[quest] = receipt
        player.quest_rewarded.add(quest)
        player.quest_completed_pkt.discard(quest)
        emit_data(player.w, "quest_reward_received", receipt)


def open_offer(world, giver, quest_id, is_go=False):
    player = world.play
    player.offer = player.request_items = player.quest_invalid = None
    if is_go:
        world.gameobject_use(giver.guid)
    else:
        player.face(giver.position())
        player.questgiver_hello(giver.guid)
    world.pump(0.5)

    def matches(record):
        return record and record["quest"] == quest_id and record["giver_guid"] == str(giver.guid)

    if not matches(player.offer):
        world.quest_complete(quest_id, giver.guid)
        player._wait(lambda: matches(player.offer) or matches(player.request_items) or player.quest_invalid is not None, 5.0)
    if matches(player.request_items) and not matches(player.offer):
        requirements = player.request_items
        if not requirements["can_complete"]:
            return {"status": "requirements_missing", **_display(world, requirements)}
        player.questgiver_request_reward(giver.guid, quest_id)
        player._wait(lambda: matches(player.offer) or player.quest_invalid is not None, 5.0)
    if matches(player.offer):
        return {"status": "offered", **_display(world, player.offer)}
    if player.quest_invalid:
        return {"quest": quest_id, "status": "rejected", "reason_code": player.quest_invalid[1]}
    return {"quest": quest_id, "status": "unconfirmed"}


def item_at(offer, index):
    choices = offer["choices"]
    if not choices and index == 0:
        return 0
    if not 0 <= index < len(choices):
        raise ValueError("reward index is outside the offered choices")
    return choices[index]["entry"]


def _equipment_requirements(world, template, appearance, skills, skills_field):
    requirements = item_info.requirements(world, template, skills_field)
    unmet = requirements["unmet"]
    unknown = []
    play = world.play
    if not play.player_level() or not play.char_class or not world.char_race:
        unknown.append("character_details")
    if template.required_faction and requirements["current_reputation_rank"] is None:
        unknown.append("reputation")
    if template.holiday_id:
        unknown.append("holiday")
    needed = None
    if appearance is None:
        unknown.append("item_class")
    else:
        needed = item_info.proficiency_skill(appearance)
        if needed and needed not in skills:
            if template.quality == 7 and appearance.item_class == 4:
                unknown.append("heirloom_proficiency")
            else:
                unmet.append("proficiency")
        if template.inventory_type == 22:
            unknown.append("off_hand_weapon")
    status = "blocked" if unmet else "unknown" if unknown else "requirements_met"
    return dict(requirements, status=status, unknown=unknown, proficiency_skill_id=needed or None)


def _compare_reward(world, writer, row, worn, skills, skills_field):
    templates = world.item_templates
    entry = row["entry"]
    template = templates.records.get(entry)
    if template is None:
        return dict(row, equipment={"status": "unknown", "unknown": ["item_template"]})
    row = dict(row, name=template.name, quality=template.quality, inventory_type=template.inventory_type)
    slots = item_info.SLOTS.get(template.inventory_type, ())
    if not slots:
        return dict(row, equipment={"status": "not_equipment"})

    appearance = templates.appearances.get(entry)
    fit = _equipment_requirements(world, template, appearance, skills, skills_field)
    try:
        comparison = item_info.compare_equipment(world, writer, worn, slots, template.item_level,
                                                 template.container_slots)
    except ValueError:
        fit.update(comparison_status="unavailable", comparison=[])
    else:
        for slot in comparison:
            if prior := slot["equipped"]:
                prior["base_stats"] = item_info.base_stats(templates.records[prior["entry"]])
        fit.update(comparison_status="compared", comparison=comparison)
    return dict(row, item_level=template.item_level, base_stats=item_info.base_stats(template), equipment=fit)


def compare_offer(world, writer, args, inventory_field, skills_field):
    if len(args) != 1 or not args[0].isascii() or not args[0].isdecimal():
        raise ValueError("usage: quest-reward-compare QUEST_ID")
    quest = int(args[0])
    play = world.play
    offer = play.offer
    if not offer or offer["quest"] != quest:
        raise ValueError("open the reward offer for this quest with quest-offer first")
    me = play.me()
    if me is None:
        raise ValueError("wait for the character")
    result = _display(world, offer)
    items = [(0, row["entry"]) for field in ("choices", "items") for row in offer[field]]
    world.item_templates.fetch(world, writer, items, appearance=True, allow_missing=True)
    skills = {row["skill_id"] for row in professions.skill_ranks(me, skills_field, effective=True) if row["rank"]}
    worn = inventory.equipment_slots(play, inventory_field)
    for field in ("choices", "items"):
        result[field] = [_compare_reward(world, writer, row, worn, skills, skills_field) for row in result[field]]
    for index, row in enumerate(result["choices"]):
        row["choice_index"] = index
    if play.offer is not offer:
        raise ValueError("the reward offer changed; open the reward offer for this quest again")
    emit_data(world, "quest_reward_compare", result)


def _claim_followup(player, offer, previous_details, previous_log):
    def fresh():
        details = getattr(player, "quest_details", None)
        if (details is not previous_details and quest_acceptance.matches(details, offer["giver_guid"])
                and details["quest"] != offer["quest"]):
            return details
        return None

    details = fresh()
    try:
        if details is None and offer.get("may_offer_next_quest"):
            player._wait(fresh, 0.75)
            details = fresh()
        if details and details["flags"] & quest_acceptance.QUEST_FLAGS_AUTO_ACCEPT:
            quest = details["quest"]
            if quest not in player.quest_log():
                player._wait(lambda: quest in player.quest_log(), 0.75)
    except ActionDeadlineExceeded:
        details = details or fresh()

    if details is None:
        return None
    quest = details["quest"]
    in_log = quest in player.quest_log()
    return {"quest": quest, "title": details["title"], "giver_guid": details["giver_guid"],
            "status": "accepted" if in_log else "offered", "quest_status": player.quest_status(quest),
            "added_to_log": in_log and quest not in previous_log}


def claim(world, quest, item, money_field):
    player = world.play
    offer = player.offer
    if not offer or offer["quest"] != quest:
        raise ValueError("open the reward offer for this quest first")
    choices = {row["entry"] for row in offer["choices"]}
    if item is None:
        if len(choices) > 1:
            raise ValueError("specify the item ID from the offered choices")
        item = next(iter(choices), 0)
    if item not in (choices or {0}):
        raise ValueError("the requested reward item is outside the offered choices")

    me = player.me()
    if me is None:
        raise ValueError("player state has not arrived yet")
    previous_log = set(player.quest_log())
    was_active = quest in previous_log
    previous_details = getattr(player, "quest_details", None)
    previous = player.quest_receipts.get(quest)
    shown_items = {row["entry"] for row in offer["items"]}
    if item:
        shown_items.add(item)
    counts = {entry: player.item_count(entry) for entry in shown_items}
    balance = me.u64(money_field)
    player.quest_reward_error = None
    player.quest_invalid = None
    world.quest_reward(quest, item, int(offer["giver_guid"]))

    def accepted():
        receipt = player.quest_receipts.get(quest)
        return receipt is not None and receipt is not previous and (not was_active or quest not in player.quest_log())

    def rejected():
        error = player.quest_reward_error
        if error and error[1] == quest:
            return inventory.failure_details(error[2])
        if player.quest_invalid is not None:
            return {"reason_code": player.quest_invalid[1]}
        return None

    player._wait(lambda: accepted() or rejected(), 8.0)
    error = rejected()
    receipt = player.quest_receipts.get(quest)
    fresh = receipt is not None and receipt is not previous
    result = {"quest": quest, "giver_guid": offer["giver_guid"], "reward_item": item or None,
              "receipt": receipt if fresh else None,
              "wallet_delta": me.u64(money_field) - balance,
              "item_deltas": [{"entry": entry, "count_delta": player.item_count(entry) - count}
                              for entry, count in sorted(counts.items())]}
    if accepted():
        if player.offer is offer:
            player.offer = None
        result["status"] = "rewarded"
    elif error:
        result.update(status="rejected", **error)
    else:
        if fresh and player.offer is offer:
            player.offer = None
        result["status"] = "unconfirmed"
    pending = player.offer
    result["offer_open"] = bool(pending and pending["quest"] == quest and pending["giver_guid"] == offer["giver_guid"])
    try:
        result["followup"] = (_claim_followup(player, offer, previous_details, previous_log)
                              if result["status"] == "rewarded" else None)
    finally:
        emit_story(world, "quest_claim", result)
    return result


def execute(world, command, args, money_field):
    if command == "quest-claim":
        if not 1 <= len(args) <= 2 or any("=" in arg for arg in args):
            raise ValueError("usage: quest-claim QUEST_ID [ITEM_ID]")
        quest, *items = (int(value) for value in args)
        claim(world, quest, items[0] if items else None, money_field)
        return
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    with npc_approach.dialogue_source(world, command, args, with_quest=True) as (giver, requested, is_go, quest):
        result = open_offer(world, giver, quest, is_go)
        emit_story(world, "quest_offer", dict(result, requested_guid=requested, giver_guid=str(giver.guid)))
