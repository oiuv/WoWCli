import json
import unittest
from unittest.mock import Mock, patch

from wowcli import character_rename, cli
from wowcli.packet import player_guid


class CharacterRenameTests(unittest.TestCase):
    def setUp(self):
        self.target = {"guid": player_guid(53), "name": "Oldname", "flags": 0x4000,
                       "customization_flags": 0, "level": 10, "race": 1, "class": 8, "gender": 1,
                       "map": 0, "zone": 12, "slot": 1}
        self.world = Mock(char_guid=None)
        self.world.char_enum.return_value = [self.target]

    def test_explicit_selection_and_rename_flag_are_required(self):
        for query, name in (("", "Amy"), ("auto", "Amy"), ("first-ready", "Amy"), ("0", "Amy"),
                            ("Oldname", ""), ("Oldname", "Old Name"), ("53", "云" * 22)):
            with self.subTest(query=query), self.assertRaises(ValueError):
                character_rename.rename(self.world, query, name)
        self.world.char_enum.assert_not_called()
        for query, name, reason in (("Unknown", "Amy", "not_found"), ("53", "oldname", "same_name")):
            self.assertEqual(character_rename.rename(self.world, query, name)["reason"], reason)
        self.target["flags"] = 0x01004000
        self.assertEqual(character_rename.rename(self.world, "53", "Amy")["reason"], "unavailable")
        self.target["flags"] = 0
        self.assertEqual(character_rename.rename(self.world, "53", "Amy")["reason"], "rename_not_required")
        self.world.char_guid = self.target["guid"]
        with self.assertRaisesRegex(ValueError, "selection"):
            character_rename.rename(self.world, "53", "Amy")
        self.world.send_packet.assert_not_called()

    def test_default_character_from_environment_cannot_select_a_rename_target(self):
        with patch.dict(cli.os.environ, MOP_CHAR_GUID="53"), \
                patch("sys.argv", ["wowcli", "--cmd", "rename", "--new-name", "Newname"]), \
                patch("sys.stderr") as stderr, patch.object(cli, "_stall_watchdog_start"), patch.object(cli, "auth_login") as login:
            with self.assertRaises(SystemExit):
                cli.main()
            login.assert_not_called()
            self.assertIn("requires an explicit --char", str(stderr.write.call_args_list))

    def test_utf8_byte_length_guid_and_roster_are_checked(self):
        name = "云岚"
        expected = b"\x23\x10" + name.encode() + b"\x06\x34"
        self.world.character_reply.return_value = b"\x00\x0d\x0a\x34\x06" + name.encode()
        self.world.char_enum.side_effect = [[self.target], [dict(self.target, flags=0, name=name)]]
        self.assertEqual(character_rename.run(self.world, "53", name), 0)
        self.world.send_packet.assert_called_once_with(0x0963, expected)
        self.world.character_reply.assert_called_once_with(0x0CBF, 30)
        self.assertEqual(self.world.emit.call_args.args, ("character_rename_result",))
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["name"], result["roster"]), ("renamed", name, "confirmed"))
        self.assertEqual(result["character"]["guid"], str(self.target["guid"]))
        self.assertTrue(result["character"]["can_enter"])

    def test_rename_accepts_realm_casing_but_stale_roster_is_unconfirmed(self):
        self.world.character_reply.return_value = b"\x00\x0d\x0a\x34\x06Lunara"
        result = character_rename.rename(self.world, "oldname", "lunara")
        self.assertEqual((result["status"], result["name"], result["roster"]), ("renamed", "Lunara", "unconfirmed"))

    def test_refusals_keep_the_actual_realm_code(self):
        for raw, reason in ((b"\x30\x80", "CHAR_CREATE_ERROR"),
                            (b"\x5f\x03\x0a\x34\x06A", "CHAR_NAME_TOO_SHORT")):
            self.world.character_reply.return_value = raw
            result = character_rename.rename(self.world, "Oldname", "A")
            self.assertEqual((result["status"], result["reason"], result["code"]), ("rejected", reason, raw[0]))

    def test_unconfirmed_reply_never_retries(self):
        for raw, reason in ((None, "no_reply"), (b"", "invalid_reply"), (b"\x00\x0d", "invalid_reply"),
                            (b"\x00\x80", "unexpected_confirmation"),
                            (b"\x00\x0d\x0a\x34\x06Z", "invalid_reply"),
                            (b"\x00\x0d\x0a\x35\x06Lunara", "different_character"),
                            (b"\x00\x0d\x0a\x34\x06Mirela", "unexpected_confirmation")):
            self.world.reset_mock()
            self.world.character_reply.return_value = raw
            self.assertEqual(character_rename.run(self.world, "53", "Lunara"), 2)
            self.world.send_packet.assert_called_once()
            result = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(result["reason"], reason)
