import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import mail


class MailTests(unittest.TestCase):
    def test_mail_service_address_distinguishes_creatures_and_objects(self):
        world = Mock()
        world.play.is_dead.return_value = False
        world.quest_discovery.game_object.return_value = {"type": 19}
        box = SimpleNamespace(guid=72, npc_flags=0x04000001, alive=lambda: True)
        world.play.goto_object.return_value = box
        with patch.object(mail, "_read", return_value={"messages": []}) as read:
            mail.execute(world, packed_guid, "mail-list", ["npc:73629"], {}, 1)
            world.quest_discovery.game_object.assert_not_called()
            self.assertEqual(world.play.goto_object.call_args.args[2:4], (73629, ("unit",)))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["mailbox_kind"], "npc")
            read.assert_called_once_with(world, packed_guid, box)
            box.npc_flags = 1
            with self.assertRaisesRegex(ValueError, "mailbox service"):
                mail.execute(world, packed_guid, "mail-list", ["npc:73629"], {}, 1)
            read.assert_called_once()
            mail.execute(world, packed_guid, "mail-list", ["73629"], {}, 1)
            world.quest_discovery.game_object.assert_called_once_with(world, 73629)
            self.assertEqual(world.play.goto_object.call_args.args[3], ("go",))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["mailbox_kind"], "go")

    def test_mailbox_confirmation_keeps_the_same_service(self):
        box = SimpleNamespace(entry=73629, kind="unit")
        for action in ("mail-delete", "mail-return", "mail-copy"):
            row = mail._preview({"mail_id": 7}, action, box)
            self.assertEqual(row["command"], f"{action} npc:73629 7 confirm=1")

    def test_npc_mailbox_keeps_message_and_attachment_ids_distinct(self):
        world = Mock()
        message = {"mail_id": 24, "attachments": [{"attachment_id": 38}], "cod_copper": 0}
        with patch.object(mail, "open_box") as opened, patch.object(mail, "_read", return_value={"messages": [message]}), \
                patch.object(mail, "_take", return_value={"status": "taken"}) as take:
            args = ["npc:73629", "24", "38"]
            mail.execute(world, packed_guid, "mail-take", args, {}, 0)
            opened.assert_called_once_with(world, "mail-take", args, 73629, npc=True)
            self.assertEqual(take.call_args.args[3:5], (message, message["attachments"][0]))
        for value in ("npc:", "npc:0", "npc:-1", "npc:4294967296", "unit:42"):
            with self.assertRaises(ValueError):
                mail.address(value)

    def test_unread_preview_and_arrival(self):
        bits = BitWriter()
        bits.bits(2, 20)
        bits.bits(0b0000000101, 10)  # Player sender bytes 0 and 7.
        bits.bits(0, 10)
        first = struct.pack("<IBBfIB", 0, 0, 11, -30.0, 41, 6)
        second = struct.pack("<IBfI", 7, 2, -2.0, 62)
        body = bits.flush() + first + second + struct.pack("<f", 0.0)
        result = mail.decode_unread(ByteReader(body))
        self.assertTrue(result["has_unread"])
        player, auction = result["preview"]
        self.assertEqual(player["sender_guid"], str((7 << 56) + 10))
        self.assertIsNone(player["sender_id"])
        self.assertEqual(auction["sender_id"], 7)
        self.assertIsNone(auction["sender_guid"])
        self.assertEqual(mail.decode_arrival(ByteReader(bytes(4))), {"delay_seconds": 0})
        empty = mail.decode_unread(ByteReader(bytes(3) + struct.pack("<f", -1.0)))
        self.assertFalse(empty["has_unread"])
        for bad in (bytes.fromhex("00 00 40"), body + b"X"):
            with self.assertRaises(ValueError):
                mail.decode_unread(ByteReader(bad))
        with self.assertRaises(ValueError):
            mail.decode_arrival(ByteReader(b""))

    def test_unread_request_discards_old_replies(self):
        replies = {0x089B: {"has_unread": True}}
        world = SimpleNamespace(send_packet=Mock(), npc_services=SimpleNamespace(replies=replies),
                                play=SimpleNamespace(_wait=lambda check, _: check()))
        self.assertEqual(mail.query_unread(world)["status"], "unconfirmed")
        world.send_packet.assert_called_once_with(0x077B)
        world.send_packet.side_effect = lambda *_: replies.update({0x089B: {"has_unread": False}})
        self.assertFalse(mail.query_unread(world)["has_unread"])

    def test_mark_read_requires_same_id_and_does_not_resend(self):
        box = SimpleNamespace(guid=0x0807060504030201)
        world = SimpleNamespace(send_packet=Mock())
        message = {"mail_id": 17, "read": False}
        with patch.object(mail, "_read") as fetch:
            fetch.return_value = {"messages": [{"mail_id": 18, "read": True}]}
            self.assertEqual(mail._mark_read(world, packed_guid, box, message)["status"], "unconfirmed")
            world.send_packet.assert_called_once_with(0x0241, bytes.fromhex("11000000 ef80 0309020706050400"))
            fetch.return_value = {"messages": [dict(message, read=True)]}
            self.assertEqual(mail._mark_read(world, packed_guid, box, message)["status"], "read")
            message["read"] = True
            self.assertEqual(mail._mark_read(world, packed_guid, box, message)["status"], "already_read")
            self.assertEqual(world.send_packet.call_count, 2)

    def test_copy_requires_both_realm_success_and_one_new_letter(self):
        old = [(255, 23, 15, mail.LETTER_ENTRY, 1)]
        world = SimpleNamespace(play=SimpleNamespace(inventory=lambda: old, _wait=lambda check, _: check()))
        box = SimpleNamespace(entry=41, guid=0x0807060504030201)
        message = {"mail_id": 27, "flags": 0, "subject": "test", "body": "hello", "template_id": 0}

        def copy(confirm=True, **overrides):
            return mail._copy_letter(world, packed_guid, box, dict(message, **overrides), confirm)

        with patch.object(mail, "request_result") as request:
            self.assertEqual(copy(False)["command"], "mail-copy 41 27 confirm=1")
            self.assertEqual(copy(body="")["status"], "no_text")
            self.assertEqual(copy(flags=5)["status"], "already_copied")
            request.assert_not_called()
            request.return_value = {"error_code": 0}
            self.assertEqual(copy()["status"], "unconfirmed")
            request.assert_called_once_with(world, 0x1270, bytes.fromhex("1b000000 ff0607040500090203"), 27, 5)

            def add(*_):
                old.append((255, 24, 19, mail.LETTER_ENTRY, 1))
                return {"error_code": 0}

            request.side_effect = add
            self.assertEqual(copy()["command"], "item-read 19")

    def test_empty_mailbox(self):
        result = mail.decode_list(ByteReader(bytes(7)))
        self.assertEqual(result, {"total": 0, "returned": 0, "messages": []})

    def test_auction_return_keeps_attachment_id_distinct_from_entry(self):
        header = BitWriter()
        header.bits(1, 18)
        header.bit(1)  # numeric sender, auction house
        header.bits(6, 8)
        header.bits(3, 13)
        header.bits(0, 2)
        header.bits(1, 17)
        header.bit(1)
        header.bits(0, 8)
        header.bit(0)  # item has no unlocked flag
        attachment = (
            struct.pack("<IIIIII", 60001, 8, 4, 1234, 2, 3)
            + bytes(8 * 12)
            + struct.pack("<iiIIBI", -9, -1, 10, 5, 0, 159)
        )
        message = (
            attachment + b"321" + struct.pack("<IIQ", 199, 0, 0) + b"159::5"
            + struct.pack("<IfQIIBI", 62, 29.5, 0, 8, 7, 2, 0)
        )
        packet = struct.pack("<I", 1) + header.flush() + message
        result = mail.decode_list(ByteReader(packet))
        record, = result["messages"]
        item, = record["attachments"]
        self.assertEqual((record["mail_id"], record["type"], record["sender_id"], record["subject"]),
                         (199, 2, 7, "159::5"))
        self.assertEqual((item["attachment_id"], item["entry"], item["count"], item["unlocked"]),
                         (60001, 159, 5, False))
        response = mail.decode_result(ByteReader(struct.pack("<6I", 199, 0, 0, 2, 60001, 5)))
        self.assertEqual((response["mail_id"], response["attachment_id"], response["count"]), (199, 60001, 5))

    def test_take_money_waits_for_receipt_and_balance_change(self):
        balance = [100]
        player = SimpleNamespace(u64=lambda _: balance[0])
        services = SimpleNamespace(replies={})
        steps = []

        def wait(predicate, timeout):
            self.assertFalse(predicate())
            if not steps:
                steps.append("receipt")
                services.replies[mail.RESULT] = {
                    "mail_id": 12, "action": mail.MONEY_TAKEN, "attachment_id": 0, "error_code": 0,
                }
            else:
                steps.append("balance")
                balance[0] = 400
            return predicate()

        world = SimpleNamespace(play=SimpleNamespace(me=lambda: player, _wait=wait),
                                npc_services=services, send_packet=Mock())
        outcome = mail._take_money(world, packed_guid, SimpleNamespace(guid=0x0807060504030201),
                                   {"mail_id": 12, "money_copper": 300}, 1)
        expected = struct.pack("<IQ", 12, 300) + bytes.fromhex("ff 09 03 04 00 05 02 06 07")
        world.send_packet.assert_called_once_with(0x06FA, expected)
        self.assertEqual(outcome, {"mail_id": 12, "money_copper": 300, "status": "taken"})
        self.assertEqual(steps, ["receipt", "balance"])

    def test_cod_collection_waits_for_item_and_payment(self):
        balance, count = 4, 0
        me = SimpleNamespace(u64=lambda _: balance)
        replies = {}
        steps = []

        def wait(predicate, _timeout):
            nonlocal balance, count
            self.assertFalse(predicate())
            if not steps:
                steps.append("ack")
                replies[mail.RESULT] = {"mail_id": 12, "action": mail.ITEM_TAKEN,
                                         "attachment_id": 30, "error_code": 0, "count": 1}
            else:
                steps.append("inventory and wallet")
                count += 1
                self.assertFalse(predicate())
                balance -= 3
            return predicate()

        world = SimpleNamespace(play=SimpleNamespace(me=lambda: me, item_count=lambda _: count, _wait=wait),
                                npc_services=SimpleNamespace(replies=replies), send_packet=Mock())
        item = {"attachment_id": 30, "entry": 159, "count": 1}
        result = mail._take(world, packed_guid, SimpleNamespace(guid=27), {"mail_id": 12, "cod_copper": 3}, item, 1)
        self.assertEqual((result["status"], result["spent_copper"]), ("taken", 3))
        self.assertEqual(steps, ["ack", "inventory and wallet"])
