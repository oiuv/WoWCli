import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import PlayState, SMSG_MOVE_UPDATE_TELEPORT, TrackedObject
from wowcli.gameplay import transcendence


CASTER, SPIRIT, OWNER_FIELD = 10, 21, 18
ORIGIN, DESTINATION = (0, 0, 0), (12, 0, 1)


class TranscendenceTests(unittest.TestCase):
    def setUp(self):
        self.me = Mock(combat_reach=1.5)
        self.spirit = self.marker(SPIRIT, CASTER)
        self.play = Mock(known_spells={101643, 119996}, pending_worldport=None, teleport_arrival=None)
        self.play.me.return_value = self.me
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.play.objs = {SPIRIT: self.spirit}
        self.play.objects_of.side_effect = lambda *_: list(self.play.objs.values())
        self.play._wait.side_effect = lambda check, timeout, **kwargs: check()
        self.world = SimpleNamespace(play=self.play, pos=ORIGIN, map_id=0, char_guid=CASTER,
                                     _mguid=lambda: CASTER, client_catalog=None, casts=Mock())
        self.world.casts.run.return_value = {"status": "executed"}

    @staticmethod
    def marker(guid, caster):
        return Mock(guid=guid, combat_reach=1.5, last_teleport=None, u64=Mock(return_value=caster),
                    alive=Mock(return_value=True), position=Mock(return_value=DESTINATION))

    def test_preview_uses_realm_object_sizes_and_ignores_another_monks_spirit(self):
        self.play.objs[22] = self.marker(22, 99)
        self.spirit.position.return_value = (43, 0, 0)
        result = transcendence._run(self.world, "transfer", OWNER_FIELD, True, 2)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spirit"]["guid"], str(SPIRIT))
        self.spirit.position.return_value = (43.01, 0, 0)
        result = transcendence._run(self.world, "transfer", OWNER_FIELD, True, 2)
        self.assertEqual(result["status"], "out_of_range")
        self.world.casts.run.assert_not_called()

    def test_place_waits_for_a_new_owned_spirit(self):
        def receive(ready, timeout):
            self.play.objs[22] = self.marker(22, 99)
            self.assertFalse(ready())
            self.play.objs[23] = self.marker(23, CASTER)
            self.assertTrue(ready())

        self.play._wait.side_effect = receive
        result = transcendence._run(self.world, "place", OWNER_FIELD, False, 2)
        self.assertEqual(result["status"], "placed")
        self.assertEqual(result["spirit"]["guid"], "23")

    def test_transfer_needs_fresh_teleports_for_both_positions(self):
        self.spirit.last_teleport = ORIGIN  # Prior exchange, even at the same coordinates.
        def cast(*args, **kwargs):
            self.play.teleport_arrival = {"map_id": 0, "kind": "same_map", "position": DESTINATION}
            self.world.pos = DESTINATION
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        result = transcendence._run(self.world, "transfer", OWNER_FIELD, False, 2)
        self.assertEqual(result["status"], "spirit_movement_unconfirmed")

        def receive(ready, timeout, step):
            self.assertFalse(ready())
            self.spirit.last_teleport = tuple([*ORIGIN])
            self.spirit.position.return_value = ORIGIN
            self.assertTrue(ready())

        self.world.pos = ORIGIN
        self.play._wait.side_effect = receive
        result = transcendence._run(self.world, "transfer", OWNER_FIELD, False, 2)
        self.assertEqual(result["status"], "swapped")
        self.assertEqual(result["spirit_arrival"], ORIGIN)

    def test_native_movement_update_records_creature_teleport(self):
        spirit = TrackedObject(SPIRIT, 3)
        play = SimpleNamespace(w=SimpleNamespace(char_guid=CASTER), objs={SPIRIT: spirit})
        packet = {"guid": SPIRIT, "x": 12, "y": 0, "z": 1, "o": 0, "transport": 0}
        with patch("wowcli.cli.mv_read_move_update_teleport", return_value=packet):
            PlayState._on_packet(play, SMSG_MOVE_UPDATE_TELEPORT, b"")
        self.assertEqual(spirit.position(), DESTINATION)
        self.assertEqual(spirit.last_teleport, DESTINATION)
