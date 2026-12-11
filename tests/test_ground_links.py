from types import SimpleNamespace
import unittest

from wowcli.gameplay import ground_links


class GroundLinksTests(unittest.TestCase):
    def test_route_chains_the_horde_exit_and_coldtooth_entrance(self):
        gate, mine = ground_links._ALTERAC_LINKS
        start = (-1437.67, -610.089, 51.162)
        target = (-848.9, -92.9, 68.6)
        components = ({start, gate.a}, {gate.b, mine.a}, {mine.b, target})

        def query_path(_map_id, a, b):
            reachable = any(a in component and b in component for component in components)
            return {"ok": True, "length": 10.0, "partial": not reachable}

        terrain = SimpleNamespace(query_path=query_path)
        self.assertEqual(ground_links._route(terrain, 30, start, target),
                         ((gate, gate.a, gate.b), (mine, mine.a, mine.b)))
        self.assertEqual(ground_links._route(terrain, 30, target, start),
                         ((mine, mine.b, mine.a), (gate, gate.b, gate.a)))

    def test_opening_alliance_gate_does_not_release_the_horde_link(self):
        gate = ground_links._ALTERAC_LINKS[0].gate
        alliance = SimpleNamespace(kind="go", entry=180424, position=lambda: (780.487, -493.024, 99.9553),
                                   u32=lambda _field, _default: 0)
        horde = SimpleNamespace(kind="go", entry=180424, position=lambda: gate[1],
                                u32=lambda _field, _default: 1)
        world = SimpleNamespace(play=SimpleNamespace(objs={1: alliance, 2: horde}))
        self.assertFalse(ground_links._gate_open(world, gate, 0x12))
        horde.u32 = lambda _field, _default: 0
        self.assertTrue(ground_links._gate_open(world, gate, 0x12))
