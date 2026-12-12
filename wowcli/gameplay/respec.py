"""Class trainer quotes and confirmed resets for build 18414."""

from dataclasses import dataclass
import math

from wowcli.gameplay import talent_changes
from wowcli.gameplay.talents import TalentLayout
from wowcli.packet import PacketGuid


CONFIRM_RESET = 0x0275
KINDS = ("talents", "specialization")


def decode_quote(reader):
    guid = PacketGuid()
    guid.masks(reader, (5, 7, 3, 2, 1, 0, 4, 6))
    guid.seqs(reader, (1, 0))
    kind = reader.read_u8()
    guid.seqs(reader, (7, 3, 2, 5, 6, 4))
    cost = reader.read_u32()
    if kind >= len(KINDS) or not guid.value() or reader.remaining():
        raise ValueError("invalid trainer reset quote")
    return guid.value(), KINDS[kind], cost


def parse_confirmation(args):
    if (len(args) != 2 or args[0] not in KINDS or not args[1].isdecimal()
            or int(args[1]) > 0xFFFFFFFF):
        raise ValueError("usage: respec-confirm talents|specialization COST_COPPER")
    return args[0], int(args[1])


@dataclass(frozen=True)
class Quote:
    guid: int
    kind: str
    cost: int
    layout: TalentLayout

    def describe(self):
        active = self.layout.active_group
        group = self.layout.groups[active]
        return {"trainer_guid": str(self.guid), "kind": self.kind, "cost_copper": self.cost,
                "group": active, "previous_specialization_id": group.specialization_id or None,
                "previous_talent_ids": list(group.talent_ids)}

    def confirm(self, world, packed, kind, cost):
        result = self.describe()
        play = world.play
        if (kind, cost) != (self.kind, self.cost):
            return dict(result, status="quote_mismatch")
        if play.talent_layout is not self.layout:
            return dict(result, status="talents_changed")
        trainer = play.objs.get(self.guid)
        pos = trainer.position() if trainer else None
        if pos is None or world.pos is None or math.dist(pos, world.pos) > 5:
            return dict(result, status="trainer_unavailable")
        if not talent_changes.available(world):
            return dict(result, status="character_unavailable")
        active = self.layout.active_group
        group = self.layout.groups[active]
        reset_talents = kind == "talents"
        if not (group.talent_ids if reset_talents else group.specialization_id):
            return dict(result, status="already_empty")
        money = play.money_copper()
        if money is None or money < cost:
            return dict(result, status="insufficient_funds")

        def observed():
            layout = play.talent_layout
            if layout is None or layout is self.layout or layout.active_group != active:
                return False
            current = layout.groups[active]
            return (current.specialization_id == (group.specialization_id if reset_talents else 0)
                    and set(current.talent_ids) == (set() if reset_talents else set(group.talent_ids))
                    and current.glyph_ids == group.glyph_ids)

        # The realm calculates the charge. Only the kind and trainer go on the wire.
        payload = bytes([KINDS.index(kind)]) + packed(self.guid, (7, 2, 6, 1, 4, 0, 3, 5),
                                                     (2, 4, 1, 3, 0, 5, 7, 6))
        world.send_packet(CONFIRM_RESET, payload)
        confirmed = play._wait(lambda: observed() and play.money_copper() == money - cost, 6.0)
        balance = play.money_copper()
        return dict(result, status="reset" if confirmed else "unconfirmed", layout_confirmed=observed(),
                    spent_copper=money - balance if balance is not None else None, balance_copper=balance)
