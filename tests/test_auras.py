import json
import struct
import time
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable


class AuraTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, self.other = cli.player_guid(3), cli.player_guid(5)
        w.unit_focus_guid = self.other
        w.group_members = {"ally": self.other}
        w.play.objs = {g: cli.TrackedObject(g, 4) for g in (w.char_guid, self.other)}
        w.client_catalog = Mock()
        w.client_catalog.lookup.side_effect = lambda kind, spell: {"name": f"Spell {spell}"}
        w.client_catalog.spell_dispel_type.side_effect = {1978: 4, 19740: 1, 6673: 0}.get
        w.emit, w.send_packet = Mock(), Mock()
        self.slots = w.play.combat.auras[self.other] = {}

    def put(self, slot, spell=1978, positive=False, own=True):
        self.slots[slot] = (time.monotonic(), {"flags": 2 if positive else 16, "spell_id": spell,
                             "caster_guid": str(self.world.char_guid if own else self.other), "remaining_ms": 0})

    def read(self, args=""):
        cli.run_verb(self.world, None, "auras " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_named_filters_caster_and_zero_remaining_require_removal(self):
        self.put(2, 19740, True, False)
        self.put(3)
        self.put(5, 6673, True)
        self.assertEqual(self.read()["status"], "not_observed")
        row, = self.read("@focus harmful dispel=poison mine")["auras"]
        self.assertEqual((row["slot"], row["name"], row["kind"], row["remaining_ms"]), (3, "Spell 1978", "harmful", 0))
        self.assertTrue(row["mine"])
        self.assertEqual(len(self.read("Ally helpful")["auras"]), 2)
        self.assertEqual(self.read("Ally helpful mine")["auras"][0]["dispel"], "none")
        self.assertEqual(self.read("Ally spell=19740")["auras"][0]["dispel"], "magic")
        self.world.play.combat.complete_auras.add(self.other)
        self.assertEqual(self.read("Ally dispel=magic mine")["status"], "absent")
        self.world.send_packet.assert_not_called()

    def test_wait_for_gain_disappearance_or_loss_of_view(self):
        w = self.world

        def arrive(condition, timeout, **kwargs):
            self.assertFalse(condition())
            self.put(4)
            self.assertTrue(condition())

        def leave(condition, timeout, **kwargs):
            self.assertFalse(condition())
            self.slots.clear()
            self.assertTrue(condition())

        w.play._wait = Mock(return_value=False)
        self.assertEqual(self.read("@focus wait-gone=3")["status"], "timed_out")
        w.play._wait.side_effect = arrive
        self.assertEqual(self.read("@focus spell=1978 wait=4")["status"], "observed")
        w.play._wait.side_effect = leave
        self.assertEqual(self.read("@focus spell=1978 wait-gone=3")["status"], "absent")
        w.play._wait.side_effect = lambda *a, **kw: w.play._forget(self.other)
        self.assertEqual(self.read("@focus wait=2")["status"], "left_view")

    def test_unknown_metadata_does_not_turn_into_confirmed_absence(self):
        self.world.play.combat.complete_auras.add(self.other)
        self.put(1, 23)
        self.world.client_catalog.lookup.side_effect = FileNotFoundError()
        self.assertIsNone(self.read("Ally")["auras"][0]["name"])
        row = self.read("Ally dispel=magic")
        self.assertEqual((row["unknown_dispel_count"], row["status"]), (1, "data_unavailable"))
        for args in ("Ally helpful harmful", "Ally mine mine", "spell=0", "wait=0", "wait-gone=nan",
                     "wait=inf", "dispel=bad", "Ally wait=2 wait-gone=3", "Ally bad", "1234"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.read(args)

    def test_category_join_preserves_zero_and_missing_links(self):
        catalog = ClientCatalog()
        spells = b"".join(struct.pack("<I48xI44x", spell, key) for spell, key in ((1978, 7), (2, 0), (3, 1)))
        categories = struct.pack("<I16xI16x", 7, 4)
        for kind, columns, data in (("spell", 25, spells), ("spell-categories", 10, categories)):
            size = columns * 4
            header = struct.pack("<4s4I", b"WDBC", len(data) // size, columns, size, 0)
            catalog.tables[kind] = ClientTable(header + data), "mock"
        self.assertEqual([catalog.spell_dispel_type(i) for i in (1978, 2, 3, 99)], [4, 0, None, None])
