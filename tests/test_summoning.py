import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import summoning


GUID = 0x8877665544332211
REQUEST = bytes.fromhex("ff 54 0c000000 894523 c0d40100 32766710")


class SummonTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(
            char_guid=10, map_id=1, pos=(10, 20, 30), emit=Mock(), send_packet=Mock(),
            client_catalog=Mock(lookup=Mock(return_value={"name": "Elwynn Forest"})),
            party=SimpleNamespace(group={"members": [{"guid": str(GUID), "name": "Warlock", "online": True}]}),
            play=Mock(pending_worldport=None, teleport_arrival={"map_id": 1, "position": (10, 20, 30)}),
        )
        self.world.play.is_dead.return_value = False
        self.world.play.in_combat.return_value = False
        self.world.summons = summoning.Summons()

    def test_offer_retains_zone_duration_and_summoner(self):
        with patch.object(summoning, "monotonic", return_value=10):
            self.world.summons.receive(self.world, REQUEST)
            pending = self.world.summons.snapshot(self.world)
        self.assertEqual(pending, {"status": "pending", "offer": {
            "summoner_guid": str(GUID), "summoner_name": "Warlock", "zone_id": 12,
            "zone_name": "Elwynn Forest", "timeout_ms": 120000, "remaining_ms": 120000,
        }})
        with patch.object(summoning, "monotonic", return_value=130):
            expired = self.world.summons.respond(self.world, True, None, 1)
        self.assertEqual(expired["status"], "expired")
        self.world.send_packet.assert_not_called()

    def test_wrong_sender_does_not_consume_offer_and_decline_sends_native_bits(self):
        self.world.summons.receive(self.world, REQUEST)
        mismatch = self.world.summons.respond(self.world, True, GUID - 1, 1)
        self.assertEqual(mismatch["status"], "summoner_mismatch")
        self.world.send_packet.assert_not_called()

        result = self.world.summons.respond(self.world, False, GUID, 1)
        self.assertEqual(result["status"], "decline_sent")
        self.world.send_packet.assert_called_once_with(0x0A33, bytes.fromhex("f780 1023764567543289"))
        self.assertEqual(self.world.summons.snapshot(self.world)["status"], "none")

    def test_accept_needs_a_fresh_completed_transfer(self):
        self.world.summons.receive(self.world, REQUEST)
        first = self.world.summons.respond(self.world, True, GUID, 1)
        self.assertEqual(first["status"], "arrival_unconfirmed")
        self.world.send_packet.assert_called_once_with(0x0A33, bytes.fromhex("ff80 1023764567543289"))

        def finish_transfer(ready, timeout):
            self.world.play.teleport_arrival = {"map_id": 0, "position": (40, 50, 60)}
            self.world.play.pending_worldport = {"map_id": 0}
            self.assertFalse(ready())
            self.world.map_id = 0
            self.world.play.pending_worldport = None
            self.assertTrue(ready())

        self.world.play._wait.side_effect = finish_transfer
        self.world.summons.receive(self.world, REQUEST)
        result = self.world.summons.respond(self.world, True, GUID, 1)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"]["position"], (40, 50, 60))

    def test_member_interaction_waits_for_opening_cast_and_reports_fresh_rejection(self):
        world = self.world
        obj = Mock(guid=80, position=Mock(return_value=world.pos))
        world.on_transport = False
        world.gameobject_use = Mock()
        world.play.objs = {obj.guid: obj}
        world.play.objects_of.return_value = []
        world.play.combat.last_cast_failure = None
        world.play.combat.cooldown_snapshot.side_effect = [
            {"estimated_global_cooldowns": [{"spell_id": summoning.RITUAL_SPELL}]},
            {"estimated_global_cooldowns": []},
        ]
        rejection = {"spell_id": summoning.PORTAL_CAST_SPELL, "result": 70}

        def poll(ready, timeout):
            if world.gameobject_use.called:
                world.play.combat.last_cast_failure = rejection
            return ready()

        world.play._wait.side_effect = poll
        result = summoning._request_member_ritual(world, obj, 5, GUID, 10, {})
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["failure"], rejection)
        self.assertEqual(world.play._wait.call_count, 2)
        world.gameobject_use.assert_called_once_with(obj.guid)

    def test_dispatch_accepts_only_documented_options(self):
        self.world.summons.receive(self.world, REQUEST)
        self.world.send_packet.reset_mock()
        with self.assertRaisesRegex(ValueError, "usage: summon-accept"):
            cli.run_verb(self.world, SimpleNamespace(), "summon-accept confirm=yes", strict=True)
        self.world.send_packet.assert_not_called()
