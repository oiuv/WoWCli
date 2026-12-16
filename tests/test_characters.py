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


class LoginSelectionTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(emit=Mock())
        self.first = character(17, "First", flags=0x4000)
        self.ready = character(27, "Second", flags=0x02002000)
        self.roster = [self.first, self.ready]

    def result(self):
        self.assertEqual(self.world.emit.call_args.args, ("character_selection",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_automatic_selection_only_skips_a_restricted_character_when_requested(self):
        for query in ("auto", "0", "First", "17"):
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, "rename_required"):
                characters.choose_login(self.world, self.roster, query)
            self.assertEqual(self.result()["status"], "unavailable")
            self.assertEqual(self.result()["character"]["entry_restrictions"], ["rename_required"])
        self.assertIs(characters.choose_login(self.world, self.roster, "first-ready"), self.ready)

    def test_resolve_name_guid_and_counter_against_the_same_record(self):
        for query in ("seCOND", str(self.ready["guid"]), "27", "0027"):
            with self.subTest(query=query):
                self.assertIs(characters.choose_login(self.world, self.roster, query), self.ready)
                self.assertEqual(self.result()["character"]["guid"], str(self.ready["guid"]))
                self.assertEqual(self.result()["character"]["entry_restrictions"], [])

    def test_not_found_empty_and_no_available_character_are_distinct(self):
        for roster, query, status in ((self.roster, "99", "not_found"), (self.roster, "9" * 5000, "not_found"),
                                      ([], "auto", "empty"), ([self.first], "first-ready", "unavailable")):
            with self.subTest(status=status), self.assertRaises(ValueError):
                characters.choose_login(self.world, roster, query)
            self.assertEqual(self.result()["status"], status)

    def test_combined_flags_and_unknown_customization_block_entry(self):
        row = dict(self.first, flags=0x1000004, customization_flags=0x110003)
        result = characters.describe(row, None)
        self.assertFalse(result["can_enter"])
        self.assertEqual(result["entry_restrictions"],
                         ["transfer", "locked", "customization_required", "faction_change_required",
                          "race_change_required", "unknown_customization"])


class CreationTests(unittest.TestCase):
    def setUp(self):
        self.active = character(1, "First")
        self.new = dict(character(2, "Lunara"), gender=1)
        self.world = SimpleNamespace(characters=[self.active], char_guid=self.active["guid"],
                                     char_create_result=47, emit=Mock(),
                                     char_create=Mock(), char_enum=Mock(return_value=[self.active, self.new]),
                                     s=Mock(), bind_character=Mock(), play=Mock())
        def leave():
            self.world.char_guid = None
            return True

        def login(guid):
            self.world.char_guid = guid
            return True

        self.world.logout = Mock(side_effect=leave)
        self.world.player_login = Mock(side_effect=login)
        self.world.pump = Mock(side_effect=lambda *a, **kw: characters.receive_creation(self.world, bytes([47])))

    def run_line(self, line):
        run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("character_create_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_creation_waits_for_the_reply_and_reports_the_normalized_roster_name(self):
        result = self.run_line("create lunara 1 2 1")
        self.world.char_create.assert_called_once_with("lunara", 1, 2, 1, skin=0, face=0,
                                                       hair_style=0, hair_color=0, facial_hair=0)
        self.world.pump.assert_called_once_with(30, stop_on=(0x1CAA,))
        self.assertEqual(result["status"], "created")
        self.assertTrue(result["previous_restored"])
        self.world.logout.assert_called_once()
        self.world.player_login.assert_called_once_with(self.active["guid"])
        self.assertEqual(result["reason"], "CHAR_CREATE_SUCCESS")
        self.assertEqual(result["roster"], "listed")
        self.assertEqual(result["character"]["name"], "Lunara")
        self.assertFalse(result["character"]["active"])
        self.assertEqual(result["character"]["gender"], 1)

    def test_custom_appearance_is_validated_before_logout_and_compared_with_the_roster(self):
        self.world.client_catalog = Mock()
        self.world.client_catalog.creation_appearance.return_value = {
            "faces_by_skin": {0: [0], 2: [1, 3]},
            "colors_by_hair_style": {0: [0, 1], 4: [3]},
            "facial_hair": [0, 2],
        }
        invalid = self.run_line("create Lunara 1 2 1 skin=0 face=3")
        self.assertEqual((invalid["status"], invalid["reason"]), ("not_sent", "invalid_appearance"))
        self.world.logout.assert_not_called()
        self.world.char_create.assert_not_called()
        expected = dict(skin=2, face=3, hair_style=4, hair_color=3, facial_hair=2)
        self.new["appearance"] = expected
        result = self.run_line("create Lunara 1 2 1 face=3 hair-color=3 facial-hair=2")
        self.world.char_create.assert_called_once_with("Lunara", 1, 2, 1, **expected)
        self.assertEqual(result["appearance_requested"], expected)
        self.assertEqual(result["character"]["appearance"], expected)
        self.assertTrue(result["appearance_confirmed"])

    def test_rejection_does_not_replace_the_roster(self):
        self.world.pump.side_effect = lambda *a, **kw: characters.receive_creation(self.world, b"2")
        result = self.run_line("create Lunara 1 2")
        self.assertEqual((result["status"], result["code"], result["reason"]),
                         ("rejected", 50, "CHAR_CREATE_NAME_IN_USE"))
        self.world.char_enum.assert_called_once_with()
        self.assertTrue(result["previous_restored"])

    def test_no_creation_before_an_acknowledged_logout(self):
        self.world.logout = Mock(return_value=False)
        self.world.logout_refusal = 1
        result = self.run_line("create Lunara 1 2")
        self.assertEqual((result["status"], result["logout"]["reason"]), ("not_sent", "combat"))
        self.world.logout.return_value = True
        self.assertEqual(self.run_line("create Lunara 1 2")["reason"], "still_in_world")
        self.world.char_create.assert_not_called()
        self.world.char_enum.assert_not_called()
        with self.assertRaisesRegex(ValueError, "selection"):
            WorldClient.char_create(self.world, "Lunara", 1, 2)

    def test_unconfirmed_creation_does_not_race_a_late_response_on_reentry(self):
        self.world.pump.side_effect = None
        with self.assertRaisesRegex(ConnectionError, "creation not confirmed"):
            self.run_line("create Lunara 1 2")
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["code"], result["reason"]), ("unconfirmed", None, "NO_REPLY"))
        self.world.player_login.assert_not_called()
        self.world.s.close.assert_called_once()

    def test_missing_roster_never_undoes_a_confirmed_creation(self):
        self.world.char_enum.side_effect = [[self.active], TimeoutError(), [self.active], [self.active]]
        self.assertEqual(self.run_line("create Lunara 1 2")["roster"], "unconfirmed")
        result = self.run_line("create Other 1 2")
        self.assertEqual((result["status"], result["roster"], result["character"]), ("created", "not_listed", None))

    def test_failed_reentry_preserves_the_successful_creation(self):
        self.world.player_login.side_effect = ConnectionError("lost")
        with self.assertRaisesRegex(ConnectionError, "lost"):
            self.run_line("create Lunara 1 2")
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(result["status"], "created")
        self.assertFalse(result["previous_restored"])

    def test_creation_at_selection_does_not_enter_the_world(self):
        self.world.char_guid = None
        self.world.char_enum.side_effect = [[], [self.new]]
        result = characters.create(self.world, "Lunara", 1, 2, 1)
        self.assertEqual(result["roster"], "listed")
        self.world.logout.assert_not_called()
        self.world.player_login.assert_not_called()

    def test_refresh_restores_the_active_character_and_default_listing_uses_cache(self):
        run_verb(self.world, None, "characters", strict=True)
        self.world.char_enum.assert_not_called()
        run_verb(self.world, None, "characters refresh", strict=True)
        self.world.char_enum.assert_called_once()
        self.world.player_login.assert_called_once_with(self.active["guid"])

    def test_invalid_input_never_sends_a_request(self):
        for args in ("", "A 1 1 0 x", "x 25 1", "x 1 0", "x 1 1 2", "云" * 22 + " 1 1"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_line("create " + args)
        self.world.char_create.assert_not_called()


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
