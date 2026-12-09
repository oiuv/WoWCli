import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import PlayState, SMSG_NEW_WORLD, run_verb


HOME = (12.0, 20.0, 3.0)
HEARTH = {"status": "executed", "spell_id": 8690, "consumed": 0}


class HearthstoneTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(map_id=0, pos=(50.0, 40.0, 3.0), char_guid=27, emit=Mock())
        self.world.npc_services = SimpleNamespace(
            home_location=lambda _: {"status": "known", "map_id": 0, "position": HOME, "area_id": 12})
        self.world.play = SimpleNamespace(
            me=lambda: object(), find_item=Mock(return_value=(255, 24, 99)), teleport_arrival=None,
            _wait=lambda predicate, _timeout: predicate(),
        )

    def result(self):
        current = self.world.emit.call_args
        self.assertEqual(current.args, ("hearthstone_result",))
        return json.loads(current.kwargs["data"])

    def test_already_home_does_not_try_to_cast(self):
        self.world.pos = HOME
        with patch("wowcli.gameplay.hearthstone.item_use.confirm") as cast:
            run_verb(self.world, None, "hearthstone", strict=True)
        cast.assert_not_called()
        self.assertEqual(self.result()["status"], "already_home")

    def test_successful_cast_requires_a_new_server_arrival(self):
        landing = {"map_id": 0, "position": HOME, "kind": "same_map"}
        self.world.play.teleport_arrival = landing

        def cast(*args, **kwargs):
            self.world.pos = HOME  # Updating a coordinate alone is not an arrival confirmation.
            return HEARTH

        with patch("wowcli.gameplay.hearthstone.item_use.confirm", side_effect=cast) as use:
            run_verb(self.world, None, "hearthstone", strict=True)
            use.assert_called_once_with(self.world, 255, 24, 99, 6948, timeout=25.0)
        self.assertEqual(self.result()["status"], "arrival_unconfirmed")

    def test_correlates_realm_cast_and_arrival_at_home(self):
        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            self.world.play.teleport_arrival = {"map_id": 1, "position": HOME, "kind": "cross_map"}
            self.assertFalse(predicate())
            self.world.play.teleport_arrival = {"map_id": 0, "position": HOME, "kind": "same_map"}
            return predicate()

        self.world.play._wait = wait
        with patch("wowcli.gameplay.hearthstone.item_use.confirm", return_value=HEARTH):
            run_verb(self.world, None, "hearthstone", strict=True)
        self.assertEqual(self.result()["status"], "arrived")
        self.assertEqual(self.result()["arrival"], {"map_id": 0, "position": list(HOME), "kind": "same_map"})

    def test_worldport_waits_for_the_own_character_create(self):
        self.world.map_id = 1
        player = self.world.play = PlayState(self.world)
        player._on_packet(SMSG_NEW_WORLD, struct.pack("<fIfff", HOME[0], 0, *HOME[1:], 0))
        self.assertIsNone(player.teleport_arrival)
        self.world.map_id = 0  # WorldClient sends the acknowledgement after receiving the packet.
        with patch.object(player, "_merge"):
            player._on_create(110, 4, {"pos": HOME}, {})
            self.assertIsNone(player.teleport_arrival)
            player._on_create(self.world.char_guid, 4, {"pos": HOME, "self": True}, {})
        self.assertEqual(player.teleport_arrival, {"map_id": 0, "position": HOME, "kind": "cross_map"})
        self.assertIsNone(player.pending_worldport)
