"""Battle pet training and collection healing with server confirmation."""

from wowcli.gameplay import item_use, services
from wowcli.gameplay.pets import journal
from wowcli.session import emit_data


COMMANDS = {"pet-training", "pet-train", "pet-heal", "pet-bandage", "pet-stable-heal"}
ENABLED_FLAG = 0x01000000
GOSSIP_FLAG = 0x01
TRAINING_SPELLS = {119467, 125610}
REVIVE = 125439
UNLOCK_SPELLS = {119467, 122026, REVIVE}
BANDAGE = 86143
HEAL_MENUS = {15753, 15949}


def _training_state(world, reader, player_flags):
    _, slots = journal.read(world, reader)
    player = world.play.me()
    enabled = bool(player and player.u32(player_flags) & ENABLED_FLAG)
    spells = sorted(world.play.known_spells & UNLOCK_SPELLS)
    unlocked = [row["slot"] for row in slots if row["unlocked"]]
    return {
        "trained": enabled and len(spells) == len(UNLOCK_SPELLS) and 1 in unlocked,
        "enabled": enabled, "known_spells": spells, "unlocked_slots": unlocked,
    }


def _npc(world, args, verb, npc_flags, flag):
    entry = int(args[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("NPC entry must be a positive ID")
    npc = world.play.goto_object(
        verb, args, entry, ("unit",), 3.5, 90.0, 15.0,
        pred=lambda obj: bool(obj.u32(npc_flags) & flag),
    )
    world.play.face(npc.position())
    return npc


def _train(world, reader, encode, player_flags, npc_flags, args):
    before = _training_state(world, reader, player_flags)
    if before["trained"]:
        return dict(before, status="already_trained")

    npc = _npc(world, args, "pet-train", npc_flags, services.TRAINER_FLAG)
    trainer = world.npc_services
    menu = trainer.open_trainer(world, encode, npc)
    offers = [row for row in menu["spells"] if row["spell_id"] in TRAINING_SPELLS]
    if not offers:
        return dict(before, status="not_offered", npc_entry=npc.entry)
    available = [row for row in offers if row["state"] == services.TRAINER_AVAILABLE]
    if not available:
        return dict(before, status="unavailable", npc_entry=npc.entry)
    offer = min(available, key=lambda row: row["cost_copper"])
    money = world.play.money_copper()
    details = {"npc_entry": npc.entry, "cost_copper": offer["cost_copper"]}
    if money < offer["cost_copper"]:
        return dict(before, **details, status="insufficient_money")

    purchase = trainer.learn(world, encode, npc, menu, offer["spell_id"])
    after = _training_state(world, reader, player_flags)
    status = "learned" if after["trained"] else purchase["status"]
    if not after["trained"] and status in ("learned", "already_known"):
        status = "unconfirmed"
    return dict(after, **details, status=status, purchase=purchase,
                spent_copper=money - world.play.money_copper())


def _heal_option(menu):
    matches = []
    for row in menu["options"]:
        text = row["text"].casefold()
        english = "battle pet" in text and ("heal" in text or "reviv" in text)
        chinese = (any(word in text for word in ("小宠物", "小寵物", "战斗宠物", "戰鬥寵物"))
                   and any(word in text for word in ("治疗", "治療", "治愈", "復活", "复活")))
        known = menu["menu"] in HEAL_MENUS and row["id"] == 0
        if not row["coded"] and (known or english or chinese):
            matches.append(row)
    return matches[0] if len(matches) == 1 else None


def _stable_heal(world, npc_flags, args):
    npc = _npc(world, args, "pet-stable-heal", npc_flags, GOSSIP_FLAG)
    world.gossip = None
    world.gossip_hello(npc.guid)
    if not world.play._wait(lambda: world.gossip and world.gossip["guid"] == npc.guid, 5.0):
        return {"status": "unconfirmed", "npc_entry": npc.entry}

    menu = world.gossip
    option = _heal_option(menu)
    if option is None:
        return {"status": "not_offered", "npc_entry": npc.entry, "menu_id": menu["menu"]}
    details = {"npc_entry": npc.entry, "menu_id": menu["menu"], "option_id": option["id"],
               "cost_copper": option["money"]}
    money = world.play.money_copper()
    if money < option["money"]:
        return dict(details, status="insufficient_money")

    world.gossip_select(option["id"], npc.guid, menu["menu"])
    world.pump(0.5)
    return dict(details, status="requested", spent_copper=money - world.play.money_copper())


def _bandage(world, guid):
    for bag, slot, item_guid, entry, _ in world.play.inventory():
        if entry == BANDAGE and (guid is None or guid == item_guid):
            return item_use.confirm(world, bag, slot, item_guid, entry, timeout=10)
    return {"status": "bandage_not_found", "item_id": BANDAGE}


def _revive(world):
    if REVIVE not in world.play.known_spells:
        return {"status": "not_trained", "spell_id": REVIVE}
    cooldown = world.play.combat.blocking_cooldown(world.char_guid, spell_id=REVIVE)
    if cooldown is not None:
        return {"status": "cooldown", "spell_id": REVIVE, "cooldown": cooldown}
    cast = world.casts.run(world, REVIVE, None, 10)
    world.pump(0.5)
    return cast


def _healing_result(injured, pets):
    changes = []
    for pet in pets:
        previous = injured.get(pet["pet_id"])
        if previous is None or pet["health"] <= previous:
            continue
        changes.append({"pet_id": str(pet["pet_id"]), "before": previous,
                        "health": pet["health"], "max_health": pet["max_health"]})
    full = sum(change["health"] >= change["max_health"] for change in changes)
    return {
        "injured_count": len(injured), "healed_count": full,
        "revived_count": sum(change["before"] == 0 for change in changes), "changes": changes,
    }


def _heal(world, reader, npc_flags, verb, args):
    method = {"pet-heal": "spell", "pet-bandage": "bandage", "pet-stable-heal": "npc"}[verb]
    guid = int(args[0], 0) if verb == "pet-bandage" and args else None
    pets, _ = journal.read(world, reader)
    injured = {pet["pet_id"]: pet["health"] for pet in pets if pet["health"] < pet["max_health"]}
    if not injured:
        return dict(_healing_result(injured, pets), method=method, status="already_healthy")

    if method == "spell":
        action = _revive(world)
    elif method == "bandage":
        action = _bandage(world, guid)
    else:
        action = _stable_heal(world, npc_flags, args)

    if action["status"] in {"cooldown", "not_trained", "bandage_not_found", "not_offered", "insufficient_money"}:
        return dict(_healing_result(injured, pets), method=method, status=action["status"], action=action)
    pets, _ = journal.read(world, reader)
    result = _healing_result(injured, pets)
    status = action["status"]
    if result["healed_count"] == len(injured):
        status = "healed"
    elif result["changes"]:
        status = "partial"
    elif status != "rejected":
        status = "unconfirmed"
    return dict(result, method=method, status=status, action=action)


def execute(world, reader, encode, player_flags, npc_flags, verb, args):
    if verb in {"pet-train", "pet-stable-heal"}:
        if len(args) != 1 or not 0 < int(args[0]) <= 0xFFFFFFFF:
            raise ValueError(f"usage: {verb} NPC_ENTRY")
    elif verb == "pet-bandage":
        if len(args) > 1 or (args and not 0 < int(args[0], 0) <= 0xFFFFFFFFFFFFFFFF):
            raise ValueError("usage: pet-bandage [ITEM_GUID]")
    elif args:
        raise ValueError(f"usage: {verb}")

    if verb == "pet-training":
        state = _training_state(world, reader, player_flags)
        emit_data(world, "pet_training", dict(state, status="ok"))
        return
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    if world.wild_battle.active:
        raise ValueError("finish the active pet battle first")
    if verb == "pet-train":
        emit_data(world, "pet_training", _train(world, reader, encode, player_flags, npc_flags, args))
    else:
        emit_data(world, "pet_heal_result", _heal(world, reader, npc_flags, verb, args))
