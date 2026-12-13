import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import characters
from wowcli.cli import BitWriter, SMSG_LOGOUT_COMPLETE, TrackedObject, WorldClient, run_verb


def character(counter, name, flags=0):
    return {"guid": (0x070 << 52) | counter, "name": name, "level": 5, "race": 1, "class": 2,
            "map": 0, "zone": 12, "slot": 0, "flags": flags, "customization_flags": 0}


class CharacterNameTests(unittest.TestCase):
    def test_preview_uses_the_realm_and_preserves_utf8(self):
        world = Mock()
        name = "云岚".encode()
        world.character_reply.return_value = bytes([0x80 | len(name) << 1]) + name
        self.assertEqual(characters.suggest_name(world, 24, 1), 0)
        world.send_packet.assert_called_once_with(0x0B1C, b"\x01\x18")
        world.character_reply.assert_called_once_with(0x169F, 10)
        self.assertEqual(world.emit.call_args.args, ("character_name",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                         {"race": 24, "gender": 1, "name": "云岚", "status": "suggested"})
        world.char_create.assert_not_called()
        world.player_login.assert_not_called()

    def test_no_request_for_unknown_race_faction_pandaren_or_invalid_gender(self):
        world = Mock()
        for race, gender in ((0, 0), (12, 0), (25, 0), (26, 1), (2, 2), (1, -1)):
            with self.subTest(race=race, gender=gender), self.assertRaises(ValueError):
                characters.suggest_name(world, race, gender)
        world.send_packet.assert_not_called()

    def test_missing_empty_or_invalid_suggestions_have_no_name(self):
        for body, code, status in ((None, 2, "unconfirmed"), (b"", 2, "invalid_reply"),
                                   (b"\x00", 1, "unavailable"), (b"\x80", 1, "unavailable"),
                                   (b"\x84x", 2, "invalid_reply"), (b"\x82\xff", 2, "invalid_reply")):
            with self.subTest(body=body):
                world = Mock()
                world.character_reply.return_value = body
                self.assertEqual(characters.suggest_name(world, 1, 0), code)
                result = json.loads(world.emit.call_args.kwargs["data"])
                self.assertIsNone(result["name"])
                self.assertEqual(result["status"], status)

    def test_selection_wait_processes_other_packets_and_restores_timeout(self):
        world = Mock()
        world.s.gettimeout.return_value = 20
        world.read_packet.side_effect = [(18, b"unrelated"), (19, b"reply"), TimeoutError()]
        self.assertEqual(WorldClient.character_reply(world, 19, 1), b"reply")
        world.auto.assert_called_once_with(18, b"unrelated")
        world.s.settimeout.assert_called_with(20)
        self.assertIsNone(WorldClient.character_reply(world, 19, 1))
        world.s.settimeout.assert_called_with(20)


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
