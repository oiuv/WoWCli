import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import characters
from wowcli.cli import BitWriter, SMSG_LOGOUT_COMPLETE, TrackedObject, WorldClient, run_verb


def character(counter, name, flags=0):
    return {"guid": (0x070 << 52) | counter, "name": name, "level": 5, "race": 1, "class": 2,
            "map": 0, "zone": 12, "slot": 0, "flags": flags, "customization_flags": 0}


class CharacterSessionTests(unittest.TestCase):
    def setUp(self):
        self.first = character(17, "First")
        self.second = character(27, "第二角色")
        self.world = SimpleNamespace(characters=[self.first, self.second], char_guid=self.first["guid"], emit=Mock())
        self.world.logout = Mock(return_value=True)
        self.world.char_enum = Mock(return_value=[self.first, self.second])
        self.world.bind_character = Mock()
        self.world.play = SimpleNamespace(me=lambda: SimpleNamespace(kind="player"), _wait=lambda ready, _: ready())
        self.world.s = Mock()

        def login(guid):
            self.world.char_guid = guid
            return True

        self.world.player_login = Mock(side_effect=login)

    def result(self, event):
        latest = self.world.emit.call_args
        self.assertEqual(latest.args, (event,))
        return json.loads(latest.kwargs["data"])

    def test_unknown_locked_or_active_character_does_not_log_out(self):
        with self.assertRaisesRegex(ValueError, "character not found"):
            run_verb(self.world, None, "character-switch Missing", strict=True)
        with self.assertRaisesRegex(ValueError, "requiring attention"):
            self.world.characters.append(character(37, "Third", flags=0x01000000))
            run_verb(self.world, None, "character-switch Third", strict=True)
        run_verb(self.world, None, "character-switch First", strict=True)
        self.assertEqual(self.result("character_switch_result")["status"], "already_active")
        self.world.logout.assert_not_called()

    def test_logout_failure_preserves_current_character_and_does_not_query_roster(self):
        self.world.logout.return_value = False
        run_verb(self.world, None, "character-switch 27", strict=True)
        self.assertEqual(self.result("character_switch_result")["status"], "logout_unconfirmed")
        self.assertEqual(self.world.char_guid, self.first["guid"])
        self.world.char_enum.assert_not_called()
        self.world.player_login.assert_not_called()

    def test_switch_waits_for_logout_then_refreshes_roster_and_enters_world(self):
        calls = []

        def logout():
            calls.append("logout")
            return True

        def enumerate_characters():
            calls.append("roster")
            return [self.first, self.second]

        def enter(guid):
            calls.append("login")
            self.world.char_guid = guid
            return True

        self.world.logout.side_effect = logout
        self.world.char_enum.side_effect = enumerate_characters
        self.world.player_login.side_effect = enter
        run_verb(self.world, None, "character-switch 第二角色", strict=True)
        self.assertEqual(calls, ["logout", "roster", "login"])
        self.world.bind_character.assert_called_once_with(self.second)
        self.assertEqual(self.result("character_switch_result")["character"]["name"], "第二角色")
        run_verb(self.world, None, "characters", strict=True)
        self.assertEqual([item["active"] for item in self.result("characters")["characters"]], [False, True])

    def test_restores_previous_character_if_selection_disappears(self):
        self.world.char_enum.return_value = [self.first]
        result = characters.switch(self.world, self.second)
        self.assertEqual(result["status"], "previous_restored")
        self.world.player_login.assert_called_once_with(self.first["guid"])

    def test_logout_completion_keeps_transport_and_discards_character_state(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = WorldClient("localhost", 8085, b"test" * 10, "test")
        world.emit = Mock()
        world.characters = [self.first]
        world.char_guid = self.first["guid"]
        world.char_name = self.first["name"]
        world.play.objs[world.char_guid] = TrackedObject(world.char_guid, 4)
        world.play.known_spells.add(81)
        world.whispers.last_incoming = 900
        previous_player = world.play
        socket, crypt, decoder = world.s, world.crypt, world.decompressor

        world.auto(SMSG_LOGOUT_COMPLETE, b"")
        self.assertIs(world.s, socket)
        self.assertIs(world.crypt, crypt)
        self.assertIs(world.decompressor, decoder)
        self.assertIsNot(world.play, previous_player)
        self.assertIsNone(world.play.me())
        self.assertFalse(world.play.known_spells)
        self.assertIsNone(world.whispers.last_incoming)
        self.assertEqual(world.characters, [self.first])
        self.assertEqual(world.emit.call_args.args, ("character_left",))

    def test_empty_character_roster_requires_a_valid_success_bit(self):
        writer = BitWriter()
        writer.bits(0, 37)
        writer.bit(1)
        self.assertEqual(WorldClient.parse_chars(None, writer.flush()), [])
        with self.assertRaisesRegex(ValueError, "rejected"):
            WorldClient.parse_chars(None, bytes(5))
        with self.assertRaisesRegex(ValueError, "truncated"):
            WorldClient.parse_chars(None, bytes(4))
