import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import run_verb
from wowcli.gameplay import mail


class MailDeleteTests(unittest.TestCase):
    def setUp(self):
        self.message = {"mail_id": 21, "template_id": 111, "subject": "Test", "body": "", "read": False,
                        "copied": False, "cod_copper": 0, "money_copper": 0, "attachments": []}
        self.current = {"total": 1, "returned": 1, "messages": [self.message]}
        self.empty = {"total": 0, "returned": 0, "messages": []}
        self.world = SimpleNamespace(emit=Mock(), send_packet=Mock(), play=SimpleNamespace(_wait=lambda test, _: test()),
                                     npc_services=SimpleNamespace(replies={}))
        self.reply = {"action": 4, "mail_id": 21, "error_code": 0, "inventory_error": 0}
        self.world.send_packet.side_effect = lambda *_: self.world.npc_services.replies.update({mail.RESULT: self.reply})

    def operate(self, suffix=" confirm=1", refreshed=None):
        with patch.object(mail, "open_box", return_value=SimpleNamespace(entry=197134)), patch.object(
                mail, "_read", side_effect=[self.current, refreshed if refreshed is not None else self.empty]):
            run_verb(self.world, None, "mail-delete 197134 21" + suffix, strict=True)
        event = self.world.emit.call_args
        self.assertEqual(event.args[0], "mail_delete")
        return json.loads(event.kwargs["data"])

    def test_preview_then_delete_after_matching_result_and_inbox_refresh(self):
        row = self.operate("")
        self.assertEqual((row["status"], row["subject"], row["has_text"]), ("preview", "Test", True))
        self.assertFalse(row["copied"])
        self.assertEqual(row["command"], "mail-delete 197134 21 confirm=1")
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.operate()["status"], "deleted")
        self.world.send_packet.assert_called_once_with(0x14E2, struct.pack("<II", 21, 111))

    def test_does_not_send_delete_when_mail_missing_or_not_empty(self):
        for fields in ({"money_copper": 1}, {"cod_copper": 1}, {"attachments": [{"attachment_id": 5}]}):
            with patch.dict(self.message, fields):
                for suffix in ("", " confirm=1"):
                    result = self.operate(suffix)
                    self.assertEqual(result["status"], "has_contents")
                    self.assertNotIn("command", result)
                    self.assertFalse(result["request_sent"])
        self.current = self.empty
        self.assertEqual(self.operate()["status"], "not_listed")
        self.world.send_packet.assert_not_called()

    def test_requires_delete_ack_and_absence_in_full_refresh(self):
        for fields in ({"action": 3}, {"mail_id": 1}):
            with patch.dict(self.reply, fields):
                self.assertEqual(self.operate()["status"], "unconfirmed")
        with patch.dict(self.reply, {"error_code": 6}):
            self.assertEqual(self.operate()["status"], "rejected")
        for refreshed in (self.current, dict(self.empty, total=51), ValueError("no refresh")):
            self.assertEqual(self.operate(refreshed=refreshed)["status"], "unconfirmed")

    def test_only_explicit_confirmation_is_accepted(self):
        for suffix in (" confirm=0", " confirm=yes", " cod=5", " 123"):
            with self.assertRaises(ValueError):
                self.operate(suffix)
        self.world.send_packet.assert_not_called()
