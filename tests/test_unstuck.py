import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli


class UnstuckTests(unittest.TestCase):
    def setUp(self):
        self.player = SimpleNamespace(me=object, is_dead=lambda: False, on_taxi=lambda: False,
                                      in_combat=lambda: False, pending_worldport=None, known_spells={7355},
                                      combat=SimpleNamespace(blocking_cooldown=Mock(return_value=None)),
                                      teleport_arrival=None, _wait=lambda check, limit: check())
        self.world = SimpleNamespace(play=self.player, pos=(10., 20., 30.), map_id=1, char_guid=7,
                                     _mguid=lambda: 7, client_catalog=object(), emit=Mock(), casts=Mock())

    def result(self, suffix=""):
        cli.run_verb(self.world, None, ("unstuck " + suffix).rstrip(), strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("unstuck_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_default_previews_and_combat_blocks_cast(self):
        self.assertEqual(self.result()["status"], "ready")
        self.player.in_combat = lambda: True
        result = self.result("confirm=1")
        self.assertEqual(result["status"], "in_combat")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_cast_alone_does_not_confirm_teleport_but_fresh_worldport_does(self):
        self.player.teleport_arrival = {"map_id": 1, "position": (10., 20., 30.), "kind": "same_map"}
        self.world.casts.run.return_value = {"status": "executed", "spell_id": 7355}
        self.assertEqual(self.result("confirm=1")["status"], "arrival_unconfirmed")

        def cast(*args, **kwargs):
            self.world.map_id = 0
            self.player.teleport_arrival = {"map_id": 0, "position": (8., 7., 6.), "kind": "cross_map"}
            return {"status": "executed", "spell_id": 7355}

        self.world.casts.run.side_effect = cast
        result = self.result("confirm=1")
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"], {"map_id": 0, "position": [8., 7., 6.], "kind": "cross_map"})
        self.assertEqual(result["from"]["map_id"], 1)
