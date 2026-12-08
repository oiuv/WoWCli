import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, run_verb
from wowcli.gameplay import mail_send


class MailSendTests(unittest.TestCase):
    def test_packet_lengths_are_utf8_bytes_and_item_and_mailbox_have_distinct_masks(self):
        payload = mail_send.send_packet(BitWriter, 0x0800000000000001, "艾琳".encode(),
                                        "回信".encode(), b"body", 0, 3, [0x4000000000000031])
        self.assertEqual(payload[:24], bytes.fromhex("00000000 00000000 0300000000000000 0000000000000000"))
        self.assertEqual(payload[24:], bytes.fromhex(
            "80 08 03 41 48 03 00 00 30 41 62 6f 64 79 00 e5 9b 9e e4 bf a1 09 e8 89 be e7 90 b3"
        ))

    def test_command_requires_receipt_inventory_removal_and_postage(self):
        bag = [(255, 27, 81, 159, 3)]
        balance = 100
        player = SimpleNamespace(inventory=lambda: bag, me=lambda: SimpleNamespace(u64=lambda _: balance))
        world = SimpleNamespace(play=player, emit=Mock(), client_catalog=SimpleNamespace(lookup=lambda *_: None))
        box = SimpleNamespace(guid=27)

        def wait_for_updates(predicate, _timeout):
            nonlocal balance
            self.assertFalse(predicate())
            balance -= 30
            self.assertFalse(predicate())
            bag.clear()
            self.assertTrue(predicate())
            return True

        player._wait = wait_for_updates
        with patch("wowcli.gameplay.mail.open_box", return_value=box), \
             patch("wowcli.gameplay.mail.request_result", return_value={"error_code": 0}) as send:
            run_verb(world, None, 'mail-send 197134 艾琳晨辉 "泉水 = 三瓶" body="带给你 三瓶" items=255:27 cod=3')
        opcode, packet = send.call_args.args[1:3]
        self.assertEqual(opcode, mail_send.SEND)
        self.assertIn("带给你 三瓶".encode(), packet)
        self.assertIn("泉水 = 三瓶".encode(), packet)
        event = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((event["status"], event["spent_copper"], event["cod_copper"]), ("sent", 30, 3))
        self.assertEqual(event["attachments"][0]["count"], 3)
        self.assertNotIn("body", event)

    def test_cod_without_attachment_is_rejected_before_movement(self):
        with self.assertRaisesRegex(ValueError, "requires an attachment"):
            run_verb(None, None, 'mail-send 197134 艾琳晨辉 "泉水" cod=3')

    def test_cod_cannot_exceed_supported_price(self):
        with self.assertRaisesRegex(ValueError, "cod must be between"):
            run_verb(None, None, 'mail-send 197134 Recipient "Water" items=255:27 cod=2147483648')
