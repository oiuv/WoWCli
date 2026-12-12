import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import portal_visibility
from wowcli.creature_portals import export_creature_portals, load_creature_portals
from wowcli.gameplay import travel


def sql(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def spawn(entry, object_id, map_id, flags, user, spell, phase=1):
    template = [0] * 82
    template[0], template[8], template[80] = entry, "Portal", ""
    row = [0] * 30
    row[:7] = [object_id, entry, map_id, 0, 0, 1, phase]
    row[27] = ""
    return [sql("creature_template", template), sql("creature", row),
            sql("npc_spellclick_spells", [entry, spell, flags, user]),
            sql("spell_target_position", [spell, 0, map_id, 1000, 0, 0, 0])]


def player(statuses, known=True):
    play = SimpleNamespace(nearest=Mock(return_value=None), walk_to=Mock(), run_speed=lambda: 7,
                           nav_path=lambda a, b, **kw: ([a, b], "ok"),
                           quest_status=lambda quest: statuses.get(quest, "none"))
    progress = SimpleNamespace(completed=lambda quest: statuses.get(quest) == "rewarded" if known else None)
    return SimpleNamespace(pos=(0, 0, 0), map_id=0, play=play, quest_progress=progress)


class IcecrownGateTests(unittest.TestCase):
    def gates(self):
        rows = [sql("spell_area", [57675, area, 13141, 0, 0, 0, 2, 1, 64, 11])
                for area in (4506, 4593)]
        rows.append(sql("spell_area", [57674, 4506, 13086, 13141, 0, 0, 2, 1, 64, 11]))
        for entry, phase in ((30841, 1), (30850, 1), (30852, 128)):
            rows.extend(spawn(entry, entry, 571, 2, 1, 57897, phase))
        gates = export_creature_portals(rows)["spellclick"]
        for gate, x in zip(gates, (0, 200, 500)):
            gate["entrance"] = (x, 0, 0)
        return list(load_creature_portals(gates, "spellclick"))

    def test_shared_destination_uses_the_phase_even_when_another_gate_is_closer(self):
        east, west, early = self.gates()
        for status in ("none", "incomplete", "complete", "rewarded"):
            world = player({13086: "rewarded", 13141: status})
            world.map_id = 571
            world.pos = early.entrance if status == "rewarded" else east.entrance
            route = travel.plan_ground_route(world, [east, west, early], 571, early.destination)
            self.assertEqual(route, [west] if status == "rewarded" else [early])
            self.assertEqual(travel._route_failure(world, route, 571, early.destination), {})

    def test_all_locked_gates_explain_the_nearest_one_before_moving(self):
        gates = self.gates()
        world = player({})
        world.map_id = 571
        world.pos = gates[2].entrance
        result = travel.follow_route(world, gates, 571, gates[2].destination, travel.TravelDeadline(30))
        self.assertEqual(result["status"], "quest_required")
        self.assertEqual(result["blocked_leg"]["entry"], 30852)
        self.assertEqual(result["blocked_leg"]["quest_options"], [[
            {"quest_id": 13086, "allowed_states": ("rewarded",)},
            {"quest_id": 13141, "allowed_states": ("none", "complete", "incomplete")},
        ]])
        world.play.walk_to.assert_not_called()

    def test_unknown_phases_and_unrelated_click_rules_are_skipped(self):
        for flags, user, phase in ((1, 1, 128), (2, 0, 128), (2, 1, 1)):
            rows = spawn(30852, 42, 571, flags, user, 57897, phase)
            rows.append(sql("spell_area", [57674, 4506, 13086, 13141, 0, 0, 2, 1, 64, 11]))
            self.assertEqual(export_creature_portals(rows)["spellclick"], [])


class CraterPortalTests(unittest.TestCase):
    def export(self, entry, spell, area, flags=1, user=0):
        rows = spawn(entry, 12, 0, flags, user, spell)
        for quest, mask in ((27476, 66), (27483, 10)):
            rows.append(sql("spell_area", [85320, area, quest, 0, 0, 0, 2, 1, mask, 0]))
        data = export_creature_portals(rows)
        return list(load_creature_portals(data["spellclick"], "spellclick"))

    def test_each_portal_uses_its_own_area_and_click_spell(self):
        for entry, spell, area in ((45731, 85317, 130), (45732, 85318, 279)):
            portal, = self.export(entry, spell, area)
            self.assertEqual(portal.activation_spell, spell)
            self.assertEqual(travel.describe_leg(portal)["quest_options"], [
                [{"quest_id": 27476, "allowed_states": ("complete", "rewarded")}],
                [{"quest_id": 27483, "allowed_states": ("complete", "incomplete")}],
            ])
            self.assertEqual(self.export(entry, spell, 1), [])
            self.assertEqual(self.export(entry, spell, area, flags=2), [])
            self.assertEqual(self.export(entry, spell, area, user=1), [])

    def test_explicit_locked_target_explains_quests_and_never_walks(self):
        gates = self.export(45731, 85317, 130)
        world = player({})
        end = gates[0].destination
        result = travel.follow_route(world, gates, 0, end, travel.TravelDeadline(30))
        self.assertEqual(result["status"], "quest_required")
        self.assertEqual(result["blocked_leg"]["quest_options"][0][0]["quest_id"], 27476)
        world.play.walk_to.assert_not_called()
        self.assertEqual(travel.plan_ground_route(world, gates, 0, (1010, 0, 0)), [])

    def test_visibility_accepts_either_quest_or_a_visible_clickable_portal(self):
        gate, = self.export(45731, 85317, 130)
        for states in ({27476: "complete"}, {27476: "rewarded"}, {27483: "incomplete"}, {27483: "complete"}):
            self.assertFalse(travel._missing_quests(player(states), gate))
        self.assertTrue(travel._missing_quests(player({27476: "incomplete", 27483: "rewarded"}), gate))
        self.assertFalse(travel._missing_quests(player({}, known=False), gate))
        world = player({})
        world.play.nearest.return_value = object()
        self.assertFalse(travel._missing_quests(world, gate))

    def test_invalid_completion_masks_are_rejected(self):
        for rules in ([[]], [[(0, 2)]], [[(1, 0)]], [[(1, 256)]]):
            with self.assertRaises(ValueError):
                portal_visibility.load_rules(rules)
