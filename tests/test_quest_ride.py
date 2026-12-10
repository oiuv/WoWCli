import json
import time
from types import SimpleNamespace
import unittest

from wowcli.cli import _session_budget
from wowcli.gameplay import quest_ride


class QuestRideTests(unittest.TestCase):
    def test_requires_a_second_wyvern_before_reporting_landing(self):
        ride = quest_ride.RIDES[27123]
        boarding = SimpleNamespace(guid=10, alive=lambda: True, position=lambda: (0, 0, 0))
        vehicle = SimpleNamespace(entry=ride.vehicle_entry)
        events = []
        play = SimpleNamespace(
            objs={10: boarding, 11: vehicle}, vehicle=False, vehicle_guid=None, vehicle_seat=None,
            pending_worldport=None, flight=SimpleNamespace(airborne=False),
            is_dead=lambda: False, quest_status=lambda _: "complete",
            objects_of=lambda *_: [boarding], walk_to=lambda *_, **__: "ok",
        )
        world = SimpleNamespace(map_id=ride.source_map, pos=(0, 0, 0), play=play, on_transport=False,
                                emit=lambda event, data: events.append((event, json.loads(data))))

        def board(guid):
            self.assertEqual(guid, boarding.guid)
            play.vehicle, play.vehicle_guid, play.vehicle_seat = True, 11, 0

        def transfer(condition, _timeout):
            if not condition():
                world.map_id, world.pos = ride.target_map, ride.landing
                play.vehicle = False
            return condition()

        world.spellclick = board
        play._wait = transfer
        quest_ride.execute(world, ["27123"])
        self.assertEqual([(event, data["status"]) for event, data in events], [
            ("quest_ride_progress", "boarded"), ("quest_ride_result", "transfer_unconfirmed"),
        ])

    def test_thunder_departure_uses_the_free_option_from_the_boarding_npc(self):
        expected = quest_ride.THUNDER_ISLE_DEPARTURE
        options = [
            {"text": expected, "id": 0, "money": 150, "coded": False},
            {"text": "I need supplies.", "id": 1, "money": 0, "coded": False},
            {"text": expected, "id": 5, "money": 0, "coded": False},
        ]
        for quest in (32680, 32681):
            ride = quest_ride.RIDES[quest]
            for guid, status, selection in (
                (7, None, [(5, 7, 11)]),
                (8, "gossip_unconfirmed", []),
            ):
                with self.subTest(quest=quest, guid=guid):
                    sent = []
                    play = SimpleNamespace(
                        face=lambda _: None, is_dead=lambda: False,
                        quest_status=lambda _: "incomplete", _wait=lambda condition, _: condition(),
                    )
                    world = SimpleNamespace(
                        map_id=ride.source_map, play=play, gossip=None,
                        gossip_select=lambda *args: sent.append(args),
                    )
                    world.gossip_hello = lambda _: setattr(world, "gossip", {"guid": guid, "menu": 11, "options": options})
                    result = quest_ride._start_ride(world, quest, ride, SimpleNamespace(guid=7),
                                                   (1, 2, 3), time.monotonic() + 5)
                    self.assertEqual(result, status)
                    self.assertEqual(sent, selection)

    def test_batch_reserves_a_ride_timeout(self):
        args = SimpleNamespace(hold=0, max_session=0)
        self.assertEqual(_session_budget(args, ["quest-ride 27123"]), quest_ride.DEFAULT_TIMEOUT + 64)
        self.assertEqual(_session_budget(args, ["quest-ride 27123 timeout=9e2"]), 964)
