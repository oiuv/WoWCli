import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import run_verb
from wowcli.gameplay import mail, social


class MailReturnTests(unittest.TestCase):
    def setUp(self):
        self.sender = 0x0700000000001234
        self.message = {"type": 0, "stationery": 41, "sender_guid": str(self.sender), "flags": 16,
                        "mail_id": 17, "subject": "Trial", "cod_copper": 0, "money_copper": 15,
                        "attachments": [{"attachment_id": 65, "entry": 159, "count": 2}]}
        self.world = SimpleNamespace(emit=Mock(), send_packet=Mock(), social=social.Contacts(),
                                     query_player_name=Mock(), play=SimpleNamespace(_wait=lambda test, _: test()),
                                     npc_services=SimpleNamespace(replies={}))
        self.world.query_player_name.side_effect = lambda guid: self.world.social.names.update({guid: "Brenna"})
        self.box = SimpleNamespace(entry=197134, guid=432)
        self.empty = {"total": 0, "returned": 0, "messages": []}

    def operate(self, suffix="", refreshed=None):
        current = {"total": 1, "returned": 1, "messages": [self.message]}
        with patch.object(mail, "open_box", return_value=self.box), patch.object(
                mail, "_read", side_effect=[current, refreshed if refreshed is not None else self.empty]):
            run_verb(self.world, None, "mail-return 197134 17" + suffix, strict=True)
        event = self.world.emit.call_args
        self.assertEqual(event.args[0], "mail_return")
        return json.loads(event.kwargs["data"])

    def reply(self, *, action=3, mail_id=17, error_code=0):
        self.world.send_packet.side_effect = lambda *_: self.world.npc_services.replies.update({
            mail.RESULT: {"action": action, "mail_id": mail_id, "error_code": error_code, "inventory_error": 0}
        })

    def test_preview_and_confirmed_return_to_verified_sender(self):
        preview = self.operate()
        self.assertEqual((preview["status"], preview["sender"]), ("preview", "Brenna"))
        self.assertEqual(preview["attachments"], self.message["attachments"])
        self.assertEqual(preview["command"], "mail-return 197134 17 confirm=1")
        self.world.send_packet.assert_not_called()
        self.reply()
        result = self.operate(" confirm=1")
        self.assertEqual(result["status"], "returned")
        self.assertEqual(self.world.query_player_name.call_count, 2)
        self.world.send_packet.assert_called_once_with(0x1FA8, struct.pack("<I", 17) + bytes.fromhex("46 35 13 06"))

    def test_no_return_of_system_mail_or_already_returned_mail(self):
        original = self.message
        for fields, status in [({"type": 2}, "not_player_mail"), ({"stationery": 61}, "not_player_mail"),
                               ({"sender_guid": None}, "not_player_mail"), ({"flags": 2}, "already_returned"),
                               ({"flags": 512}, "already_returned"), ({"flags": 8}, "cod_payment")]:
            self.message = dict(original, **fields)
            self.assertEqual(self.operate(" confirm=1")["status"], status)
        self.world.send_packet.assert_not_called()
        self.world.query_player_name.assert_not_called()

    def test_missing_fresh_name_stops_the_return(self):
        self.world.social.names[self.sender] = "Old"
        self.world.query_player_name.side_effect = None
        self.assertEqual(self.operate(" confirm=1")["status"], "sender_unconfirmed")
        self.world.send_packet.assert_not_called()

    def test_response_and_complete_inbox_refresh_are_both_required(self):
        for fields in ({"action": 2}, {"mail_id": 19}):
            self.reply(**fields)
            self.assertEqual(self.operate(" confirm=1")["status"], "unconfirmed")
        self.reply(error_code=2)
        self.assertEqual(self.operate(" confirm=1")["status"], "rejected")
        self.reply()
        for refreshed in (ValueError("no reply"), {"total": 1, "returned": 1, "messages": [self.message]},
                          {"total": 51, "returned": 50, "messages": [{"mail_id": 42}]}):
            self.assertEqual(self.operate(" confirm=1", refreshed)["status"], "unconfirmed")

    def test_invalid_options_are_rejected_before_sending(self):
        for suffix in (" confirm=0", " cod=1", " 23"):
            with self.assertRaises(ValueError):
                self.operate(suffix)
        self.world.send_packet.assert_not_called()
