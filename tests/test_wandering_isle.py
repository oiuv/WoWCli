import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import pandaren, travel
from wowcli.gossip_portals import export_gossip_portals, load_gossip_portals


class WanderingIsleTests(unittest.TestCase):
    def setUp(self):
        self.selection = pandaren.FactionSelection()
        self.master = SimpleNamespace(guid=17, position=lambda: (0.0, 0.0, 0.0))
        play = SimpleNamespace(cross_map_arrival=None, transfer_aborts={}, pending_worldport=None, rooted=False,
                               is_dead=lambda: False, on_taxi=lambda: False, vehicle=False,
                               flight=SimpleNamespace(airborne=False), quest_status=Mock(return_value="incomplete"),
                               nearest=Mock(return_value=self.master), face=Mock(), _wait=lambda ready, _: ready())
        self.world = SimpleNamespace(char_race=24, map_id=860, pos=(0.0, 0.0, 0.0), play=play, on_transport=False,
                                     gossip=None, emit=Mock(), gossip_hello=Mock(), gossip_select=Mock(),
                                     select_faction=Mock())

    def _menu(self, text, **overrides):
        option = dict(id=4, text=text, money=0, coded=False)
        option.update(overrides)
        self.world.gossip = {"guid": self.master.guid, "menu": 13726, "options": [option]}

    def _result(self):
        event = self.world.emit.call_args
        self.assertEqual(event.args, ("faction_selection_result",))
        return json.loads(event.kwargs["data"])

    def test_waits_for_the_native_prompt_then_confirms_race_and_map(self):
        world = self.world
        world.gossip_hello.side_effect = lambda _: self._menu(pandaren.PROMPT_OPTION)
        world.gossip_select.side_effect = lambda *_: self.selection.receive(world, b"")

        def select(choice):
            self.assertEqual(choice, 1)
            world.char_race, world.map_id = 25, 0
            world.play.cross_map_arrival = {"map_id": 0, "position": (-8960.02, 516.1, 96.36)}

        world.select_faction.side_effect = select
        self.selection.execute(world, ["alliance"])
        self.assertEqual(self._result()["status"], "confirmed")
        world.gossip_select.assert_called_once_with(4, 17, 13726)
        world.select_faction.assert_called_once_with(1)
        self.selection.execute(world, ["horde"])
        self.assertEqual(self._result()["status"], "not_neutral")
        world.select_faction.assert_called_once()

    def test_requires_quest_and_server_prompt_before_sending_choice(self):
        world = self.world
        world.play.quest_status.return_value = "none"
        self.selection.execute(world, ["horde"])
        self.assertEqual(self._result()["status"], "quest_required")
        world.play.quest_status.return_value = "incomplete"
        world.gossip_hello.side_effect = lambda _: self._menu(pandaren.PROMPT_OPTION)
        self.selection.execute(world, ["horde"])
        self.assertEqual(self._result()["status"], "prompt_unconfirmed")
        world.select_faction.assert_not_called()

    def test_script_binding_here_exports_only_race_appropriate_dialogue(self):
        def sql(table, fields):
            values = [json.dumps(value).replace('"', "'") if isinstance(value, str) else str(value) for value in fields]
            return f"INSERT INTO {table} VALUES ({','.join(values)});".encode()

        template = [0] * 82
        template[0], template[8], template[12], template[60], template[80] = (
            56013, "Spirit of Master Shang Xi", 13726, "SmartAI", "npc_shang_xi_choose_faction")
        spawn = [0] * 30
        spawn[0], spawn[1], spawn[2], spawn[5], spawn[11], spawn[27] = 11, 56013, 860, 1, 20.0, ""
        disabled = spawn.copy()
        disabled[0], disabled[5] = 12, 0
        rows = export_gossip_portals([sql("creature_template", template), sql("creature", spawn),
                                    sql("creature", disabled)])
        routes = tuple(load_gossip_portals(rows, ()))
        catalog = SimpleNamespace(travel_portals=routes, transport_routes=())
        self.assertEqual({(route.spawn_id, route.required_race) for route in routes}, {(11, 25), (11, 26)})
        self.assertEqual(travel.available_edges(catalog, 24), [])
        self.assertEqual([route.target_map for route in travel.available_edges(catalog, 26)], [1])

    def test_travel_uses_actual_dynamic_option_id_and_still_rejects_payment(self):
        row = {"source_kind": "unit", "spawn_id": 11, "entry": 56013, "name": "Master", "map_id": 860,
               "required_race": 26, "entrance": (0, 0, 0), "choices": [(None, "I would like to go to Orgrimmar")],
               "targets": [{"target_map": 1, "destination": (20, 30, 40), "spell_effect": None}]}
        route, = load_gossip_portals([row], ())
        world = self.world
        world.gossip_hello.side_effect = lambda _: self._menu("I would like to go to Orgrimmar", money=2)
        ticket = travel._cross_gossip(world, route, lambda: 25)
        self.assertEqual(ticket["status"], "gossip_option_unavailable")
        world.gossip_select.assert_not_called()

        def crossed(*_):
            world.map_id = 1
            world.play.cross_map_arrival = {"map_id": 1, "position": route.destination}
        world.gossip_hello.side_effect = lambda _: self._menu("I would like to go to Orgrimmar", id=9)
        world.gossip_select.side_effect = crossed
        self.assertEqual(travel._cross_gossip(world, route, lambda: 25)["status"], "arrived")
        world.gossip_select.assert_called_once_with(9, 17, 13726)
