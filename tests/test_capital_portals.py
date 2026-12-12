from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameobject_portals import export_objects
from wowcli.gameplay import travel
from wowcli.portal_data import _gameobject_portals


def sql(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def portal(entry, source, spell, target, quest, *, status=6):
    template, spawn = [0] * 50, [0] * 22
    template[0], template[1], template[3], template[14], template[48] = entry, 22, "Portal", spell, ""
    spawn[:3], spawn[9:12], spawn[20] = [71, entry, source], (3, 0, 0), ""
    rows = [sql("gameobject_template", template), sql("gameobject", spawn),
            sql("spell_target_position", [spell, 0, target, 800, 500, 5, 0])]
    if quest is not None:
        rows.append(sql("object_visibility_state", ["GameObject", entry, quest, status]))
    return rows


def realm_spell(spell, effect=5, unit=25, dest=17, index=0):
    return [sql("spell_dbc", [spell] + [0] * 10),
            sql("spelleffect_dbc", [1, effect] + [0] * 19 + [unit, dest, spell, index, 0])]


class CapitalPortalTests(unittest.TestCase):
    def test_each_capital_checks_its_own_source_destination_and_faction(self):
        for entry, source, spell, target, quest in (
            (207686, 1, 82621, 0, 28717), (207694, 0, 85545, 0, 28716),
            (207687, 1, 94564, 1, 28557), (207695, 0, 94564, 1, 28558),
            (207688, 1, 94565, 1, 25316), (207692, 0, 94565, 1, 25316),
            (207689, 1, 84513, 646, 27123), (207693, 0, 84515, 646, 27123),
        ):
            with self.subTest(entry=entry):
                rows = export_objects(portal(entry, source, spell, target, quest))
                gate, = _gameobject_portals(rows, {(spell, 0)})
                self.assertEqual((gate.source_map, gate.target_map, gate.required_quest), (source, target, quest))
                self.assertEqual(gate.required_faction, "horde" if source else "alliance")
                self.assertEqual(gate.quest_states, ("rewarded",))
                self.assertEqual(list(_gameobject_portals(rows, ())), [])
                self.assertEqual(export_objects(portal(entry, 1 - source, spell, target, quest)), [])
                self.assertEqual(export_objects(portal(entry, source, spell, 530, quest)), [])

    def test_return_gates_use_realm_spells_and_the_destination_faction(self):
        for entry, source, spell, target in (
            (205272, 646, 84505, 0), (205273, 646, 84506, 1),
            (209080, 1, 84505, 0), (209081, 1, 84506, 1), (209081, 940, 84506, 1),
        ):
            with self.subTest(entry=entry, source=source):
                records = portal(entry, source, spell, target, None)
                rows = export_objects(records + realm_spell(spell))
                gate, = _gameobject_portals(rows, ())
                self.assertIsNone(gate.required_quest)
                self.assertEqual((gate.source_map, gate.target_map, gate.spell_id), (source, target, spell))
                catalog = SimpleNamespace(travel_portals=[gate], transport_routes=())
                for race, capital in ((1, 0), (2, 1)):
                    actual = travel.available_edges(catalog, race, include_same_map=True)
                    self.assertEqual(actual, [gate] if target == capital else [])
                self.assertEqual(export_objects(records), [])
                self.assertEqual(export_objects(records + realm_spell(spell, dest=0)), [])
                self.assertEqual(list(_gameobject_portals([dict(rows[0], server_teleport=False)], ())), [])

    def test_return_gate_rejects_unknown_maps_spells_or_visibility(self):
        for source, spell, target, quest in ((530, 84506, 1, None), (1, 84505, 1, None),
                                             (940, 84506, 0, None), (1, 84506, 1, 944)):
            with self.subTest(source=source, spell=spell, target=target, quest=quest):
                records = portal(209081, source, spell, target, quest)
                self.assertEqual(export_objects(records + realm_spell(spell)), [])

    def test_vashjir_requires_the_realm_teleport_effect_and_matching_device(self):
        for entry, source, spell, quest in ((207690, 1, 90244, 25924), (207691, 0, 90245, 14482)):
            records = portal(entry, source, spell, 0, quest)
            definition, effect = realm_spell(spell)
            rows = export_objects([*records, definition, effect])
            gate, = _gameobject_portals(rows, ())
            self.assertEqual((gate.spell_id, gate.required_quest), (spell, quest))
            self.assertEqual(gate.required_faction, "horde" if source else "alliance")
            for missing in ([], [definition], [effect], realm_spell(spell, dest=0),
                            realm_spell(spell, index=1), realm_spell(spell, effect=77)):
                self.assertEqual(export_objects(records + missing), [])
            for bad in (dict(server_teleport=False), dict(entry=9999), dict(map_id=1 - source)):
                self.assertEqual(list(_gameobject_portals([dict(rows[0], **bad)], ())), [])

    def test_unknown_or_conflicting_visibility_does_not_create_a_gate(self):
        lines = portal(207695, 0, 94564, 1, 28558)
        self.assertEqual(export_objects(lines[:-1]), [])
        self.assertEqual(export_objects(portal(207695, 0, 94564, 1, 28558, status=1)), [])
        self.assertEqual(export_objects(portal(207695, 0, 94564, 1, 28557)), [])
        self.assertEqual(export_objects(lines + [sql("object_visibility_state", ["GameObject", 207695, 9, 6])]), [])

    def test_uldum_requires_turn_in_even_when_a_previous_export_has_no_quest_fields(self):
        rows = export_objects(portal(207695, 0, 94564, 1, 28558))
        gate, = _gameobject_portals(rows, {(94564, 0)})
        world = SimpleNamespace(play=Mock(), quest_progress=Mock(), map_id=0, pos=(0, 0, 0))
        world.quest_progress.completed.return_value = False
        for state in ("none", "incomplete", "complete"):
            world.play.quest_status.return_value = state
            result = travel.follow_route(world, [gate], 1, gate.destination, travel.TravelDeadline(5))
            self.assertEqual((result["status"], result["quest_status"]), ("quest_required", state))
            self.assertEqual(result["blocked_leg"]["required_quest_id"], 28558)
        world.play.walk_to.assert_not_called()
        world.play.quest_status.return_value = "rewarded"
        self.assertFalse(travel._missing_quests(world, gate))
