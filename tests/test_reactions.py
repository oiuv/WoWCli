import unittest
from types import SimpleNamespace

from wowcli.client_data import FactionTemplate
from wowcli.gameplay import reactions, world_view


FIELDS = reactions.Fields(1, 2, 3, 4, 5, 7)


def template(key, faction, *, flags=0, group=0, friendly=0, hostile=0, enemies=(), friends=()):
    return FactionTemplate(key, faction, flags, group, friendly, hostile, enemies, friends)


def unit(guid, faction, *, flags=0, flags2=0, player_flags=0, owner=0, kind="unit", x=2):
    fields = {1: faction, 2: flags, 3: flags2, 4: player_flags, 7: owner}
    return SimpleNamespace(guid=guid, fields=fields, kind=kind, entry=987, vehicle_id=None,
                           position=lambda: (x, 0, 0), alive=lambda: True, health=10, max_health=10,
                           u64=lambda field: fields.get(field, 0), u32=lambda field: fields.get(field, 0))


class ReactionTests(unittest.TestCase):
    def setUp(self):
        self.templates = {1: template(1, 1, group=1), 2: template(2, 88, group=2, hostile=1),
                          3: template(3, 89), 4: template(4, 90, flags=0x1000, friendly=1)}
        self.catalog = SimpleNamespace(faction_template=self.templates.get,
                                       lookup=lambda kind, key: {"reputation_index": 9 if key == 90 else -1})
        self.player = unit(0x0700000000000010, 1, flags=0x08, kind="player")
        self.state = {"rank": "Honored", "at_war": True}
        self.reputation = SimpleNamespace(reactions={}, for_faction=lambda world, faction: self.state)
        self.world = SimpleNamespace(play=SimpleNamespace(objs={self.player.guid: self.player}), pos=(0, 0, 0),
                                     map_id=0, char_guid=self.player.guid, group_members={}, client_catalog=self.catalog,
                                     reputation=self.reputation,
                                     quest_discovery=SimpleNamespace(template_names=lambda world, keys: {}))

    def describe(self, creature):
        return reactions.Reactions(self.world, FIELDS).describe(creature)

    def test_static_directional_reaction_and_attack_flags(self):
        got = self.describe(unit(44, 2, flags=0x02000100))
        self.assertEqual(got["toward_you"]["reaction"], "hostile")
        self.assertEqual(got["from_you"]["reaction"], "neutral")
        self.assertEqual(got["attack_restrictions"], ["immune_to_players", "not_selectable"])
        self.assertEqual(self.describe(unit(44, 3))["toward_you"]["reaction"], "neutral")

    def test_at_war_caps_npc_rank_and_changes_outgoing_reaction(self):
        npc = unit(45, 4, flags=0x08)
        got = self.describe(npc)
        self.assertEqual(got["toward_you"], {"reaction": "neutral", "source": "reputation", "rank": "Neutral"})
        self.assertEqual(got["from_you"]["reaction"], "hostile")
        self.state["at_war"] = False
        got = self.describe(npc)
        self.assertEqual(got["toward_you"]["rank"], "Honored")
        self.assertEqual(got["from_you"]["reaction"], "friendly")

    def test_forced_rank_precedes_the_contested_guard_rule(self):
        self.player.fields[4] = 0x100
        npc = unit(45, 4, flags=0x08)
        self.assertEqual(self.describe(npc)["toward_you"]["source"], "contested_guard")
        self.reputation.reactions[90] = 2
        got = self.describe(npc)
        self.assertEqual(got["toward_you"]["reaction"], "unfriendly")
        self.assertEqual(got["from_you"]["source"], "forced_reaction")

    def test_owned_and_other_player_controlled_units_use_different_sources(self):
        self.assertEqual(self.describe(unit(45, 2, owner=self.player.guid))["toward_you"]["source"], "owned")
        self.assertEqual(self.describe(unit(45, 2, owner=0x0700000000000050))["toward_you"]["reaction"], "unknown")
        self.assertEqual(self.describe(unit(45, 111))["toward_you"]["source"], "missing_template")

    def test_nearby_filters_before_the_display_limit(self):
        self.world.play.objs.update({
            45: unit(45, 3, x=1),
            46: unit(46, 2, x=2),
        })
        fields = world_view.UnitFields(8, 1, 9, FIELDS)
        result = world_view.nearby(self.world, fields, 10, limit=1, reaction="hostile")
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["objects"][0]["guid"], "46")
        self.assertEqual(result["objects"][0]["reaction"]["toward_you"]["reaction"], "hostile")
