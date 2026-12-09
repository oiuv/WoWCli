"""Preview and apply the normal 18414 equipment upgrade service."""

import struct

from wowcli.gameplay import equipment
from wowcli.session import emit_data


REQUEST = 0x1042
RESULT = 0x0222
NPC_FLAG2 = 0x00000001
UPGRADE_MODIFIER = 2
COMMANDS = {"upgrade-options", "upgrade-item"}
_GUID_MASKS = (
    (0, 5), (1, 6), (0, 6), (0, 0), (0, 1), (1, 4), (1, 1), (1, 7),
    (0, 7), (0, 2), (0, 3), (1, 0), (1, 2), (1, 5), (0, 4), (1, 3),
)
_GUID_BYTES = (
    (0, 7), (1, 6), (0, 6), (1, 3), (1, 2), (0, 5), (1, 1), (0, 1),
    (1, 0), (0, 2), (0, 0), (1, 4), (1, 5), (0, 3), (1, 7), (0, 4),
)


def encode_request(writer_type, npc_guid, target, upgrade_id):
    guids = target.guid.to_bytes(8, "little"), npc_guid.to_bytes(8, "little")
    bits = writer_type()
    for guid, index in _GUID_MASKS:
        bits.bit(guids[guid][index])
    return (struct.pack("<III", target.slot, target.bag, upgrade_id) + bits.flush()
            + bytes(guids[guid][index] ^ 1 for guid, index in _GUID_BYTES if guids[guid][index]))


def ranked_route(rules, root):
    if root not in rules:
        return {}
    path = rules[root].path
    ranks = {root: 0}
    while True:
        upcoming = {id_: ranks[row.previous] + 1 for id_, row in rules.items()
                    if row.path == path and row.previous in ranks and id_ not in ranks}
        if not upcoming:
            return ranks
        ranks.update(upcoming)


def wallet_balance(wallet, currency_id):
    balance, sequence = wallet.observation(currency_id)
    if balance is None and wallet.received:
        balance = 0
    return balance, sequence


def fee(world, rule):
    if not rule.raw_cost:
        return {"currency_id": None, "currency": None, "amount": 0, "raw_amount": 0,
                "balance": None, "affordable": True}
    currency = world.client_catalog.lookup("currency", rule.currency_id)
    if not currency:
        raise ValueError(f"missing 18414 data for upgrade currency {rule.currency_id}")
    amount, remainder = divmod(rule.raw_cost, currency["precision"])
    if remainder:
        raise ValueError(f"upgrade fee for currency {rule.currency_id} has fractional display points")
    balance, _ = wallet_balance(world.currency_wallet, rule.currency_id)
    return {"currency_id": rule.currency_id, "currency": currency["name"], "amount": amount,
            "raw_amount": rule.raw_cost, "balance": balance,
            "affordable": balance >= amount if balance is not None else None}


class ItemUpgrades:
    def __init__(self):
        self.result = None

    def receive(self, reader):
        if reader.remaining() != 1:
            raise ValueError("expected a one-byte item upgrade result")
        self.result = bool(reader.read_bit())

    def options(self, world, writer, target):
        item = target.obj
        world.item_templates.fetch(world, writer, [(target.guid, item.entry)])
        template = world.item_templates.records[item.entry]
        catalog = world.client_catalog
        rules = catalog.item_upgrade_rules
        current = item.item_modifier(UPGRADE_MODIFIER)
        root = catalog.item_upgrade_roots.get(item.entry)
        ranks = ranked_route(rules, root)

        data = {"item": {"entry": item.entry, "guid": str(target.guid), "name": template.name or None},
                "base_item_level": template.item_level, "current_upgrade_id": current,
                "current_item_level": template.item_level + rules[current].bonus if current in rules else
                                      (template.item_level if current == 0 else None),
                "rank": ranks.get(current), "max_rank": max(ranks.values()) if ranks else None, "options": []}
        if root is None or len(ranks) == 1:
            return dict(data, status="not_upgradeable")
        if current not in ranks:
            return dict(data, status="route_unavailable")
        for id_, row in rules.items():
            if id_ not in ranks or row.previous != current:
                continue
            data["options"].append({"upgrade_id": id_, "rank": ranks[id_],
                                    "item_level": template.item_level + row.bonus,
                                    "cost": fee(world, row)})
        return dict(data, status="available" if data["options"] else "maximum_upgrade")

    def apply(self, world, writer, target, npc, state, option):
        upgrade_id = option["upgrade_id"]
        cost = option["cost"]
        details = {"item_guid": str(target.guid), "npc_entry": npc.entry,
                   "previous_upgrade_id": state["current_upgrade_id"], "requested_upgrade_id": upgrade_id,
                   "previous_item_level": state["current_item_level"], "cost": cost}
        if target.obj.item_modifier(UPGRADE_MODIFIER) != state["current_upgrade_id"]:
            raise ValueError("the item's upgrade changed; inspect its current options")
        amount, currency_id = cost["amount"], cost["currency_id"]
        if amount:
            before, sequence = wallet_balance(world.currency_wallet, currency_id)
            if before is None:
                return dict(details, status="balance_unavailable")
            if before < amount:
                return dict(details, status="insufficient_currency", balance=before)

        self.result = None
        world.send_packet(REQUEST, encode_request(writer, npc.guid, target, upgrade_id))

        def confirmed():
            item = world.play.objs.get(target.guid)
            if self.result is not True or item is None or item.item_modifier(UPGRADE_MODIFIER) != upgrade_id:
                return False
            if not amount:
                return True
            after, latest_sequence = wallet_balance(world.currency_wallet, currency_id)
            return latest_sequence > sequence and after is not None and before - after == amount

        world.play._wait(lambda: self.result is False or confirmed(), 5.0)
        if confirmed():
            return dict(details, status="upgraded", upgrade_id=upgrade_id, item_level=option["item_level"],
                        rank=option["rank"], balance=wallet_balance(world.currency_wallet, currency_id)[0] if amount else None)
        return dict(details, status="rejected" if self.result is False else "unconfirmed")

    def execute(self, world, writer, inventory_field, npc_flags, command, args):
        if world.play.me() is None:
            raise ValueError("the player must be in the world")
        if command == "upgrade-options":
            if len(args) != 1:
                raise ValueError("usage: upgrade-options ITEM_GUID|EQUIPMENT_SLOT")
            target = equipment.owned_item(world.play, inventory_field, args[0])
            emit_data(world, "upgrade_options", self.options(world, writer, target))
            return
        if len(args) not in (2, 3) or (len(args) == 3 and not args[2].startswith("upgrade=")):
            raise ValueError("usage: upgrade-item NPC_ENTRY ITEM_GUID|EQUIPMENT_SLOT [upgrade=UPGRADE_ID]")
        npc_entry = int(args[0])
        requested = int(args[2][8:]) if len(args) == 3 else None
        if not 0 < npc_entry <= 0xFFFFFFFF or (requested is not None and not 0 < requested <= 0xFFFFFFFF):
            raise ValueError("NPC entry and upgrade ID must be positive")
        if world.play.is_dead():
            raise ValueError("the player must be alive to use the upgrade service")

        target = equipment.owned_item(world.play, inventory_field, args[1])
        state = self.options(world, writer, target)
        choices = [row for row in state["options"] if requested is None or row["upgrade_id"] == requested]
        if not choices:
            raise ValueError("no matching next upgrade; use upgrade-options to see the item's route")
        if len(choices) != 1:
            raise ValueError("choose the next upgrade with upgrade=UPGRADE_ID")
        npc = world.play.goto_object(command, args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                     pred=lambda obj: bool(obj.u32(npc_flags + 1) & NPC_FLAG2))
        target = equipment.owned_item(world.play, inventory_field, str(target.guid))
        emit_data(world, "upgrade_result", self.apply(world, writer, target, npc, state, choices[0]))
