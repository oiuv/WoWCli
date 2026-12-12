import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameobject_portals import export_objects
from wowcli.gameplay import travel
from wowcli.portal_data import FILENAME


def sql(table, fields):
    return f"INSERT INTO {table} VALUES ({','.join(map(repr, fields))});".encode()


def objects(entry, source, cast, teleport, target, *, party=0, script="", kind=22):
    template, spawn = [0] * 50, [0] * 22
    template[0], template[1], template[3], template[48] = entry, kind, "Portal", script
    template[14 if kind == 22 else 24], template[16] = cast, party
    spawn[:3], spawn[9:12], spawn[20] = [92, entry, source], (10, 0, 0), ""
    return export_objects([sql("gameobject_template", template), sql("gameobject", spawn),
                           sql("spell_target_position", [teleport, 0, target, 500, 50, 5, 0])])


def load(rows, cast, teleport, *, difficulty=0, unit=25, effect=140, landing_effect=5, index=0):
    first, second = [0] * 30, [0] * 30
    first[:3] = 1, difficulty, effect
    first[23], first[25], first[27], first[28] = teleport, unit, cast, index
    second[:3] = 2, 0, landing_effect
    second[25:28] = 1, 17, teleport
    table = ClientTable(struct.pack("<4s4I60I", b"WDBC", 2, 30, 120, 0, *first, *second))
    with TemporaryDirectory() as root:
        data = {"build": 18414, "portals": [], "gameobjects": rows}
        (Path(root) / FILENAME).write_text(json.dumps(data), encoding="utf-8")
        catalog = ClientCatalog(root)
        catalog.tables["spell-effects"] = table, "SpellEffect.dbc"
        return catalog.travel_portals


class ForcedPortalTests(unittest.TestCase):
    def test_shanze_dao_joins_both_effects_and_reports_each_spell(self):
        for entry, cast, teleport in ((212558, 122716, 122717), (212634, 122727, 122726)):
            rows = objects(entry, 870, cast, teleport, 870)
            portal, = load(rows, cast, teleport)
            leg = travel.describe_leg(portal)
            self.assertEqual((leg["spell_id"], leg["teleport_spell_id"]), (cast, teleport))
            self.assertEqual(portal.destination, (500, 50, 5))
            self.assertEqual(travel.plan_route([portal], 870, (0, 0, 0), 870, portal.destination), [portal])

    def test_unrelated_or_incomplete_spell_sequences_are_not_routes(self):
        params = 212558, 870, 122716, 122717, 870
        rows = objects(*params)
        for options in (dict(unit=1), dict(difficulty=2), dict(effect=77), dict(landing_effect=77), dict(index=1)):
            self.assertEqual(load(rows, 122716, 122717, **options), [])
        self.assertEqual(load(rows, 122716, 999), [])
        self.assertEqual(load([dict(rows[0], teleport_spell_id=999)], 122716, 999), [])
        self.assertEqual(load([dict(rows[0], entry=99)], 122716, 122717), [])
        for options in (dict(kind=10), dict(party=1), dict(script="other")):
            self.assertEqual(objects(*params, **options), [])
        self.assertEqual(objects(212558, 870, 122716, 122717, 1), [])
        self.assertEqual(objects(212558, 870, 122727, 122717, 870), [])
