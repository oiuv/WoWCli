import json
import unittest
from unittest.mock import Mock, patch

from wowcli import character_delete
from wowcli.packet import player_guid


def character(counter, name):
    return {"guid": player_guid(counter), "name": name, "level": 1, "race": 1, "class": 1,
            "map": 0, "zone": 12, "slot": 0, "flags": 0, "customization_flags": 0}


class CharacterDeleteTests(unittest.TestCase):
    def setUp(self):
        self.target = character(0x0102030405, "Valdarin")
        self.original = character(2, "Aelindra")
        self.world = Mock(char_guid=None, characters=[self.original, self.target])
        self.world.char_enum.return_value = self.world.characters

    def result(self):
        self.assertEqual(self.world.emit.call_args.args, ("character_delete_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_and_case_mismatch_never_send_deletion(self):
        self.assertEqual(character_delete.run(self.world, "valdarin"), 0)
        self.assertEqual(self.result()["status"], "preview")
        self.assertEqual(self.result()["character"]["name"], "Valdarin")
        self.assertEqual(character_delete.run(self.world, "valdarin", "valdarin"), 1)
        self.assertEqual(self.result()["reason"], "name_mismatch")
        self.world.send_packet.assert_not_called()

    def test_confirmed_deletion_uses_the_roster_guid_and_checks_absence(self):
        self.world.char_enum.side_effect = [self.world.characters, [self.original]]
        self.world.character_reply.return_value = bytes([72])
        self.assertEqual(character_delete.run(self.world, str(self.target["guid"]), "Valdarin"), 0)
        self.world.send_packet.assert_called_once_with(0x04E2, bytes.fromhex("FA 06 05 04 03 00 02"))
        self.world.character_reply.assert_called_once_with(0x0C9F, 15)
        result = self.result()
        self.assertEqual((result["status"], result["roster"], result["code"]), ("deleted", "absent", 72))

    def test_success_byte_with_character_still_listed_is_unconfirmed(self):
        self.world.character_reply.return_value = bytes([72])
        self.assertEqual(character_delete.run(self.world, "Valdarin", "Valdarin"), 2)
        self.assertEqual((self.result()["status"], self.result()["roster"]), ("unconfirmed", "listed"))

    def test_returns_the_realms_guild_leader_result(self):
        self.world.character_reply.return_value = bytes([75])
        self.assertEqual(character_delete.run(self.world, "Valdarin", "Valdarin"), 1)
        result = self.result()
        self.assertEqual((result["status"], result["reason"]), ("rejected", "CHAR_DELETE_FAILED_GUILD_LEADER"))

    def test_refuses_active_character_and_checks_identity_after_logout(self):
        self.world.char_guid = self.original["guid"]
        self.assertEqual(character_delete.run(self.world, "Aelindra", "Aelindra"), 1)
        self.assertEqual(self.result()["reason"], "active_character")
        self.world.logout.assert_not_called()

        def leave():
            self.world.char_guid = None
            return True

        self.world.logout.side_effect = leave
        self.world.char_enum.return_value = [self.original, dict(self.target, name="Davinor")]
        with patch("wowcli.characters.enter") as enter:
            self.assertEqual(character_delete.run(self.world, "Valdarin", "Valdarin"), 1)
        enter.assert_called_once_with(self.world, self.original)
        self.assertEqual(self.result()["reason"], "target_changed")
        self.assertTrue(self.result()["previous_restored"])
        self.world.send_packet.assert_not_called()
