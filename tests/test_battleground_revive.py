import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import aura_cancel, battleground_revive


class BattlegroundRevivePacketTests(unittest.TestCase):
    def test_timer_decodes_guid_bytes_on_both_sides_of_the_wait(self):
        payload = bytes.fromhex("373d3231cc5b0000f014")
        self.assertEqual(battleground_revive.decode_timer(ByteReader(payload)), (0xF13000333C000015, 23500))
        with self.assertRaisesRegex(ValueError, "invalid battleground resurrection timer"):
            battleground_revive.decode_timer(ByteReader(payload + b"\x00"))


class BattlegroundReviveQueueTests(unittest.TestCase):
    def test_same_death_retries_and_new_deaths_handle_an_existing_aura_differently(self):
        for new_death in (False, True):
            with self.subTest(new_death=new_death):
                self.check_queue_with_existing_aura(new_death)

    def check_queue_with_existing_aura(self, new_death):
        guide_guid = 0xF13000333C000015
        position = (1.0, 2.0, 3.0)
        play = Mock()
        play.is_dead.return_value = True
        play.is_ghost.return_value = True
        play.pending_worldport = None
        play.walk_to.return_value = "ok"
        guide = SimpleNamespace(guid=guide_guid, position=lambda: position)
        play.nearest.return_value = guide
        play.objs = {guide_guid: guide}
        play.combat = SimpleNamespace(auras={77: {0: (0, {"spell_id": 2584})}})
        world = SimpleNamespace(map_id=30, char_guid=77, play=play, pos=position,
                                pvp_match=SimpleNamespace(scoreboard=None), emit=Mock())
        revive = battleground_revive.BattlegroundRevive()
        if new_death:
            revive.observe_death()

        def handle_packet(opcode, _body):
            if opcode == aura_cancel.CANCEL_AURA:
                play.combat.auras.clear()
            if opcode == battleground_revive.QUERY:
                revive.receive(world, ByteReader(bytes.fromhex("373d3231cc5b0000f014")))

        def wait_for(check, seconds):
            if not check() and seconds > 4:
                play.is_dead.return_value = False
            return bool(check())

        world.send_packet = Mock(side_effect=handle_packet)
        play._wait.side_effect = wait_for
        with patch.object(battleground_revive.pvp_scoreboard, "refresh_player", return_value={"team": "alliance"}):
            result = revive.recover(world, BitWriter, lambda *_: b"guide", 60)
        query = call(battleground_revive.QUERY, b"guide")
        cancel = call(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(BitWriter, 77, 2584))
        expected = [cancel, call(battleground_revive.QUEUE, b"guide"), query] if new_death else [query]
        self.assertEqual(world.send_packet.call_args_list, expected)
        self.assertEqual(result["status"], "resurrected")
        self.assertFalse(result["queued"])
