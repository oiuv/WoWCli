import unittest
from types import SimpleNamespace

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import flight_routes
from wowcli.gameplay.services import NpcServices
from wowcli.packet import PacketGuid


class FlightRouteTests(unittest.TestCase):
    def test_uses_only_known_connections_and_prefers_cheapest_route(self):
        edges = [(1, 2, 30), (2, 4, 10), (1, 3, 0), (3, 4, 0), (1, 4, 80), (2, 1, 0)]
        self.assertEqual(flight_routes.cheapest_route(edges, [1, 2, 4], 1, 4), ([1, 2, 4], 40))
        self.assertIsNone(flight_routes.cheapest_route(edges, [1, 2, 4], 4, 1))
        self.assertIsNone(flight_routes.cheapest_route(edges, [1, 2], 1, 4))

    def test_equal_cost_prefers_fewer_legs_and_zero_cost_edges_can_connect(self):
        edges = [(1, 4, 10), (1, 2, 10), (2, 4, 0), (4, 6, 0)]
        self.assertEqual(flight_routes.cheapest_route(edges, [1, 2, 4, 6], 1, 6), ([1, 4, 6], 10))

    def test_ambiguous_destination_requests_an_explicit_name_or_id(self):
        nodes = [{"id": 580, "name": "North Camp"}, {"id": 581, "name": "South Camp"}]
        self.assertEqual(flight_routes.resolve_destination(nodes, "south camp"), 581)
        with self.assertRaisesRegex(ValueError, r"North Camp \(580\).+South Camp \(581\)"):
            flight_routes.resolve_destination(nodes, "camp")

    def test_express_packet_carries_flight_master_and_all_nodes_in_order(self):
        guid_value = 0xF130180C09593302
        payload = flight_routes.encode_express(BitWriter, guid_value, [589, 582, 2])
        r = ByteReader(payload)
        guid = PacketGuid()
        guid.masks(r, (6, 7))
        count = r.read_bits(22)
        guid.masks(r, (2, 0, 4, 3, 1, 5))
        guid.seqs(r, (2, 7, 1))
        self.assertEqual([r.read_u32() for _ in range(count)], [589, 582, 2])
        guid.seqs(r, (0, 5, 3, 6, 4))
        self.assertEqual(guid.value(), guid_value)
        self.assertEqual(r.remaining(), 0)

    def test_numeric_direct_request_stays_available_without_extracted_paths(self):
        def missing():
            raise FileNotFoundError("TaxiPath.dbc")

        world = SimpleNamespace(client_catalog=SimpleNamespace(lookup=lambda *args: None, taxi_edges=missing))
        menu = {"source": 589, "known_nodes": [589, 582]}
        services = NpcServices()
        with self.assertRaisesRegex(ValueError, "TaxiPath.dbc"):
            services.taxi_route(world, menu, "582")
        self.assertEqual(services.taxi_route(world, menu, "582", allow_direct=True)["path"], [589, 582])
