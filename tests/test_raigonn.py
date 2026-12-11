import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import raigonn


class RaigonnTests(unittest.TestCase):
    def test_artillery_seat_alone_does_not_complete_the_handoff(self):
        artillery = SimpleNamespace(guid=4, entry=raigonn.ARTILLERY, position=lambda: (3, 0, 0),
                                    alive=lambda: True, npc_flags=0x01000000, unit_flags=0)
        weak_spot = SimpleNamespace(guid=5, entry=raigonn.WEAK_SPOT)
        play = SimpleNamespace(objs={4: artillery, 5: weak_spot}, vehicle=False, vehicle_guid=None,
                               vehicle_seat=None, is_dead=lambda: False, pending_worldport=None,
                               face=Mock())
        world = SimpleNamespace(map_id=raigonn.MAP_ID, play=play, pos=(0, 0, 0), on_transport=None,
                                spellclick=Mock())

        def wait(check, timeout):
            play.vehicle, play.vehicle_guid, play.vehicle_seat = True, artillery.guid, 0
            self.assertFalse(check())
            play.vehicle_guid = weak_spot.guid
            self.assertTrue(check())
            return True

        play._wait = wait
        with patch.object(raigonn, "_artillery", return_value=[artillery]), \
             patch.object(raigonn.vehicles, "snapshot", side_effect=lambda world: {
                 "entry": play.objs[play.vehicle_guid].entry if play.vehicle else None,
                 "seat": play.vehicle_seat,
             }):
            result = raigonn._board(world, None, lambda: 10)
        self.assertEqual(result["status"], "seated_on_weak_spot")
        self.assertEqual(result["vehicle"]["entry"], raigonn.WEAK_SPOT)
        world.spellclick.assert_called_once_with(artillery.guid)

    def test_engaged_weak_spot_identification_survives_visibility_change(self):
        boss = SimpleNamespace(guid=3, alive=lambda: True)
        active = {"9": {"unit_entry": raigonn.WEAK_SPOT}}
        combat = SimpleNamespace(auras={3: {0: (0, {"spell_id": 107118})}})
        world = SimpleNamespace(instance_encounters=SimpleNamespace(active=active),
                                play=SimpleNamespace(combat=combat))
        self.assertEqual(raigonn._active_weak_spot(world, None), "9")
        self.assertEqual(raigonn._phase(world, boss, "9"), "weak_spot")
        active.clear()
        self.assertEqual(raigonn._phase(world, boss, None), "armored")

    def test_status_remains_observable_after_character_death(self):
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: True)
        world = SimpleNamespace(map_id=raigonn.MAP_ID, pos=(0, 0, 0), play=play, emit=Mock())
        with patch.object(raigonn, "_status", return_value={"status": "inside"}) as snapshot:
            raigonn.execute(world, ["status"])
            raigonn.execute(world, ["board"])
            snapshot.assert_called_once_with(world)
