from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import item_limits, socket_limits


class SocketLimitTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Mock()
        self.catalog.lookup.return_value = {"maximum": 1}
        self.records = {11: SimpleNamespace(flags=0, limit_category_id=148),
                        12: SimpleNamespace(flags=0, limit_category_id=148),
                        13: SimpleNamespace(flags=item_limits.UNIQUE_EQUIPPED, limit_category_id=0),
                        14: SimpleNamespace(flags=0, limit_category_id=0)}

    def check(self, target, other, worn=True):
        return socket_limits.evaluate(self.catalog, self.records, [target[1]], target, other, worn=worn)

    def test_category_and_unique_conflicts_have_distinct_scopes(self):
        for first, second, code in ((11, 12, 75), (13, 13, 67)):
            with self.subTest(gem=first):
                result = self.check({1: first, 3: second}, {})
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["checks"][0]["reason_code"], 76)
                result = self.check({1: first}, {6: [14, second]})
                self.assertEqual(result["checks"][0]["reason_code"], code)
                self.assertEqual(result["checks"][0]["other_slots"], ["legs"])
                result = self.check({1: first}, {6: [14, second]}, worn=False)
                self.assertEqual((result["scope"], result["status"]), ("item", "clear"))

    def test_unknowns_never_hide_an_observed_conflict(self):
        self.assertEqual(self.check({1: 11}, {6: [999]})["status"], "unknown")
        self.assertEqual(self.check({1: 11, 2: 0}, {})["status"], "unknown")
        self.assertEqual(self.check({1: 11}, {6: [0, 12]})["status"], "blocked")
        self.catalog.lookup.return_value = None
        self.assertEqual(self.check({1: 11, 2: 12}, {})["status"], "unknown")
        self.assertEqual(self.check({1: 14}, {6: [0]})["checks"], [])

    def test_replacement_excludes_old_target_and_counts_all_other_gems_in_the_same_slot(self):
        character = SimpleNamespace(u64=lambda field: {108: 62, 112: 61}.get(field, 0))
        play = SimpleNamespace(me=lambda: character, objs={61: SimpleNamespace(entry=14),
                                                           62: SimpleNamespace(entry=14)})
        world = SimpleNamespace(play=play, client_catalog=self.catalog)
        templates = SimpleNamespace(records=self.records, fetch=Mock())
        rows = [{"socket": 1, "action": "replace", "gem_entry": 11, "consume_guid": "88"}]
        read = Mock(return_value=[11, 12])
        self.catalog.lookup.return_value = {"maximum": 2}
        result = socket_limits.preview(world, templates, None, 100, 62, rows, read)
        self.assertEqual(result["checks"][0]["other_slots"], ["legs", "legs"])
        self.assertEqual(result["status"], "blocked")
        read.assert_called_once_with(play.objs[61])
        self.catalog.lookup.return_value = {"maximum": 3}
        self.assertEqual(socket_limits.preview(world, templates, None, 100, 62, rows, read)["status"], "clear")
        templates.fetch.assert_not_called()
