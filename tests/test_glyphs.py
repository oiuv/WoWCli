import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import glyphs, talents


def table(columns, rows):
    bodies = []
    for row in rows:
        bodies.append(struct.pack(f"<{columns}I", *(row.get(i, 0) for i in range(columns))))
    data = struct.pack("<4s4I", b"WDBC", len(rows), columns, columns * 4, 1)
    return ClientTable(data + b"".join(bodies) + b"\0"), "test"


def glyph_catalog():
    catalog = ClientCatalog()
    catalog.tables.update({
        "glyph-slot": table(3, [{0: 22, 1: 1}, {0: 21, 1: 0}]),
        "glyph": table(4, [{0: 485, 1: 58097}, {0: 486, 1: 58099, 2: 1}]),
        "spell-effects": table(30, [
            {0: 1, 2: 74, 13: 485, 27: 58278}, {0: 2, 2: 74, 13: 486, 27: 58279},
            {0: 3, 2: 74, 27: 111621}, {0: 4, 1: 1, 2: 74, 13: 486, 27: 42},
            {0: 5, 2: 74, 13: 999, 27: 43}, {0: 6, 2: 5, 13: 485, 27: 44}]),
        "spell": table(25, [{0: 58278}, {0: 58279}]),
        "item": table(134, [
            {0: 43397, 11: 1, 14: 25, 69: 483, 70: 58278, 75: 6},
            {0: 43398, 11: 1, 14: 25, 69: 483, 70: 58279, 75: 6},
            {0: 6948, 70: 58278}, {0: 999, 69: 483, 70: 111621, 75: 6}]),
    })
    return catalog


class GlyphTests(unittest.TestCase):
    def setUp(self):
        self.bags = [(255, 23, 333, 6948, 1), (255, 24, 123, 43397, 2)]
        self.fields = {1: 90, 10: 22, 11: 21, 16: 3}
        player = SimpleNamespace(u32=lambda i: self.fields.get(i, 0))
        self.play = SimpleNamespace(
            talent_layout=talents.TalentLayout(1, (talents.TalentGroup(72, (), (0,) * 6),
                                                   talents.TalentGroup(71, (), (486,) + (0,) * 5))),
            me=lambda: player, known_spells={58279, 111621}, spellbook_seen=True, char_class=1,
            inventory=lambda: self.bags, item_count=lambda entry: sum(i[4] for i in self.bags if i[3] == entry),
            is_dead=lambda: False, in_combat=lambda: False, _wait=lambda cond, timeout: cond())
        self.world = SimpleNamespace(client_catalog=glyph_catalog(), play=self.play, emit=Mock())

    def invoke(self, verb, *args):
        glyphs.execute(self.world, verb, args, 1, 10, 16)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_slots_use_server_order_and_active_group(self):
        catalog = self.world.client_catalog
        self.assertEqual(set(catalog.glyph_applications), {58278, 58279})
        self.assertIsNone(catalog.glyph_item(999))
        state = self.invoke("glyphs")
        self.assertEqual(state["active_group"], 1)
        self.assertEqual([s["type"] for s in state["slots"][:2]], ["minor", "major"])
        self.assertEqual([s["unlocked"] for s in state["slots"]], [True, True, False, False, False, False])
        self.assertEqual([(r["spell_id"], r["applied_slot"]) for r in state["known"]], [(58279, 0)])
        self.assertEqual([(r["item_id"], r["count"]) for r in state["items"]], [(43397, 2)])

    @patch.object(glyphs.item_use, "confirm")
    def test_only_teach_an_eligible_unknown_glyph(self, use):
        self.assertEqual(self.invoke("glyph-learn", "6948")["status"], "not_carried_glyph")
        self.play.char_class = 3
        self.assertEqual(self.invoke("glyph-learn", "43397")["status"], "wrong_class")
        self.play.char_class = 1
        self.fields[1] = 20
        self.assertEqual(self.invoke("glyph-learn", "43397")["status"], "level_required")
        self.fields[1] = 90
        self.play.known_spells.add(58278)
        self.assertEqual(self.invoke("glyph-learn", "43397")["status"], "already_known")
        use.assert_not_called()

    @patch.object(glyphs.item_use, "confirm")
    def test_learning_requires_both_the_spell_and_one_item_consumed(self, use):
        use.return_value = {"status": "executed", "spell_id": 483}
        self.assertEqual(self.invoke("glyph-learn", "43397")["status"], "unconfirmed")

        def reply(*args, **kwargs):
            self.play.known_spells.add(58278)
            self.bags[1] = (255, 24, 123, 43397, 1)
            return {"status": "executed", "spell_id": 483}

        use.side_effect = reply
        result = self.invoke("glyph-learn", "43397")
        self.assertEqual((result["status"], result["spell_id"], result["remaining"]), ("learned", 58278, 1))
        use.assert_called_with(self.world, 255, 24, 123, 43397, timeout=10.0)
