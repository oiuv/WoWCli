import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli, command_help
from wowcli.gameplay import inventory, loot


PAPER, ITEM, OWNER = 0x4000000000000001, 0x4000000000000002, 0x0700000000000003
PAPER_ROW = (255, 25, PAPER, 5042, 2)
ITEM_ROW = (19, 3, ITEM, 25, 1)


class GiftTests(unittest.TestCase):
    def setUp(self):
        self.rows = [PAPER_ROW, ITEM_ROW]
        self.item = cli.TrackedObject(ITEM, 1)
        self.item.fields[cli.UF_ENTRY] = ITEM_ROW[3]
        self.world = SimpleNamespace(
            char_guid=OWNER, inventory_failure=None, send_packet=Mock(), emit=Mock(),
            play=SimpleNamespace(objs={ITEM: self.item}, inventory=lambda: list(self.rows),
                                 _wait=Mock(side_effect=lambda check, _: check())),
            item_templates=SimpleNamespace(fetch=Mock(), records={
                5042: SimpleNamespace(flags=0x200),
                25: SimpleNamespace(inventory_type=13, stack_size=1, max_count=0),
            }),
            loot_state=loot.LootSession(),
        )

    def dispatch(self, line=None, event="wrap_gift"):
        cli.run_verb(self.world, None, line or f"wrap-gift {PAPER} {ITEM}", strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def wrapped(self):
        self.item.fields[cli.UF_ENTRY] = 5043
        self.item.fields.update({
            cli.UF_ITEM_DYNAMIC_FLAGS: inventory.WRAPPED,
            cli.UF_ITEM_GIFT_CREATOR: OWNER & 0xFFFFFFFF, cli.UF_ITEM_GIFT_CREATOR + 1: OWNER >> 32,
        })
        self.rows[1] = (*ITEM_ROW[:3], 5043, 1)

    def test_confirms_after_gift_and_paper_updates_and_then_unwraps(self):
        def update(check, timeout):
            self.assertEqual(timeout, 2)
            self.assertFalse(check())
            self.wrapped()
            self.assertFalse(check())
            self.rows[0] = (*PAPER_ROW[:4], 1)
            return check()

        self.world.play._wait.side_effect = update
        result = self.dispatch(f"wrap-gift {PAPER:#x} {ITEM} timeout=2")
        self.world.send_packet.assert_called_once_with(0x02DF, bytes((0x80, 25, 255, 3, 19)))
        self.assertEqual((result["status"], result["item_guid"], result["wrapped_item_id"]),
                         ("wrapped", str(ITEM), 5043))
        self.assertEqual((result["paper_count_before"], result["paper_count_after"]), (2, 1))

        def unwrap(_opcode, _data):
            self.item.fields.clear()
            self.item.fields[cli.UF_ENTRY] = 25
            self.rows[1] = ITEM_ROW

        self.world.play._wait.side_effect = lambda check, _: check()
        self.world.send_packet.side_effect = unwrap
        result = self.dispatch("open-item 19 3", "open_item")
        self.assertEqual((result["status"], result["unwrapped_item_id"]), ("unwrapped", 25))

    def test_partial_update_is_reported_without_confirming(self):
        self.world.send_packet.side_effect = lambda *_: self.wrapped()
        result = self.dispatch()
        self.assertEqual((result["status"], result["wrapped_item_id"], result["paper_count_after"]),
                         ("unconfirmed", 5043, 2))

    def test_wrap_error_can_identify_the_paper_or_item(self):
        for guid in (PAPER, ITEM):
            with self.subTest(guid=guid):
                def reject(*_):
                    self.world.inventory_failure = (46, (guid, 0))

                self.world.send_packet.side_effect = reject
                result = self.dispatch()
                self.assertEqual((result["status"], result["inventory_reason"]),
                                 ("rejected", "cannot_wrap_bound"))

    def test_rechecks_bag_positions_after_fetching_templates(self):
        self.world.item_templates.fetch.side_effect = lambda *_: self.rows.remove(ITEM_ROW)
        with self.assertRaisesRegex(ValueError, "slots changed"):
            self.dispatch()
        self.world.send_packet.assert_not_called()

    def test_rejects_duplicate_guid_or_already_wrapped_item(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            self.dispatch(f"wrap-gift {ITEM} {ITEM}")
        self.wrapped()
        self.world.item_templates.records[5043] = self.world.item_templates.records[25]
        with self.assertRaisesRegex(ValueError, "already wrapped"):
            self.dispatch()
        self.world.send_packet.assert_not_called()
        self.assertEqual(command_help.lookup(["wrap-gift"])["guides"], ["docs/items/loot.md"])
