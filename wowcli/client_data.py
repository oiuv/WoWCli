"""Read selected static tables from the extracted 5.4.8 client data."""

import argparse
from functools import cached_property, lru_cache
import json
import os
from pathlib import Path
import re
import struct
from typing import NamedTuple

from wowcli import archaeology_data, bonus_roll_data, encounter_data, journal_data, portal_data, profession_data, scenario_data, transport_data
from wowcli.gameobject_portals import QUEST_PORTALS
from wowcli.gameplay.area_triggers import AreaTrigger


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SPECIALIZATION_ROLES = {0: "tank", 1: "healer", 2: "damage"}
TABLES = {
    "spell": "Spell.dbc",
    "item": "Item-sparse.db2",
    "item-set": "ItemSet.dbc",
    "item-limit": "ItemLimitCategory.dbc",
    "pet": "BattlePetSpecies.db2",
    "taxi-node": "TaxiNodes.dbc",
    "skill": "SkillLine.dbc",
    "area": "AreaTable.dbc",
    "map": "Map.dbc",
    "difficulty": "Difficulty.dbc",
    "lfg-dungeon": "LfgDungeons.dbc",
    "achievement": "Achievement.dbc",
    "title": "CharTitles.dbc",
    "vignette": "Vignette.db2",
    "currency": "CurrencyTypes.dbc",
    "faction": "Faction.dbc",
    "battleground": "BattlemasterList.dbc",
    "item-extended-cost": "ItemExtendedCost.db2",
}
LINKED_TABLES = {
    "holidays": "Holidays.dbc",
    "holiday-name": "HolidayNames.dbc",
    "holiday-description": "HolidayDescriptions.dbc",
    "character-races": "ChrRaces.dbc",
    "cinematic-sequence": "CinematicSequences.dbc",
    "cinematic-camera": "CinematicCamera.dbc",
    "character-classes": "ChrClasses.dbc",
    "character-pairs": "CharBaseInfo.dbc",
    "area-trigger": "AreaTrigger.dbc",
    "world-map-area": "WorldMapArea.dbc",
    "world-map-overlay": "WorldMapOverlay.dbc",
    "bank-slot-prices": "BankBagSlotPrices.dbc",
    "research-site": "ResearchSite.dbc",
    "quest-poi-point": "QuestPOIPoint.dbc",
    "research-project": "ResearchProject.dbc",
    "research-branch": "ResearchBranch.dbc",
    "challenge-map": "MapChallengeMode.db2",
    "dungeon-encounter": "DungeonEncounter.dbc",
    "map-difficulty": "MapDifficulty.dbc",
    "item-base": "Item.db2",
    "durability-costs": "DurabilityCosts.dbc",
    "durability-quality": "DurabilityQuality.dbc",
    "faction-template": "FactionTemplate.dbc",
    "emote": "EmotesText.dbc",
    "emote-animation": "Emotes.dbc",
    "barber-style": "BarberShopStyle.dbc",
    "char-sections": "CharSections.dbc",
    "character-facial-hair": "CharacterFacialHairStyles.dbc",
    "barber-cost": "gtBarberShopCostBase.dbc",
    "criteria-tree": "CriteriaTree.dbc",
    "scenario": "Scenario.dbc",
    "scenario-step": "ScenarioStep.dbc",
    "taxi-path": "TaxiPath.dbc",
    "taxi-path-node": "TaxiPathNode.dbc",
    "transport-animation": "TransportAnimation.dbc",
    "vehicle": "Vehicle.dbc",
    "vehicle-seat": "VehicleSeat.dbc",
    "broadcast-text": "BroadcastText.db2",
    "lock": "Lock.dbc",
    "quest-v2": "QuestV2.dbc",
    "talent": "Talent.dbc",
    "glyph": "GlyphProperties.dbc",
    "glyph-slot": "GlyphSlot.dbc",
    "specialization": "ChrSpecialization.dbc",
    "specialization-spells": "SpecializationSpells.dbc",
    "spell-categories": "SpellCategories.dbc",
    "spell-category": "SpellCategory.dbc",
    "spell-misc": "SpellMisc.dbc",
    "spell-focus-objects": "SpellFocusObject.dbc",
    "spell-casting-requirements": "SpellCastingRequirements.dbc",
    "area-group": "AreaGroup.dbc",
    "spell-shapeshift": "SpellShapeshift.dbc",
    "shapeshift-forms": "SpellShapeshiftForm.dbc",
    "spell-aura-restrictions": "SpellAuraRestrictions.dbc",
    "spell-equipped-items": "SpellEquippedItems.dbc",
    "spell-targets": "SpellTargetRestrictions.dbc",
    "spell-range": "SpellRange.dbc",
    "spell-cast-times": "SpellCastTimes.dbc",
    "spell-duration": "SpellDuration.dbc",
    "spell-cooldowns": "SpellCooldowns.dbc",
    "skill-abilities": "SkillLineAbility.dbc",
    "spell-power": "SpellPower.dbc",
    "spell-rune-cost": "SpellRuneCost.dbc",
    "spell-class-options": "SpellClassOptions.dbc",
    "class-powers": "ChrClassesXPowerTypes.dbc",
    "spell-effects": "SpellEffect.dbc",
    "spell-interrupts": "SpellInterrupts.dbc",
    "spell-reagents": "SpellReagents.db2",
    "spell-totems": "SpellTotems.dbc",
    "summon-properties": "SummonProperties.dbc",
    "totem-category": "TotemCategory.dbc",
    "gem-properties": "GemProperties.dbc",
    "reforge": "ItemReforge.dbc",
    "item-upgrade": "ItemUpgrade.db2",
    "item-upgrade-ruleset": "RulesetItemUpgrade.db2",
    "price-quality": "ImportPriceQuality.dbc",
    "price-base": "ItemPriceBase.dbc",
    "price-armor": "ImportPriceArmor.dbc",
    "price-weapon": "ImportPriceWeapon.dbc",
    "price-shield": "ImportPriceShield.dbc",
    "price-class": "ItemClass.dbc",
    "item-random-properties": "ItemRandomProperties.dbc",
    "item-random-suffix": "ItemRandomSuffix.dbc",
    "item-enchantment": "SpellItemEnchantment.dbc",
    "enchantment-scaling": "gtSpellScaling.dbc",
    "pet-species-ability": "BattlePetSpeciesXAbility.db2",
    "pet-ability": "BattlePetAbility.db2",
    "pet-damage-mod": "gtBattlePetTypeDamageMod.dbc",
    "pet-ability-turn": "BattlePetAbilityTurn.db2",
    "pet-ability-effect": "BattlePetAbilityEffect.db2",
    "item-to-pet": "ItemToBattlePet.db2",
    **{name: layout[0] for name, layout in journal_data.TABLES.items()},
}
MOUNT_SKILL = 777
FOOD_DRINK_CLASS = (0, 5)
STANDING_INTERRUPTS_AURA = 0x00040000
RECOVERY_AURA_TYPES = {20: "health", 84: "health", 21: "mana", 85: "mana"}
SPELL_EFFECT_TRIGGER = {64, 142}
PERIODIC_TRIGGER_AURAS = {23, 227}
ITEM_CREATION_EFFECTS = {24, 157}
RECIPE_EFFECTS = ITEM_CREATION_EFFECTS | {53, 54, 59, 92, 156}


def default_data_dir():
    return Path(os.environ.get("WOWCLI_DATA") or os.environ.get("MOP_NAV_DATA") or PROJECT_ROOT / "data")


class ClientTable:
    def __init__(self, data, *, extra_record_bytes=0):
        magic, self.count, self.fields, self.record_size, strings_size = struct.unpack_from("<4s4I", data)
        self.data = data
        self.records_begin = 20
        if self.fields == 0 or self.record_size not in {self.fields * 4, self.fields * 4 + extra_record_bytes}:
            raise ValueError("expected a fixed-width 32-bit client data table")
        if magic == b"WDB2":
            _, build, _, first_id, last_id, _, copy_size = struct.unpack_from("<7I", data, 20)
            if build < 12880:
                raise ValueError("unsupported WDB2 header format")
            self.records_begin = 48
            if last_id:
                if last_id < first_id:
                    raise ValueError("invalid WDB2 index range")
                self.records_begin += 6 * (last_id - first_id + 1)
        elif magic == b"WDBC":
            copy_size = 0
        else:
            raise ValueError("expected WDBC or WDB2 header")
        self.strings_begin = self.records_begin + self.count * self.record_size
        self.strings_end = self.strings_begin + strings_size
        if self.strings_end + copy_size != len(data) or copy_size % 8:
            raise ValueError("inconsistent client table size")
        self.records = {
            struct.unpack_from("<I", data, offset)[0]: offset
            for offset in range(self.records_begin, self.strings_begin, self.record_size)
        }
        for offset in range(self.strings_end, len(data), 8):
            clone, source = struct.unpack_from("<2I", data, offset)
            if source in self.records:
                self.records[clone] = self.records[source]

    def number(self, row, column):
        return struct.unpack_from("<I", self.data, row + column * 4)[0]

    def signed_number(self, row, column):
        return struct.unpack_from("<i", self.data, row + column * 4)[0]

    def float(self, row, column):
        return struct.unpack_from("<f", self.data, row + column * 4)[0]

    def text(self, row, column):
        start = self.strings_begin + self.number(row, column)
        if start >= self.strings_end:
            raise ValueError("string offset is outside the client table")
        end = self.data.index(b"\x00", start, self.strings_end)
        return self.data[start:end].decode("utf-8", errors="replace")


class SpellControlLimits(NamedTuple):
    prevention: int
    usable_stunned: bool
    usable_confused: bool
    usable_feared: bool
    ignores_control: bool
    dispel_on_immunity: bool


class SpellFormLimits(NamedTuple):
    allowed: int
    excluded: int
    not_shifted: bool
    normal_allowed: bool
    stealth: bool


class SpellEquipment(NamedTuple):
    item_class: int
    subclass_mask: int
    inventory_mask: int
    main_hand: bool
    off_hand: bool
    target_item: bool


class RuneCost(NamedTuple):
    counts: tuple[int, int, int, int]
    runic_power_gain: int
    flags: tuple[int, ...]


class ConditionalCosts(NamedTuple):
    # RequiredAura -> resource data. The zero key is the unconditional fallback.
    by_aura: dict[int, tuple | None]


class ItemUpgradeRule(NamedTuple):
    path: int
    bonus: int
    previous: int
    currency_id: int
    raw_cost: int


class FactionTemplate(NamedTuple):
    template_id: int
    faction_id: int
    flags: int
    group_mask: int
    friendly_mask: int
    hostile_mask: int
    enemies: tuple[int, ...]
    friends: tuple[int, ...]

    def explicit_reaction(self, other):
        if other.faction_id:
            if other.faction_id in self.enemies:
                return "hostile"
            if other.faction_id in self.friends:
                return "friendly"
        return None

    def _friendly(self, other):
        explicit = self.explicit_reaction(other)
        if explicit is not None:
            return explicit == "friendly"
        return bool(self.friendly_mask & other.group_mask or self.group_mask & other.friendly_mask)

    def reaction_to(self, other):
        if self.template_id == other.template_id:
            return "friendly"
        explicit = self.explicit_reaction(other)
        if explicit == "hostile" or (explicit is None and self.hostile_mask & other.group_mask):
            return "hostile"
        if self._friendly(other) or other._friendly(self):
            return "friendly"
        return "hostile" if self.flags & 0x2000 else "neutral"


class ClientCatalog:
    def __init__(self, directory=None, locale=None):
        self.directory = Path(directory) if directory is not None else default_data_dir()
        self.locale = locale
        self.tables = {}

    def _table(self, kind):
        if kind not in self.tables:
            name = TABLES.get(kind) or LINKED_TABLES[kind]
            base = self.directory / "dbc"
            candidates = [base / self.locale / name] if self.locale else []
            candidates.extend((base / name, base / "enUS" / name))
            path = next((path for path in candidates if path.is_file()), None)
            if path is None:
                raise FileNotFoundError(f"{name} not found under {base}")
            # The extracted CriteriaTree rows can carry two extra words after the eight declared columns.
            # CharBaseInfo stores the last two fields as packed bytes with padding.
            tail = {"criteria-tree": 8, "character-pairs": -4}.get(kind, 0)
            table = ClientTable(path.read_bytes(), extra_record_bytes=tail)
            self.tables[kind] = table, path.relative_to(self.directory).as_posix()
        return self.tables[kind]

    @cached_property
    def titles_by_index(self):
        table, _ = self._table("title")
        return {table.number(row, 4): self.lookup("title", key) for key, row in table.records.items()}

    def cinematic_cameras(self, sequence_id):
        """Return the camera IDs and extracted asset names when available."""
        try:
            sequences, _ = self._table("cinematic-sequence")
            row = sequences.records.get(sequence_id)
            if row is None or sequences.fields != 10:
                return None
            ids = [camera for column in range(2, 10) if (camera := sequences.number(row, column))]
        except (OSError, ValueError, struct.error):
            return None

        try:
            cameras, _ = self._table("cinematic-camera")
        except (OSError, ValueError, struct.error):
            return [{"id": camera, "asset": None} for camera in ids]
        result = []
        for camera in ids:
            row = cameras.records.get(camera)
            try:
                asset = cameras.text(row, 1) if row is not None and cameras.fields == 7 else None
            except (ValueError, struct.error):
                asset = None
            result.append({"id": camera, "asset": asset})
        return result

    def holiday_text(self, holiday_id):
        """Resolve the independent name and description links in Holidays.dbc."""
        result = {"name": None, "description": None}
        try:
            holidays, _ = self._table("holidays")
            row = holidays.records.get(holiday_id)
            if row is None or holidays.fields != 55:
                return result
        except (OSError, ValueError, struct.error):
            return result
        for key, column in (("name", 49), ("description", 50)):
            link = holidays.number(row, column)
            if not link:
                continue
            try:
                table, _ = self._table("holiday-" + key)
                if link in table.records and table.fields == 2:
                    result[key] = table.text(table.records[link], 1) or None
            except (OSError, ValueError, struct.error):
                continue
        return result

    def character_data(self, kind):
        table, source = self._table("character-" + kind)
        if kind == "pairs":
            if table.fields != 3 or table.record_size != 8:
                raise ValueError("expected build 18414 CharBaseInfo.dbc")
            return {struct.unpack_from("<BB", table.data, row + 4) for row in table.records.values()}, source
        fields, column = {"races": (36, 14), "classes": (18, 3)}[kind]
        if table.fields != fields:
            raise ValueError("unexpected character table layout")
        return {i: table.text(row, column) for i, row in table.records.items()}, source

    @cached_property
    def zone_maps(self):
        """Index shared chart bounds and keep the overlay variants of phased zones."""
        table, source = self._table("world-map-area")
        if table.fields != 14:
            raise ValueError("expected the 14-column WorldMapArea.dbc from build 18414")
        areas = {}
        for map_area, row in table.records.items():
            zone = table.number(row, 2)
            if not zone:
                continue
            left, right, top, bottom = (table.float(row, col) for col in range(4, 8))
            if left == right or top == bottom:
                continue
            physical_map = table.number(row, 1)
            chart = areas.setdefault((zone, physical_map), {
                "id": zone, "map_id": physical_map, "world_map_area_id": map_area,
                "left": left, "right": right, "top": top, "bottom": bottom, "source": source, "chart_ids": [],
            })
            chart["chart_ids"].append(map_area)
        return areas

    @cached_property
    def zone_overlays(self):
        """Each revealable section of a chart can be linked to up to four areas."""
        table, _ = self._table("world-map-overlay")
        if table.fields != 16:
            raise ValueError("expected the 16-column WorldMapOverlay.dbc from build 18414")
        charts = {}
        for overlay, row in table.records.items():
            areas = []
            for col in range(2, 6):
                area = table.number(row, col)
                if not area:
                    break
                areas.append(area)
            if areas:
                charts.setdefault(table.number(row, 1), []).append((overlay, tuple(dict.fromkeys(areas))))
        return charts

    def bank_slot_price(self, number):
        table, _ = self._table("bank-slot-prices")
        if table.fields != 2:
            raise ValueError("expected two columns in BankBagSlotPrices.dbc")
        row = table.records.get(number)
        return table.number(row, 1) if row is not None else None

    def vehicle_seats(self, vehicle_id):
        vehicle, vehicle_source = self._table("vehicle")
        vehicle_row = vehicle.records.get(vehicle_id)
        if vehicle_row is None:
            return None
        seats, seat_source = self._table("vehicle-seat")
        if vehicle.fields < 15 or seats.fields < 2:
            raise ValueError("invalid build 18414 vehicle table layout")
        layout = []
        for index in range(8):
            seat_id = vehicle.number(vehicle_row, 7 + index)
            if not seat_id:
                continue
            seat_row = seats.records.get(seat_id)
            flags = seats.number(seat_row, 1) if seat_row is not None else None
            flags_b = seats.number(seat_row, 44) if seat_row is not None and seats.fields > 44 else None
            layout.append({"seat": index, "seat_id": seat_id, "flags": flags, "flags_b": flags_b})
        return layout, [vehicle_source, seat_source]

    @cached_property
    def archaeology_sites(self):
        sites, _ = self._table("research-site")
        points, _ = self._table("quest-poi-point")
        return archaeology_data.digsites(sites, points)

    @cached_property
    def archaeology_projects(self):
        projects, _ = self._table("research-project")
        branches, _ = self._table("research-branch")
        effects, _ = self._table("spell-effects")
        return archaeology_data.projects(projects, branches, effects)

    @cached_property
    def encounter_journal(self):
        return journal_data.EncounterJournal(self)

    @cached_property
    def dungeon_encounters(self):
        table, _ = self._table("dungeon-encounter")
        if table.fields != 9:
            raise ValueError("expected the nine-column DungeonEncounter.dbc from build 18414")
        encounters = {}
        for entry, row in table.records.items():
            key = (table.number(row, 1), table.signed_number(row, 2))
            index = table.number(row, 4)
            if index < 32:
                encounters.setdefault(key, {})[index] = (entry, table.text(row, 5))
        return encounters

    def dungeon_encounter_names(self, map_id, difficulty_id):
        shared = self.dungeon_encounters.get((map_id, 0), {})
        exact = self.dungeon_encounters.get((map_id, difficulty_id), {})
        return shared | exact

    @cached_property
    def map_difficulties(self):
        table, _ = self._table("map-difficulty")
        if table.fields != 7:
            raise ValueError("expected the seven-column MapDifficulty.dbc from build 18414")
        result = {}
        for row in table.records.values():
            result.setdefault(table.number(row, 1), set()).add(table.number(row, 2))
        return result

    @cached_property
    def encounter_credit_index(self):
        return encounter_data.load_credit_index(self.directory)

    @cached_property
    def bonus_roll_templates(self):
        return bonus_roll_data.load_templates(self.directory)

    @cached_property
    def _bonus_roll_triggers(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected the thirty-column SpellEffect.dbc from build 18414")
        triggers, rolls = {}, set()
        for row in effects.records.values():
            spell, effect = effects.number(row, 27), effects.number(row, 2)
            if effect == 6 and effects.number(row, 4) == 394:  # SPELL_AURA_BONUS_ROLL_TRIGGER
                triggers[spell] = effects.number(row, 23)
            elif effect == 189:  # SPELL_EFFECT_BONUS_ROLL
                rolls.add(spell)
        return {aura: roll for aura, roll in triggers.items() if roll in rolls}

    def bonus_roll_trigger(self, aura_id):
        try:
            return self._bonus_roll_triggers.get(aura_id)
        except (OSError, ValueError, struct.error):
            return None

    @cached_property
    def challenge_medal_times(self):
        table, _ = self._table("challenge-map")
        if table.fields != 10:
            raise ValueError("unexpected MapChallengeMode table layout")
        return {table.number(row, 1): {
            medal: table.number(row, column) * 1000
            for column, medal in enumerate(("bronze", "silver", "gold"), start=5)
        } for row in table.records.values()}

    @cached_property
    def reforge_rules(self):
        table, _ = self._table("reforge")
        if table.fields != 5:
            raise ValueError("expected the five-column ItemReforge.dbc from build 18414")
        return {entry: (table.number(row, 1), table.float(row, 2), table.number(row, 3), table.float(row, 4))
                for entry, row in table.records.items()}

    @cached_property
    def _faction_templates(self):
        table, _ = self._table("faction-template")
        if table.fields != 14:
            raise ValueError("expected the 14-column FactionTemplate.dbc from build 18414")
        return {key: FactionTemplate(key, *(table.number(row, i) for i in range(1, 6)),
                                    tuple(table.number(row, i) for i in range(6, 10)),
                                    tuple(table.number(row, i) for i in range(10, 14)))
                for key, row in table.records.items()}

    def faction_template(self, template_id):
        return self._faction_templates.get(template_id)

    def vendor_faction(self, template_id):
        template = self.faction_template(template_id)
        return template.faction_id if template is not None else None

    def faction_templates_friendly(self, first_id, second_id):
        return self.faction_templates_relation(first_id, second_id) == "friendly"

    def faction_templates_relation(self, first_id, second_id):
        """Describe the static relation between the two 18414 templates."""
        first, second = self.faction_template(first_id), self.faction_template(second_id)
        if first is None or second is None:
            return "unknown"
        if first_id == second_id:
            return "friendly"

        def reaction(left, right):
            explicit = left.explicit_reaction(right)
            if explicit is not None:
                return explicit
            if left.hostile_mask & right.group_mask:
                return "hostile"
            return "friendly" if left.friendly_mask & right.group_mask else "neutral"

        reactions = (reaction(first, second), reaction(second, first))
        return "hostile" if "hostile" in reactions else "friendly" if "friendly" in reactions else "unknown"

    def repair_factors(self, level, quality, item_class, subclass):
        costs, _ = self._table("durability-costs")
        qualities, _ = self._table("durability-quality")
        if costs.fields != 30 or qualities.fields != 2:
            raise ValueError("expected build 18414 durability tables")
        row = costs.records.get(level)
        factor = qualities.records.get(2 * (quality + 1))
        # ItemSubClassToDurabilityMultiplierId indexes weapons first, then armor.
        if item_class == 2 and 0 <= subclass < 21:
            index = subclass
        elif item_class == 4 and 0 <= subclass < 8:
            index = 21 + subclass
        else:
            return None
        if row is None or factor is None:
            return None
        return costs.number(row, 1 + index), qualities.float(factor, 1)

    def item_price_factor(self, kind, row_id, column):
        table, _ = self._table(kind)
        row = table.records.get(row_id)
        if row is None or column >= table.fields:
            raise ValueError(f"missing 18414 price data: {kind} entry {row_id}")
        return table.float(row, column)

    @cached_property
    def item_upgrade_rules(self):
        table, _ = self._table("item-upgrade")
        if table.fields != 6:
            raise ValueError("expected the six-column ItemUpgrade.db2 from build 18414")
        return {id_: ItemUpgradeRule(*(table.number(row, column) for column in range(1, 6)))
                for id_, row in table.records.items()}

    @cached_property
    def item_upgrade_roots(self):
        table, _ = self._table("item-upgrade-ruleset")
        if table.fields != 4:
            raise ValueError("expected the four-column RulesetItemUpgrade.db2 from build 18414")
        rules = self.item_upgrade_rules
        roots = {}
        for _, row in sorted(table.records.items()):
            if table.number(row, 1) != 1:
                continue
            id_ = table.number(row, 2)
            seen = set()
            while id_ in rules and rules[id_].previous and id_ not in seen:
                seen.add(id_)
                id_ = rules[id_].previous
            if id_ in rules and id_ not in seen:
                roots[table.number(row, 3)] = id_
        return roots

    def item_upgrade_bonus(self, upgrade_id):
        rule = self.item_upgrade_rules.get(upgrade_id)
        return rule.bonus if rule else None

    def reforge_random_stats(self, random_id, seed, enchantments):
        suffix = random_id < 0
        properties, _ = self._table("item-random-suffix" if suffix else "item-random-properties")
        enchants, _ = self._table("item-enchantment")
        row = properties.records.get(abs(random_id))
        if row is None:
            return {}
        start, count = (3, 5) if suffix else (2, 3)
        property_enchants = [properties.number(row, start + i) for i in range(count)]
        stats = {}
        for enchantment in enchantments:
            if not enchantment or enchantment not in property_enchants or enchantment not in enchants.records:
                continue
            prop_index = property_enchants.index(enchantment)
            effect = enchants.records[enchantment]
            amount = (properties.number(row, 8 + prop_index) * seed // 10000 if suffix
                      else enchants.signed_number(effect, 5 + prop_index))
            for i in range(3):
                if enchants.number(effect, 2 + i) == 5:  # ITEM_ENCHANTMENT_TYPE_STAT
                    stats.setdefault(enchants.number(effect, 8 + i), amount)
        return stats

    @cached_property
    def _socket_gem_colors(self):
        table, _ = self._table("gem-properties")
        if table.fields != 6:
            raise ValueError("expected the six-column GemProperties.dbc from build 18414")
        return {table.number(row, 1): table.number(row, 4) for row in table.records.values()
                if table.number(row, 1)}

    def socket_gem_color(self, enchantment_id):
        return self._socket_gem_colors.get(enchantment_id)

    def gem_properties(self, properties_id):
        table, _ = self._table("gem-properties")
        if table.fields != 6:
            raise ValueError("expected the six-column GemProperties.dbc from build 18414")
        row = table.records.get(properties_id)
        return (table.number(row, 1), table.number(row, 4)) if row is not None else None

    @cached_property
    def spell_enchantments(self):
        table, _ = self._table("spell-effects")
        if table.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        result = {}
        for row in table.records.values():
            effect = table.number(row, 2)
            if table.number(row, 1) == 0 and effect in (53, 54, 156):
                enchantment = table.signed_number(row, 13)
                if enchantment > 0:
                    spell = table.number(row, 27)
                    product = table.number(row, 11) if effect == 53 else 0
                    result.setdefault(spell, set()).add((effect, enchantment, product))
        return {spell: tuple(sorted(effects)) for spell, effects in result.items()}

    def enchantment_details(self, enchantment_id, level=None):
        table, _ = self._table("item-enchantment")
        if table.fields != 26:
            raise ValueError("expected the 26-column SpellItemEnchantment.dbc from build 18414")
        row = table.records.get(enchantment_id)
        if row is None:
            return None

        flags, cap = table.number(row, 13), table.number(row, 19)
        category = table.signed_number(row, 21)
        scaling = None
        effective_level = None
        if level is not None and category:
            effective_level = max(level, 1 if flags & 0x20 else 60)
            if cap:
                effective_level = min(cap, effective_level)
            group = 10 - category if category < 0 else category - 1  # MAX_CLASSES - 2 for negative IDs
            key = group * 100 + effective_level - 1
            factors, _ = self._table("enchantment-scaling")
            if factors.fields != 2:
                raise ValueError("expected the two-column gtSpellScaling.dbc from build 18414")
            factor_row = factors.records.get(key)
            if factor_row is not None:
                scaling = factors.float(factor_row, 1)

        effects = []
        amounts = {}
        for i in range(3):
            kind = table.number(row, 2 + i)
            if not kind:
                continue
            amount = table.number(row, 5 + i)
            reference = table.number(row, 8 + i)
            effect = {"index": i + 1, "type": kind, "amount": amount}
            if kind == 5:
                effect["stat_id"] = reference
            elif kind == 4:
                effect["school_id"] = reference
            elif kind in (1, 3, 7):
                effect["spell_id"] = reference
            if scaling is not None and (kind in (4, 5) or (kind == 3 and amount)):
                # The realm multiplies two floats and truncates that single-precision result.
                amount = int(struct.unpack("<f", struct.pack("<f", scaling * table.float(row, 23 + i)))[0])
                effect["amount"] = amount
                effect["scaling_level"] = effective_level
            effects.append(effect)
            if kind in (2, 3, 4, 5) and (amount or "scaling_level" in effect):
                amounts[i + 1] = amount

        template = table.text(row, 11)
        description = re.sub(r"\$k([1-3])", lambda match: str(amounts.get(int(match[1]), match[0])), template)
        return {"id": enchantment_id, "description": description, "template": template,
                "gem_entry": table.number(row, 14), "condition_id": table.number(row, 15),
                "skill_id": table.number(row, 16), "skill_rank": table.number(row, 17),
                "required_level": table.number(row, 18), "effects": effects}

    def socket_enchantment(self, enchantment_id, level=None):
        record = self.enchantment_details(enchantment_id, level)
        return (record["gem_entry"], record["description"]) if record is not None else None

    def emote_names(self):
        table, _ = self._table("emote")
        if table.fields != 19:
            raise ValueError("expected the 19-column EmotesText.dbc from build 18414")
        return {entry: table.text(row, 1).casefold() for entry, row in table.records.items()}

    def emote_animations(self):
        table, _ = self._table("emote-animation")
        if table.fields != 8:
            raise ValueError("expected the eight-column Emotes.dbc from build 18414")
        return {
            entry: {"id": entry, "name": table.text(row, 1),
                    "mode": "one_shot" if entry and table.number(row, 4) == 0 else "pose"}
            for entry, row in table.records.items()
        }

    def creation_appearance(self, race, gender, klass):
        sections, sections_source = self._table("char-sections")
        features, features_source = self._table("character-facial-hair")
        if sections.fields != 10 or features.fields != 9:
            raise ValueError("expected build 18414 character appearance tables")
        skins, faces, hair = set(), {}, {}
        for row in sections.records.values():
            if (sections.number(row, 1), sections.number(row, 2)) != (race, gender):
                continue
            kind, flags, style, color = (sections.number(row, column) for column in (3, 7, 8, 9))
            # Character creation uses player sections. Death knights also use their special textures.
            if not flags & 1 or (flags & 4 and klass != 6) or max(style, color) > 255:
                continue
            if kind == 0:
                skins.add(color)
            elif kind == 1:
                faces.setdefault(color, set()).add(style)
            elif kind == 3:
                hair.setdefault(style, set()).add(color)
        faces_by_skin = {skin: sorted(faces[skin]) for skin in sorted(skins & faces.keys())}
        if not faces_by_skin or not hair:
            raise ValueError("no playable appearance sections for this race and gender")
        facial_hair = sorted({features.number(row, 3) for row in features.records.values()
                              if (features.number(row, 1), features.number(row, 2)) == (race, gender)
                              and features.number(row, 3) <= 255})
        return {"faces_by_skin": faces_by_skin,
                "colors_by_hair_style": {style: sorted(hair[style]) for style in sorted(hair)},
                "facial_hair": facial_hair or [0],
                "sources": [sections_source, features_source]}

    def barber_options(self, race, gender):
        styles, _ = self._table("barber-style")
        sections, _ = self._table("char-sections")
        if styles.fields != 8 or sections.fields != 10:
            raise ValueError("expected build 18414 barber style and character section tables")
        colors = {}
        for row in sections.records.values():
            if (sections.number(row, 1), sections.number(row, 2), sections.number(row, 3)) == (race, gender, 3):
                value, color = sections.number(row, 8), sections.number(row, 9)
                if value <= 255 and color <= 255:
                    colors.setdefault(value, set()).add(color)
        names = {0: "hair", 2: "facial", 3: "skin"}
        options = {name: [] for name in names.values()}
        for entry, row in styles.records.items():
            kind = names.get(styles.number(row, 1))
            value = styles.number(row, 7)
            if kind and value <= 255 and (styles.number(row, 5), styles.number(row, 6)) == (race, gender):
                option = {"id": entry, "name": styles.text(row, 2), "value": value}
                if kind == "hair":
                    option["colors"] = sorted(colors.get(value, ()))
                options[kind].append(option)
        return options, colors

    def barber_cost(self, level):
        table, _ = self._table("barber-cost")
        if table.fields != 2 or not 1 <= level:
            raise ValueError("expected the build 18414 barber cost table and a positive character level")
        row = table.records.get(min(level, 100) - 1)
        if row is None:
            raise ValueError("barber price unavailable for this level")
        return table.float(row, 1)

    def battlegrounds(self):
        table, _ = self._table("battleground")
        return [self.lookup("battleground", entry) for entry in sorted(table.records)]

    def reputation_factions(self, race, class_id):
        table, _ = self._table("faction")
        if table.fields != 28:
            raise ValueError("expected the 28-column Faction.dbc from build 18414")
        race_mask = 1 << (race - 1) if race and 1 <= race <= 32 else 0
        class_mask = 1 << (class_id - 1) if class_id and 1 <= class_id <= 32 else 0
        factions = {}
        for faction, row in table.records.items():
            index = table.signed_number(row, 1)
            if index < 0:
                continue
            base = None
            if race_mask and class_mask:
                base = 0
                for slot in range(4):
                    races, classes = table.number(row, 2 + slot), table.number(row, 6 + slot)
                    if (races & race_mask or (not races and classes)) and (not classes or classes & class_mask):
                        base = table.signed_number(row, 10 + slot)
                        break
            factions[index] = {"faction_id": faction, "name": table.text(row, 23), "base_standing": base,
                               "lfg_bonus": bool(table.number(row, 26) & 1)}
        return factions

    @cached_property
    def _portal_effects(self):
        table, _ = self._table("spell-effects")
        if table.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        direct, scripted, forced = set(), set(), set()
        deliveries = {gate.cast_spell: gate for gate in QUEST_PORTALS.values()}
        delivery_effects = set()
        for row in table.records.values():
            effect = table.number(row, 2)
            if effect not in (3, 5, 77, 140) or table.number(row, 1) != 0:
                continue
            spell = table.number(row, 27)
            targets = table.number(row, 25), table.number(row, 26)
            if spell in deliveries:
                if targets == (25, 0):
                    delivery_effects.add((spell, table.number(row, 28), effect, table.number(row, 6)))
                continue
            if effect == 5 and 17 in targets:  # SPELL_EFFECT_TELEPORT_UNITS with TARGET_DEST_DB
                direct.add((spell, table.number(row, 28)))
            elif effect == 77 and 25 in targets:  # SCRIPT_EFFECT on the selected unit
                scripted.add((spell, table.number(row, 28)))
            elif effect == 140 and targets == (25, 0) and table.number(row, 28) == 0:
                forced.add((spell, table.number(row, 23)))
        for spell, gate in deliveries.items():
            # The two base points are a linked teleport and a quest ID.
            if ((spell, 0, 77, gate.teleport_spell) in delivery_effects
                    and (spell, 1, 3, gate.quest) in delivery_effects):
                scripted.add((spell, 0))
        return direct, scripted, forced

    @property
    def teleport_effects(self):
        return self._portal_effects[0]

    def _spell_flights(self, spells):
        try:
            effects, _ = self._table("spell-effects")
            nodes, _ = self._table("taxi-path-node")
            if effects.fields != 30:
                return {}
            # SPELL_EFFECT_SEND_TAXI targeting the caster, default difficulty.
            paths = {effects.number(row, 27): effects.number(row, 13) for row in effects.records.values()
                     if effects.number(row, 2) == 123 and effects.number(row, 1) == 0
                     and effects.number(row, 25) == 1 and effects.number(row, 27) in spells}
            points = transport_data.path_nodes(nodes, set(paths.values()))
        except (OSError, ValueError, struct.error):
            return {}
        return {spell: (path, points[path]) for spell, path in paths.items() if path in points}

    @cached_property
    def travel_portals(self):
        try:
            effects, scripts, forced = self._portal_effects
        except (OSError, ValueError, struct.error):
            effects, scripts, forced = set(), set(), set()
        try:
            triggers = self.area_triggers()
        except (OSError, ValueError, struct.error):
            triggers = []
        return portal_data.load_portals(self.directory, triggers, effects, self._spell_flights,
                                        script_effects=scripts, force_casts=forced)

    @cached_property
    def transport_routes(self):
        path = self.directory / transport_data.FILENAME
        if not path.is_file():
            return ()
        table, _ = self._table("taxi-path-node")
        try:
            animation, _ = self._table("transport-animation")
        except (OSError, ValueError, struct.error):
            animation = None
        return transport_data.load_routes(path, table, animation)

    @lru_cache(maxsize=8)
    def transport_track(self, path_id, speed, acceleration):
        table, _ = self._table("taxi-path-node")
        nodes = transport_data.path_nodes(table, {path_id}).get(path_id, ())
        return transport_data.build_track(nodes, speed, acceleration)

    def area_triggers(self):
        table, _ = self._table("area-trigger")
        if table.fields != 16:
            raise ValueError("expected the 16-column AreaTrigger.dbc from build 18414")
        return [
            AreaTrigger(
                id=trigger_id,
                map_id=table.number(row, 1),
                center=tuple(table.float(row, column) for column in (2, 3, 4)),
                shape=table.number(row, 13),
                radius=table.float(row, 8),
                box=tuple(table.float(row, column) for column in (9, 10, 11)),
                yaw=table.float(row, 12),
            )
            for trigger_id, row in table.records.items()
        ]

    @cached_property
    def _criteria_children(self):
        tree, _ = self._table("criteria-tree")
        if tree.fields != 8:
            raise ValueError("expected the eight-column CriteriaTree.dbc from build 18414")
        children = {}
        for node_id, row in tree.records.items():
            children.setdefault(tree.number(row, 5), []).append(node_id)
        return children

    def _criteria_branch(self, root_id):
        tree, _ = self._table("criteria-tree")
        children = self._criteria_children
        pending, visited, nodes = [root_id], set(), []
        while pending:
            node_id = pending.pop()
            if node_id not in tree.records or node_id in visited:
                continue
            visited.add(node_id)
            nodes.append(node_id)
            pending.extend(reversed(children.get(node_id, ())))
        return nodes

    def _criteria_requirements(self, nodes):
        tree, _ = self._table("criteria-tree")
        requirements = []
        for node_id in nodes:
            row = tree.records[node_id]
            criterion_id = tree.number(row, 1)
            if criterion_id:
                requirements.append({"criterion_id": criterion_id, "tree_id": node_id,
                                     "name": tree.text(row, 7), "required_count": tree.number(row, 2)})
        return requirements

    def achievement_requirements(self, root_id):
        return self._criteria_requirements(self._criteria_branch(root_id))

    @cached_property
    def scenario_markers(self):
        return scenario_data.load_markers(self.directory)

    def scenario_details(self, scenario_id):
        scenarios, _ = self._table("scenario")
        steps, _ = self._table("scenario-step")
        if (scenarios.fields, steps.fields) != (3, 7):
            raise ValueError("expected the Scenario and ScenarioStep tables from build 18414")
        scenario = scenarios.records.get(scenario_id)
        if scenario is None:
            return {}
        stages, bonus = {}, {}
        for step_id, row in steps.records.items():
            if steps.number(row, 2) != scenario_id:
                continue
            root = steps.number(row, 1)
            nodes = self._criteria_branch(root)
            step = {"name": steps.text(row, 5), "description": steps.text(row, 4),
                    "tree_id": root, "tree_ids": nodes or ([root] if root else []),
                    "objectives": self._criteria_requirements(nodes)}
            order = steps.number(row, 3)
            if steps.number(row, 6) & 1:  # SCENARIO_STEP_FLAG_BONUS_OBJECTIVE
                bonus[step_id] = dict(step, order=order)
            else:
                stages[order] = step
        return {"name": scenarios.text(scenario, 1), "stages": stages, "bonus_steps": bonus}

    @cached_property
    def quest_completion_bits(self):
        table, _ = self._table("quest-v2")
        if table.fields != 2:
            raise ValueError("expected the two-column QuestV2.dbc from build 18414")
        return {quest: table.number(row, 1) for quest, row in table.records.items()}

    def quest_completion_bit(self, quest_id):
        return self.quest_completion_bits.get(quest_id)

    def talent_choices(self, class_id):
        talents, _ = self._table("talent")
        if talents.fields != 11:
            raise ValueError("expected the 11-column Talent.dbc from build 18414")
        try:
            spells, _ = self._table("spell")
        except FileNotFoundError:
            spells = None
        choices = []
        for talent_id, row in talents.records.items():
            if talents.number(row, 8) != class_id:
                continue
            spell_id = talents.number(row, 4)
            spell = spells.records.get(spell_id) if spells is not None else None
            choices.append({
                "talent_id": talent_id, "spell_id": spell_id,
                "name": spells.text(spell, 1) if spell is not None else None,
                "tier": talents.number(row, 2) + 1, "column": talents.number(row, 3) + 1,
            })
        return sorted(choices, key=lambda choice: (choice["tier"], choice["column"]))

    def glyph_spell(self, glyph_id):
        table, _ = self._table("glyph")
        if table.fields != 4:
            raise ValueError("expected the four-column GlyphProperties.dbc from build 18414")
        row = table.records.get(glyph_id)
        return table.number(row, 1) if row is not None else None

    @cached_property
    def glyph_slots(self):
        table, _ = self._table("glyph-slot")
        if table.fields != 3:
            raise ValueError("expected the three-column GlyphSlot.dbc from build 18414")
        return {key: table.number(row, 1) for key, row in table.records.items()}

    @cached_property
    def glyph_applications(self):
        effects, _ = self._table("spell-effects")
        props, _ = self._table("glyph")
        if effects.fields != 30 or props.fields != 4:
            raise ValueError("expected build 18414 spell effects and glyph properties")
        result = {}
        for row in effects.records.values():
            if effects.number(row, 2) != 74 or effects.number(row, 1):  # APPLY_GLYPH, base difficulty
                continue
            glyph = effects.number(row, 13)
            if not glyph or glyph not in props.records:  # Clearing spells have no glyph.
                continue
            record = props.records[glyph]
            result[effects.number(row, 27)] = (glyph, props.number(record, 1), props.number(record, 2))
        return result

    def glyph_item(self, item_id):
        table, _ = self._table("item")
        row = table.records.get(item_id)
        if table.fields != 134:
            raise ValueError("expected the 134-column Item-sparse.db2 from build 18414")
        # The teaching spell (483) points at the learned spell in the next slot.
        if row is None or table.number(row, 69) != 483 or table.number(row, 75) != 6:
            return None
        spell = table.number(row, 70)
        if spell not in self.glyph_applications:
            return None
        return {"spell_id": spell, "required_level": table.number(row, 14),
                "class_mask": table.number(row, 11), "item_name": table.text(row, 100)}

    def specialization_choices(self, class_id):
        table, _ = self._table("specialization")
        if table.fields != 14:
            raise ValueError("expected the 14-column ChrSpecialization.dbc from build 18414")
        choices = []
        for specialization_id, row in table.records.items():
            if table.number(row, 2) != class_id:
                continue
            choices.append({"id": specialization_id, "tab": table.number(row, 5),
                            "role": SPECIALIZATION_ROLES.get(table.number(row, 7)), "name": table.text(row, 11),
                            "description": table.text(row, 12)})
        return sorted(choices, key=lambda row: row["tab"])

    def specialization_profile(self, specialization_id):
        try:
            table, _ = self._table("specialization")
        except FileNotFoundError:
            return None
        if table.fields != 14:
            raise ValueError("expected the 14-column ChrSpecialization.dbc from build 18414")
        row = table.records.get(specialization_id)
        if row is None:
            return None
        return {"class_id": table.number(row, 2), "name": table.text(row, 11),
                "role": SPECIALIZATION_ROLES.get(table.number(row, 7))}

    def specialization_name(self, specialization_id):
        profile = self.specialization_profile(specialization_id)
        return profile["name"] if profile else None

    def item_use_profile(self, item_id):
        table, _ = self._table("item")
        if table.fields != 134:
            raise ValueError("expected the 134-column Item-sparse.db2 from build 18414")
        row = table.records.get(item_id)
        if row is None:
            return None
        spells = [table.signed_number(row, 69 + index) for index in range(5)
                  if table.number(row, 74 + index) in (0, 5)]
        return {"spells": [spell for spell in spells if spell > 0], "required_level": table.number(row, 14),
                "required_skill_id": table.number(row, 15), "required_skill_rank": table.number(row, 16)}

    @cached_property
    def spell_skill_base_modifiers(self):
        table, _ = self._table("spell-effects")
        if table.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        modifiers = {}
        for row in table.records.values():
            if table.number(row, 1) == 0 and table.number(row, 2) == 6 and table.number(row, 4) in (30, 98):
                key = (table.number(row, 27), table.number(row, 13))
                modifiers[key] = modifiers.get(key, 0) + table.signed_number(row, 6)
        return modifiers

    def item_use_cooldown(self, item_id, spell_id):
        table, _ = self._table("item")
        row = table.records.get(item_id)
        if row is None:
            return None
        for column in range(5):
            if table.number(row, 69 + column) == spell_id and table.number(row, 74 + column) == 0:
                spell_ms = max(0, table.signed_number(row, 84 + column))
                category = max(0, table.signed_number(row, 89 + column))
                category_ms = max(0, table.signed_number(row, 94 + column))
                if spell_ms or category_ms:
                    return category, spell_ms, category_ms
        return None

    def spell_global_category(self, spell_id):
        return self._spell_category(spell_id, 8)

    def spell_cooldown_category(self, spell_id):
        return self._spell_category(spell_id, 3)

    def spell_dispel_type(self, spell_id):
        spells, _ = self._table("spell")
        categories, _ = self._table("spell-categories")
        if spells.fields != 25 or categories.fields != 10:
            raise ValueError("expected build 18414 Spell and SpellCategories tables")
        row = spells.records.get(spell_id)
        if row is None:
            return None
        key = spells.number(row, 13)
        if not key:
            return 0
        entry = categories.records.get(key)
        return categories.number(entry, 5) if entry is not None else None

    def spell_charge_category(self, spell_id):
        return self._spell_category(spell_id, 9)

    def _spell_category(self, spell_id, column):
        spells, _ = self._table("spell")
        row = spells.records.get(spell_id)
        if row is None:
            return None
        categories, _ = self._table("spell-categories")
        category = categories.records.get(spells.number(row, 13))
        if category is None:
            return None
        return categories.number(category, column) or None

    def charge_category(self, category_id):
        categories, _ = self._table("spell-category")
        row = categories.records.get(category_id)
        if row is None:
            return None
        interval = categories.number(row, 5)
        return (categories.number(row, 4) or None, interval) if interval else None

    @cached_property
    def _spell_power_rows(self):
        powers, _ = self._table("spell-power")
        if powers.fields != 13:
            raise ValueError("expected build 18414 SpellPower.dbc")
        rows = {}
        for row in powers.records.values():
            spell = powers.number(row, 1)
            aura = powers.number(row, 11)
            choices = rows.setdefault(spell, {})
            choices[aura] = None if aura in choices else row
        return rows

    @cached_property
    def _power_slots(self):
        table, _ = self._table("class-powers")
        if table.fields != 3:
            raise ValueError("expected build 18414 ChrClassesXPowerTypes.dbc")
        slots = {}
        for _, row in sorted(table.records.items()):
            types = slots.setdefault(table.number(row, 1), {})
            types[table.number(row, 2)] = len(types)
        return slots

    @cached_property
    def reported_power_slots(self):
        """Slots for live power packets, including the starter rotation's table-free resources."""
        try:
            return self._power_slots
        except (OSError, ValueError, struct.error):
            return {1: {1: 0}, 10: {12: 4}}  # Warrior rage and monk Chi.

    def spell_power(self, spell_id, class_id):
        """Direct resources, runes or stance-dependent choices with spell family bits."""
        choices = self._spell_power_rows.get(spell_id)
        if not choices:
            return None
        if choices.keys() == {0}:
            return self._power_cost(spell_id, class_id, choices[0])
        return ConditionalCosts({aura: self._power_cost(spell_id, class_id, row)
                                 for aura, row in choices.items()})

    def _power_cost(self, spell_id, class_id, row):
        powers, _ = self._table("spell-power")
        if row is None or any(powers.number(row, i) for i in (5, 6, 10)):
            return None
        power = powers.number(row, 3)
        fixed, percent = powers.signed_number(row, 4), powers.float(row, 9)
        if power == 5:
            if class_id != 6 or fixed or percent:
                return None
        else:
            slot = self._power_slots.get(class_id, {}).get(power)
            if (slot is None or slot >= 5 or fixed < 0 or not 0. <= percent <= 100.
                    or (percent and power not in (0, 1, 2, 3, 15))):
                return None
        spells, _ = self._table("spell")
        spell = spells.records.get(spell_id)
        family = self._spell_family(spells, spell, allow_empty=power == 5)
        if family is None:
            return None
        _, mask = family
        flags = tuple(bit for bit in range(128) if mask & (1 << bit))
        if power == 5:
            costs, _ = self._table("spell-rune-cost")
            if costs.fields != 6:
                raise ValueError("expected build 18414 SpellRuneCost.dbc")
            cost = costs.records.get(spells.number(spell, 5))
            if cost is None:
                return None
            counts = tuple(costs.number(cost, index) for index in range(1, 5))
            return RuneCost(counts, costs.number(cost, 5), flags)
        return slot, power, fixed, percent, flags

    def _spell_family(self, spells, spell, *, allow_empty=False):
        options, _ = self._table("spell-class-options")
        if spells.fields < 15 or options.fields < 7:
            raise ValueError("invalid spell family layout")
        if spell is None:
            return None
        family_id = spells.number(spell, 14)
        family = options.records.get(family_id)
        if family is None:
            # Path of Frost has an explicit rune cost but no spell family.
            return (0, 0) if allow_empty and not family_id else None
        mask = sum(options.number(family, i + 2) << (32 * i) for i in range(4))
        return options.number(family, 6), mask

    @cached_property
    def _aura_modifiers(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        result = {"bar": {}, "form": {}, "stealth": {}}
        for row in effects.records.values():
            kind = effects.number(row, 4)
            if kind not in (16, 275, 332, 333) or effects.number(row, 1):
                continue
            index = effects.number(row, 28)
            if index >= 32:
                continue
            aura = effects.number(row, 27)
            if kind == 16:
                result["stealth"].setdefault(aura, []).append(index)
                continue
            mask = sum(effects.number(row, 19 + i) << (32 * i) for i in range(4))
            if mask:
                group = "form" if kind == 275 else "bar"
                result[group].setdefault(aura, []).append((index, mask))
        return result

    @cached_property
    def learned_replacements(self):
        """Build 18414 specialization entries precede talent entries in OverrideSpellList."""
        choices = {}
        for kind, fields, old, new, source in (("specialization-spells", 5, 3, 2, "specialization"),
                                               ("talent", 11, 9, 4, "talent")):
            rows, _ = self._table(kind)
            if rows.fields != fields:
                raise ValueError(f"invalid {kind} replacement layout")
            for _, row in sorted(rows.records.items()):
                base, spell = rows.number(row, old), rows.number(row, new)
                if base and spell and base != spell:
                    choices.setdefault(base, []).append((spell, source))
        return choices

    @cached_property
    def tracking_spell_effects(self):
        """Resolve self-targeted tracking effects and their realm mask indexes."""
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        result = {}
        kinds = {44: "creature", 45: "resource", 151: "hidden"}
        for row in effects.records.values():
            kind = kinds.get(effects.number(row, 4))
            if (kind is None or effects.number(row, 1) != 0 or effects.number(row, 2) != 6
                    or effects.number(row, 25) != 1 or effects.number(row, 26)):
                continue
            if kind == "hidden":
                index = None
            else:
                index = effects.number(row, 13)
                if not 1 <= index <= 32:
                    continue
            result.setdefault(effects.number(row, 27), set()).add((kind, index))
        return {spell: tuple(sorted(targets)) for spell, targets in result.items()}

    def has_spell(self, spell_id):
        spells, _ = self._table("spell")
        return spell_id in spells.records

    def action_bar_effects(self, spell_id, aura_ids):
        return self._matching_effects(spell_id, aura_ids, self._aura_modifiers["bar"])

    def form_effects(self, spell_id, aura_ids):
        overrides = self._matching_effects(spell_id, aura_ids, self._aura_modifiers["form"])
        stealth = self._aura_modifiers["stealth"]
        return overrides, {key: stealth[key] for key in stealth.keys() & aura_ids}

    def _matching_effects(self, spell_id, aura_ids, effects):
        """Match AuraEffect::IsAffectingSpell using the base-difficulty effect masks."""
        candidates = effects.keys() & aura_ids
        if not candidates:
            return {}
        spells, _ = self._table("spell")
        family = self._spell_family(spells, spells.records.get(spell_id))
        if not family:
            return {}
        result = {}
        for aura in candidates:
            source = self._spell_family(spells, spells.records.get(aura))
            if source and source[0] == family[0]:
                result[aura] = [i for i, mask in effects[aura] if mask & family[1]]
        return result

    def spell_global_recovery(self, spell_id):
        return self._spell_recovery(spell_id, category_column=8, duration_column=5)

    def spell_category_recovery(self, spell_id):
        return self._spell_recovery(spell_id, category_column=3, duration_column=3)

    def spell_recovery_ms(self, spell_id):
        """Individual recovery after casting, excluding category and global cooldowns."""
        row = self._spell_cooldown(spell_id, 4)
        return row[1] if row else None

    def _spell_cooldown(self, spell_id, duration_column):
        spell, _ = self._table("spell")
        row = spell.records.get(spell_id)
        if row is None:
            return None
        cooldowns_id = spell.number(row, 15)
        if not cooldowns_id:
            return None
        cooldowns, _ = self._table("spell-cooldowns")
        cooldown_row = cooldowns.records.get(cooldowns_id)
        if cooldown_row is None:
            return None
        duration = cooldowns.number(cooldown_row, duration_column)
        if not duration:
            return None
        return spell.number(row, 13), duration

    def _spell_recovery(self, spell_id, category_column, duration_column):
        data = self._spell_cooldown(spell_id, duration_column)
        if not data:
            return None
        categories_id, duration = data
        if not categories_id:
            return 0, duration
        categories, _ = self._table("spell-categories")
        category_row = categories.records.get(categories_id)
        if category_row is None:
            return None
        return categories.number(category_row, category_column), duration

    def broadcast_text(self, record_id):
        table, _ = self._table("broadcast-text")
        if table.fields != 13:
            raise ValueError("expected the 13-column BroadcastText.db2 from build 18414")
        row = table.records.get(record_id)
        if row is None:
            return None
        return [table.text(row, column) for column in (2, 3)]

    def taxi_edges(self):
        paths, _ = self._table("taxi-path")
        if paths.fields != 4:
            raise ValueError("expected the 4-column TaxiPath.dbc from build 18414")
        edges = {}
        for row in paths.records.values():
            start, end, price = (paths.number(row, column) for column in (1, 2, 3))
            edges[start, end] = price
        return [(start, end, price) for (start, end), price in edges.items()]

    @lru_cache(maxsize=32)
    def taxi_path_end(self, source, destination):
        paths, _ = self._table("taxi-path")
        if paths.fields != 4:
            raise ValueError("expected the 4-column TaxiPath.dbc from build 18414")
        path_id = next((key for key in reversed(paths.records)
                        if paths.number(paths.records[key], 1) == source
                        and paths.number(paths.records[key], 2) == destination), None)
        if path_id is None:
            return None
        table, _ = self._table("taxi-path-node")
        points = transport_data.path_nodes(table, {path_id}).get(path_id, ())
        if not points:
            return None
        endpoint = points[-1]
        return {"map": endpoint.map_id, "position": endpoint.position}

    def known_mount_spells(self, known_spells):
        abilities, _ = self._table("skill-abilities")
        if abilities.fields != 13:
            raise ValueError("expected the 13-column SkillLineAbility.dbc from build 18414")
        mount_spells = {abilities.number(row, 2) for row in abilities.records.values()
                        if abilities.number(row, 1) == MOUNT_SKILL} & known_spells
        result = []
        for spell_id in sorted(mount_spells):
            try:
                spell = self.lookup("spell", spell_id)
            except FileNotFoundError:
                spell = None
            result.append({"spell_id": spell_id, "name": spell["name"] if spell else None})
        return result

    def profession_link(self, skill_id):
        """Choose an ability belonging to a linkable skill for HandleShowTradeSkill."""
        skills, _ = self._table("skill")
        abilities, _ = self._table("skill-abilities")
        if skills.fields != 9 or abilities.fields != 13:
            raise ValueError("expected build 18414 SkillLine and SkillLineAbility tables")
        skill = skills.records.get(skill_id)
        if not skill or not skills.number(skill, 6):
            raise ValueError("this skill cannot be linked")
        name = skills.text(skill, 2)
        # Any ability on this skill line identifies it to the server. Prefer
        # the base spell when its localized name matches the profession.
        spells = sorted({abilities.number(row, 2) for row in abilities.records.values()
                         if abilities.number(row, 1) == skill_id and abilities.number(row, 2)})
        if not spells:
            raise ValueError("no abilities for this skill line")
        for spell in spells:
            record = self.lookup("spell", spell)
            if record and record["name"] == name:
                return name, spell
        return name, spells[0]

    def profession_recipes(self, skill_id, known_spells):
        abilities, _ = self._table("skill-abilities")
        minimum_ranks = {}
        for row in abilities.records.values():
            if abilities.number(row, 1) != skill_id:
                continue
            spell_id = abilities.number(row, 2)
            if spell_id in known_spells:
                rank = abilities.number(row, 5)
                minimum_ranks[spell_id] = min(rank, minimum_ranks.get(spell_id, rank))
        if not minimum_ranks:
            return []

        effects, _ = self._table("spell-effects")
        products = {}
        variable_products = set()
        for row in effects.records.values():
            spell_id = effects.number(row, 27)
            if spell_id not in minimum_ranks or effects.number(row, 1) != 0:
                continue
            effect = effects.number(row, 2)
            if effect in RECIPE_EFFECTS or (effect == profession_data.SCRIPT_EFFECT
                                             and spell_id in profession_data.RESEARCH_SPELLS):
                recipe_products = products.setdefault(spell_id, set())
                item_id = effects.number(row, 11)
                if effect in ITEM_CREATION_EFFECTS and item_id:
                    recipe_products.add(item_id)
                if effect in (profession_data.RANDOM_ITEM_EFFECT, profession_data.REPLACEABLE_ITEM_EFFECT):
                    variable_products.add(spell_id)

        spells, _ = self._table("spell")
        try:
            categories, _ = self._table("spell-categories")
        except FileNotFoundError:
            categories = None
        recipes = []
        for spell_id, items in sorted(products.items()):
            row = spells.records.get(spell_id)
            if row is None:
                continue
            category = categories.records.get(spells.number(row, 13)) if categories else None
            discovery = (spell_id in profession_data.RESEARCH_SPELLS
                         or category is not None and categories.number(category, 6) == profession_data.DISCOVERY_MECHANIC)
            recipes.append({
                "spell_id": spell_id,
                "skill_id": skill_id,
                "name": spells.text(row, 1),
                "minimum_rank": minimum_ranks[spell_id],
                "materials": self._recipe_materials(spells.number(row, 19)),
                "product_item_ids": sorted(items),
                "variable_product": spell_id in variable_products,
                "may_discover": discovery,
            })
        return recipes

    def spell_tools(self, spell_id):
        spells, _ = self._table("spell")
        spell = spells.records.get(spell_id)
        if spells.fields != 25 or spell is None:
            raise ValueError("missing build 18414 Spell.dbc row")
        key = spells.number(spell, 22)
        if not key:
            return [], []
        table, _ = self._table("spell-totems")
        row = table.records.get(key)
        if table.fields != 5 or row is None:
            raise ValueError("missing build 18414 SpellTotems.dbc row")
        tools = [item for i in (3, 4) if (item := table.number(row, i))]
        categories = []
        for column in (1, 2):
            category = table.number(row, column)
            if category:
                try:
                    names, _ = self._table("totem-category")
                    record = names.records.get(category)
                    name = names.text(record, 1) if names.fields == 4 and record is not None else None
                except (OSError, ValueError, struct.error):
                    name = None
                categories.append({"id": category, "name": name})
        return tools, categories

    def spell_materials(self, spell_id):
        table, _ = self._table("spell")
        row = table.records.get(spell_id)
        if table.fields != 25:
            raise ValueError("expected the 25-column Spell.dbc from build 18414")
        return self._recipe_materials(table.number(row, 19)) if row is not None else []

    def _recipe_materials(self, entry):
        if not entry:
            return []
        reagents, _ = self._table("spell-reagents")
        if reagents.fields != 19:
            raise ValueError("expected build 18414 SpellReagents.db2")
        row = reagents.records.get(entry)
        if row is None:
            raise ValueError(f"spell reagent record {entry} is missing")
        counts = {}
        for slot in range(8):
            item_id = reagents.number(row, 1 + slot)
            count = reagents.number(row, 9 + slot)
            if 0 < item_id < 0x80000000 and count:
                counts[item_id] = counts.get(item_id, 0) + count
        return [{"item_id": item_id, "required_count": count} for item_id, count in counts.items()]

    def lock_skills(self, lock_id):
        table, _ = self._table("lock")
        if table.fields != 33:
            raise ValueError("expected the 33-column Lock.dbc from build 18414")
        row = table.records.get(lock_id)
        if row is None:
            return []
        return [(table.number(row, 9 + slot), table.number(row, 17 + slot))
                for slot in range(8) if table.number(row, 1 + slot) == 2]

    @cached_property
    def _open_lock_effects(self):
        table, _ = self._table("spell-effects")
        if table.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        result = {}
        for row in table.records.values():
            if table.number(row, 2) == 33 and table.number(row, 1) == 0:  # SPELL_EFFECT_OPEN_LOCK
                result.setdefault(table.number(row, 13), set()).add(table.number(row, 27))
        return result

    def opening_spells(self, lock_id):
        """Join each Lock.dbc skill type to SpellEffect.EffectMiscValue."""
        return {spell for skill, _ in self.lock_skills(lock_id)
                for spell in self._open_lock_effects.get(skill, ())}

    @cached_property
    def totem_summons(self):
        """Map spells to (element slot, creature entry) for slotted totem summons."""
        effects, _ = self._table("spell-effects")
        properties, _ = self._table("summon-properties")
        if effects.fields != 30 or properties.fields != 6:
            raise ValueError("expected build 18414 SpellEffect and SummonProperties tables")
        summons = {}
        for row in effects.records.values():
            if effects.number(row, 2) != 28 or effects.number(row, 1) != 0:  # SPELL_EFFECT_SUMMON
                continue
            summon = properties.records.get(effects.number(row, 14))
            if summon is None or properties.number(summon, 3) != 4:  # SUMMON_TYPE_TOTEM
                continue
            slot = properties.number(summon, 4)
            if 1 <= slot <= 4:
                summons[effects.number(row, 27)] = (slot, effects.number(row, 13))
        return summons

    @cached_property
    def _destination_only_spells(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected the 30-column SpellEffect.dbc from build 18414")
        # Only infer a ground point for unambiguous TARGET_DEST_DEST spells.
        destinations, mixed = set(), set()
        for row in effects.records.values():
            if effects.number(row, 1) != 0 or not effects.number(row, 2):
                continue
            spell = effects.number(row, 27)
            for target in (effects.number(row, 25), effects.number(row, 26)):
                if target == 87:
                    destinations.add(spell)
                elif target:
                    mixed.add(spell)
        return destinations - mixed

    def destination_only_spell(self, spell_id):
        try:
            return spell_id in self._destination_only_spells
        except (OSError, ValueError, struct.error):
            return False

    @cached_property
    def direct_dispels(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        rows = {}
        for row in effects.records.values():
            effect = effects.number(row, 2)
            if effect not in (38, 126) or effects.number(row, 1):
                continue
            # Directly selected enemy (6) or ally (21), with no area target.
            target = effects.number(row, 25)
            if target not in (6, 21) or effects.number(row, 26):
                continue
            category = effects.number(row, 13)
            if category in (1, 2, 3, 4, 7, 9):
                spell = effects.number(row, 27)
                rows.setdefault(spell, set()).add((effect, target, category))
        return {key: sorted(values) for key, values in rows.items()}

    @cached_property
    def direct_heals(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        # Heal, Heal Max Health and Heal Percent on a selected ally, party or raid member.
        return frozenset(effects.number(row, 27) for row in effects.records.values()
                         if effects.number(row, 1) == 0 and effects.number(row, 2) in (10, 67, 136)
                         and effects.number(row, 25) in (21, 35, 57) and not effects.number(row, 26))

    @cached_property
    def periodic_heals(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        return frozenset(effects.number(row, 27) for row in effects.records.values()
                         if effects.number(row, 1) == 0 and effects.number(row, 2) == 6 and effects.number(row, 4) == 8
                         and effects.number(row, 25) in (21, 35, 57) and not effects.number(row, 26))

    @cached_property
    def damage_absorb_effects(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        kinds = {69: "school", 97: "mana"}
        rows = {}
        for row in effects.records.values():
            kind = kinds.get(effects.number(row, 4))
            index = effects.number(row, 28)
            if kind is not None and not effects.number(row, 1) and index < 32:
                rows.setdefault(effects.number(row, 27), set()).add((index, kind))
        return {spell: tuple(sorted(slots)) for spell, slots in rows.items()}

    @cached_property
    def tremor_removable_auras(self):
        """Identify spells with a mechanic dispelled by the Tremor Totem pulse."""
        spells, _ = self._table("spell")
        categories, _ = self._table("spell-categories")
        effects, _ = self._table("spell-effects")
        if (spells.fields, categories.fields, effects.fields) != (25, 10, 30):
            raise ValueError("expected build 18414 spell, category and effect data")
        mechanics = {1: "charm", 5: "fear", 10: "sleep", 23: "turn"}
        rows = {}
        for spell, row in spells.records.items():
            category = categories.records.get(spells.number(row, 13))
            if category is not None:
                kind = mechanics.get(categories.number(category, 6))
                if kind is not None:
                    rows.setdefault(spell, set()).add(kind)
        for row in effects.records.values():
            if effects.number(row, 1) == 0:
                kind = mechanics.get(effects.number(row, 12))
                if kind is not None:
                    rows.setdefault(effects.number(row, 27), set()).add(kind)
        return {spell: sorted(kinds) for spell, kinds in rows.items()}

    @cached_property
    def movement_impairing_auras(self):
        """Map base-difficulty root and slow aura spells to their effect masks."""
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        masks = {}
        for row in effects.records.values():
            index = effects.number(row, 28)
            if effects.number(row, 1) == 0 and effects.number(row, 4) in (26, 33) and index < 32:
                spell = effects.number(row, 27)
                masks[spell] = masks.get(spell, 0) | (1 << index)
        return masks

    @cached_property
    def direct_interrupt_spells(self):
        effects, _ = self._table("spell-effects")
        if effects.fields != 30:
            raise ValueError("expected build 18414 SpellEffect.dbc")
        # SPELL_EFFECT_INTERRUPT_CAST, base difficulty only.
        return frozenset(effects.number(row, 27) for row in effects.records.values()
                         if effects.number(row, 1) == 0 and effects.number(row, 2) == 68)

    def _casting_requirements(self, spell_id):
        spells, _ = self._table("spell")
        row = spells.records.get(spell_id)
        if spells.fields != 25 or row is None:
            raise ValueError("missing build 18414 Spell.dbc row")
        key = spells.number(row, 12)
        if not key:
            return 0, 0, 0
        table, _ = self._table("spell-casting-requirements")
        entry = table.records.get(key)
        if table.fields != 7 or entry is None:
            raise ValueError("missing build 18414 SpellCastingRequirements row")
        return table.number(entry, 1), table.number(entry, 6), table.signed_number(entry, 4)

    def spell_area_group(self, spell_id):
        _, _, first = self._casting_requirements(spell_id)
        if first <= 0:
            return None
        table, _ = self._table("area-group")
        if table.fields != 8:
            raise ValueError("expected build 18414 AreaGroup.dbc")
        group, groups, areas = first, set(), []
        while group:
            row = table.records.get(group)
            if row is None or group in groups:
                raise ValueError("broken AreaGroup chain")
            groups.add(group)
            for column in range(1, 7):
                area = table.number(row, column)
                if area and area not in areas:
                    areas.append(area)
            group = table.number(row, 7)
        return first, areas

    def spell_focus(self, spell_id):
        _, focus, _ = self._casting_requirements(spell_id)
        if not focus:
            return None
        try:
            table, _ = self._table("spell-focus-objects")
            row = table.records.get(focus)
            name = table.text(row, 1) if table.fields == 2 and row is not None else None
        except (OSError, ValueError, struct.error):
            name = None
        return {"id": focus, "name": name}

    def spell_facing(self, spell_id, cloak_and_dagger=False):
        flags, _, _ = self._casting_requirements(spell_id)
        needs_facing = spell_id == 2812 or bool(flags & 1)  # SpellMgr sets Denounce explicitly.
        if needs_facing and cloak_and_dagger:
            spells, _ = self._table("spell")
            family = self._spell_family(spells, spells.records[spell_id])
            if family and family[0] == 8 and family[1] & 0x700:
                return False, 138106
        return needs_facing, None

    def _spell_flags(self, spell_id):
        spells, _ = self._table("spell")
        misc, _ = self._table("spell-misc")
        row = spells.records.get(spell_id)
        if spells.fields != 25 or misc.fields != 26 or row is None:
            raise ValueError("missing build 18414 spell data")
        flags = misc.records.get(spells.number(row, 24))
        if flags is None:
            raise ValueError("missing SpellMisc row")
        return spells, row, misc, flags

    def spell_control_limits(self, spell_id):
        spells, row, misc, flags = self._spell_flags(spell_id)
        category = spells.number(row, 13)
        prevention = 0
        if category:
            categories, _ = self._table("spell-categories")
            entry = categories.records.get(category)
            if categories.fields != 10 or entry is None:
                raise ValueError("missing build 18414 SpellCategories row")
            prevention = categories.number(entry, 7)
        attr5 = misc.number(flags, 8)
        return SpellControlLimits(
            prevention, bool(attr5 & 8 or misc.number(flags, 14) & 0x04000000),
            bool(attr5 & 0x40000), bool(attr5 & 0x20000),
            bool(misc.number(flags, 9) & 4 and attr5 & 0x60008), bool(misc.number(flags, 4) & 0x8000),
        )

    def spell_form_limits(self, spell_id):
        spells, row, misc, flags = self._spell_flags(spell_id)
        key = spells.number(row, 20)
        allowed = excluded = 0
        if key:
            forms, _ = self._table("spell-shapeshift")
            entry = forms.records.get(key)
            if forms.fields != 6 or entry is None:
                raise ValueError("missing build 18414 SpellShapeshift row")
            # This build uses the low words only. Exclusions precede allowed forms.
            excluded, allowed = forms.number(entry, 1), forms.number(entry, 3)
        attributes = misc.number(flags, 3)
        return SpellFormLimits(allowed, excluded, bool(attributes & 0x10000),
                               bool(misc.number(flags, 5) & 0x80000), bool(attributes & 0x20000))

    def shapeshift_form(self, form_id):
        if not form_id:
            return None, 1
        table, _ = self._table("shapeshift-forms")
        row = table.records.get(form_id)
        if table.fields != 21 or row is None:
            raise ValueError("missing build 18414 SpellShapeshiftForm row")
        return table.text(row, 2), table.number(row, 3)

    def spell_aura_restrictions(self, spell_id):
        spells, _ = self._table("spell")
        row = spells.records.get(spell_id)
        if spells.fields != 25 or row is None:
            raise ValueError("missing build 18414 Spell.dbc row")
        key = spells.number(row, 11)
        if not key:
            return ()
        table, _ = self._table("spell-aura-restrictions")
        rules = table.records.get(key)
        if table.fields != 11 or rules is None:
            raise ValueError("missing build 18414 SpellAuraRestrictions.dbc row")
        result = []
        for column, kind, required in ((3, "state", True), (5, "state", False),
                                        (7, "aura", True), (9, "aura", False)):
            for offset, side in enumerate(("caster", "target")):
                value = table.number(rules, column + offset)
                if kind == "state" and value > 32:
                    raise ValueError("invalid aura state")
                if value:
                    result.append((side, kind, value, required))
        return tuple(result)

    def spell_equipment(self, spell_id):
        spells, _ = self._table("spell")
        row = spells.records.get(spell_id)
        if spells.fields != 25 or row is None:
            raise ValueError("missing build 18414 Spell.dbc row")
        key = spells.number(row, 16)
        if not key:
            return None
        items, _ = self._table("spell-equipped-items")
        misc, _ = self._table("spell-misc")
        entry = items.records.get(key)
        flags = misc.records.get(spells.number(row, 24))
        if items.fields != 6 or misc.fields != 26 or entry is None or flags is None:
            raise ValueError("missing build 18414 spell equipment data")
        item_class = items.signed_number(entry, 3)
        if item_class < 0:
            return None
        # Enchantments, for example, apply these masks to the item target.
        target = spells.number(row, 21)
        if target:
            targets, _ = self._table("spell-targets")
            if targets.fields != 9 or target not in targets.records:
                raise ValueError("missing build 18414 SpellTargetRestrictions.dbc row")
            target = targets.number(targets.records[target], 8)
        attr3 = misc.number(flags, 6)
        return SpellEquipment(item_class, items.number(entry, 5), items.number(entry, 4),
                              bool(attr3 & 0x400), bool(attr3 & 0x01000000), bool(target & 0x1010))

    def equipment_type(self, entry):
        items, _ = self._table("item-base")
        if items.fields != 8:
            raise ValueError("expected build 18414 Item.db2")
        row = items.records.get(entry)
        if row is not None:
            return tuple(items.number(row, i) for i in (1, 2, 6))
        return None

    def spell_details(self, spell_id):
        spell, source = self._table("spell")
        if spell.fields != 25:
            raise ValueError("expected build 18414 Spell.dbc")
        row = spell.records.get(spell_id)
        if row is None:
            return None
        misc, _ = self._table("spell-misc")
        if misc.fields != 26:
            raise ValueError("expected build 18414 SpellMisc.dbc")
        entry = misc.records.get(spell.number(row, 24))
        if entry is None:
            raise ValueError("missing SpellMisc row")

        def timing(kind, column):
            key = misc.number(entry, column)
            if not key:
                return None
            table, _ = self._table(kind)
            if table.fields != 4:
                raise ValueError(f"expected build 18414 {kind}")
            offset = table.records.get(key)
            return table.signed_number(offset, 1) if offset is not None else None

        ranges, _ = self._table("spell-range")
        if ranges.fields != 8:
            raise ValueError("expected build 18414 SpellRange.dbc")
        key = misc.number(entry, 19)
        offset = ranges.records.get(key)
        limits = None
        if offset is not None:
            limits = {"id": key, "type": ranges.number(offset, 5),
                      "hostile": {"min": ranges.float(offset, 1), "max": ranges.float(offset, 3)},
                      "friendly": {"min": ranges.float(offset, 2), "max": ranges.float(offset, 4)}}
        return {"source": source, "name": spell.text(row, 1), "description": spell.text(row, 3),
                "passive": bool(misc.number(entry, 3) & 0x40), "school_mask": misc.number(entry, 25),
                "base_cast_ms": timing("spell-cast-times", 17), "base_duration_ms": timing("spell-duration", 18),
                "range": limits}

    def spell_passive(self, spell_id):
        spell, _ = self._table("spell")
        misc, _ = self._table("spell-misc")
        if spell.fields != 25 or misc.fields != 26:
            raise ValueError("expected Spell and SpellMisc extracted from client build 18414")
        row = spell.records.get(spell_id)
        if row is None:
            return None
        entry = misc.records.get(spell.number(row, 24))
        return bool(misc.number(entry, 3) & 0x40) if entry is not None else None

    @cached_property
    def _recovery_spell_effects(self):
        effects, _ = self._table("spell-effects")
        spells, _ = self._table("spell")
        interrupts, _ = self._table("spell-interrupts")
        if (effects.fields, spells.fields, interrupts.fields) != (30, 25, 8):
            raise ValueError("expected recovery spell tables from build 18414")

        recovery, triggered = {}, {}
        for row in effects.records.values():
            if effects.number(row, 1):
                continue
            spell_id = effects.number(row, 27)
            effect, aura = effects.number(row, 2), effects.number(row, 4)
            if effect in SPELL_EFFECT_TRIGGER or (effect == 6 and aura in PERIODIC_TRIGGER_AURAS):
                child = effects.number(row, 23)
                if child:
                    triggered.setdefault(spell_id, set()).add(child)
            resource = RECOVERY_AURA_TYPES.get(aura)
            if effect != 6 or resource is None or (resource == "mana" and effects.number(row, 13) != 0):
                continue
            spell_row = spells.records.get(spell_id)
            if spell_row is None:
                continue
            condition = interrupts.records.get(spells.number(spell_row, 17))
            if condition is not None and interrupts.number(condition, 3) & STANDING_INTERRUPTS_AURA:
                recovery.setdefault(spell_id, set()).add(resource)
        return recovery, triggered

    def refreshments(self, entries):
        base, _ = self._table("item-base")
        items, _ = self._table("item")
        if (base.fields, items.fields) != (8, 134):
            raise ValueError("expected item tables from build 18414")
        result = {}
        for entry in entries:
            classes, item = base.records.get(entry), items.records.get(entry)
            if classes is None or item is None:
                continue
            if (base.number(classes, 1), base.number(classes, 2)) != FOOD_DRINK_CLASS:
                continue
            pending = [items.signed_number(item, 69 + index) for index in range(5)
                       if items.number(item, 74 + index) == 0 and items.signed_number(item, 69 + index) > 0]
            if not pending:
                continue
            recovery, triggered = self._recovery_spell_effects
            visited, recovery_spells = set(), {}
            while pending:
                spell = pending.pop()
                if spell in visited:
                    continue
                visited.add(spell)
                pending.extend(triggered.get(spell, ()))
                for resource in recovery.get(spell, ()):
                    recovery_spells.setdefault(resource, []).append(spell)
            if recovery_spells:
                result[entry] = {
                    "name": items.text(item, 100), "required_level": max(0, items.signed_number(item, 14)),
                    "recovery_spells": {resource: sorted(values) for resource, values in sorted(recovery_spells.items())},
                }
        return result

    @cached_property
    def _pet_species_table(self):
        table, _ = self._table("pet")
        if table.fields != 9:
            raise ValueError("expected the nine-column BattlePetSpecies.db2 from build 18414")
        return table

    @cached_property
    def battle_pet_collection_species(self):
        table = self._pet_species_table
        return {species: {"creature": table.number(row, 1), "family": table.number(row, 4),
                          "flags": table.number(row, 6), "source_text": table.text(row, 7)}
                for species, row in table.records.items() if table.number(row, 1)}

    @cached_property
    def battle_pet_species_flags(self):
        table = self._pet_species_table
        return {species: table.number(row, 6) for species, row in table.records.items()}

    @cached_property
    def battle_pet_species_by_creature(self):
        table = self._pet_species_table
        return {table.number(row, 1): (species, table.number(row, 4))
                for species, row in table.records.items() if table.number(row, 1)}

    @cached_property
    def battle_pet_teaching_items(self):
        items, _ = self._table("item")
        species, _ = self._table("pet")
        links, _ = self._table("item-to-pet")
        if (items.fields, species.fields, links.fields) != (134, 9, 2):
            raise ValueError("expected the build 18414 battle pet teaching item tables")

        species_by_spell = {species.number(row, 3): entry for entry, row in sorted(species.records.items())
                            if species.number(row, 3)}
        result = {}
        for entry, row in items.records.items():
            # Generic item learning wraps the taught spell in the second spell slot.
            if items.number(row, 69) not in {483, 55884} or items.number(row, 75) != 6:
                continue
            spell = items.signed_number(row, 70)
            if spell <= 0:
                continue
            link = links.records.get(entry)
            pet_id = links.number(link, 1) if link is not None else species_by_spell.get(spell)
            pet = species.records.get(pet_id)
            if pet is not None:
                result[entry] = {"name": items.text(row, 100), "species": pet_id, "learn_spell": spell,
                                 "required_level": max(0, items.signed_number(row, 14)),
                                 "species_flags": species.number(pet, 6)}
        return result

    @cached_property
    def battle_pet_abilities(self):
        table, _ = self._table("pet-species-ability")
        if table.fields != 5:
            raise ValueError("expected the five-column BattlePetSpeciesXAbility.db2 from build 18414")
        species = {}
        for _, row in sorted(table.records.items()):
            pet, ability, required, slot = (table.number(row, i) for i in range(1, 5))
            if slot >= 3:
                continue
            options = species.setdefault(pet, {}).setdefault(slot, [])
            if len(options) == 2:
                options.pop()
            options.append((ability, required))
            options.sort(key=lambda option: option[1])
        return species

    @cached_property
    def battle_pet_species_families(self):
        table = self._pet_species_table
        return {species: table.number(row, 4) for species, row in table.records.items()}

    @cached_property
    def battle_pet_skill_types(self):
        table, _ = self._table("pet-ability")
        if table.fields != 8:
            raise ValueError("expected the eight-column BattlePetAbility.db2 from build 18414")
        return {ability: (table.signed_number(row, 1), table.number(row, 3))
                for ability, row in table.records.items()}

    @cached_property
    def battle_pet_effect_properties(self):
        effects, _ = self._table("pet-ability-effect")
        result = {}
        for effect, ability in self.battle_pet_effect_abilities.items():
            result.setdefault(ability, set()).add(effects.number(effects.records[effect], 4))
        return result

    @cached_property
    def battle_pet_single_hits(self):
        """An unconditional one-turn ability whose only effect is one direct hit."""
        turns, _ = self._table("pet-ability-turn")
        effects, _ = self._table("pet-ability-effect")
        turns_by_ability = {}
        for key, row in turns.records.items():
            turns_by_ability.setdefault(turns.number(row, 1), []).append(key)
        by_ability = {}
        for effect, ability in self.battle_pet_effect_abilities.items():
            by_ability.setdefault(ability, []).append(effect)
        result = {}
        for ability, ability_effects in by_ability.items():
            if len(ability_effects) != 1 or len(turns_by_ability[ability]) != 1:
                continue
            row = effects.records[ability_effects[0]]
            turn = turns.records[turns_by_ability[ability][0]]
            kind, points, accuracy, periodic = (effects.signed_number(row, index) for index in (4, 6, 7, 8))
            if (kind in (24, 149) and points > 0 and 0 <= accuracy <= 100 and not periodic
                    and turns.number(turn, 3) == 1 and not turns.number(turn, 4)
                    and turns.signed_number(turn, 5) == -1 and not effects.number(row, 3)):
                result[ability] = {"points": points, "accuracy_pct": accuracy, "nonlethal": kind == 149}
        return result

    @cached_property
    def battle_pet_trap_parameters(self):
        """Base percent and increment for effect 25 (BattlePetAbilityEffect::HandleCatch)."""
        effects, _ = self._table("pet-ability-effect")
        result = {}
        for effect, ability in self.battle_pet_effect_abilities.items():
            row = effects.records[effect]
            if effects.number(row, 4) == 25:
                base, increase = effects.number(row, 6), effects.number(row, 7)
                if base <= 100 and increase <= 100:
                    result[ability] = (base, increase)
        return result

    @cached_property
    def battle_pet_damage_modifiers(self):
        table, _ = self._table("pet-damage-mod")
        if table.fields != 2 or table.count != 100:
            raise ValueError("expected the 10 by 10 gtBattlePetTypeDamageMod.dbc from build 18414")
        # The realm uses the row position, indexed by defender then attacking skill family.
        result = {}
        for index in range(table.count):
            value = table.float(table.records_begin + index * table.record_size, 1)
            if not 0 < value < float("inf"):
                raise ValueError("invalid battle pet family modifier")
            result[divmod(index, 10)] = round(value, 5)
        return result

    @cached_property
    def battle_pet_effect_abilities(self):
        turns, _ = self._table("pet-ability-turn")
        effects, _ = self._table("pet-ability-effect")
        if turns.fields != 6 or effects.fields != 12:
            raise ValueError("expected the 18414 pet ability turn and effect tables")
        result = {}
        for effect_id, row in effects.records.items():
            turn = turns.records.get(effects.number(row, 1))
            if turn is not None:
                result[effect_id] = turns.number(turn, 1)
        return result

    @cached_property
    def battle_pet_ability_names(self):
        try:
            table, _ = self._table("pet-ability")
        except FileNotFoundError:
            return {}
        if table.fields != 8:
            raise ValueError("expected the eight-column BattlePetAbility.db2 from build 18414")
        return {entry: table.text(row, 6) for entry, row in table.records.items()}

    def lookup(self, kind, record_id):
        table, source = self._table(kind)
        row = table.records.get(record_id)
        if row is None:
            return None
        result = {"kind": kind, "id": record_id, "source": source}
        if kind == "spell":
            result.update(name=table.text(row, 1), description=table.text(row, 3))
        elif kind == "item":
            result.update(name=table.text(row, 100), quality=table.number(row, 1),
                          item_level=table.number(row, 13), required_level=table.number(row, 14),
                          opens_loot=bool(table.number(row, 2) & 0x04),
                          max_stack=table.signed_number(row, 23))
            if table.fields == 134:
                result["item_set_id"] = table.number(row, 114) or None
                result["limit_category_id"] = table.number(row, 129) or None
        elif kind == "item-limit":
            if table.fields != 4:
                raise ValueError("expected the four-column ItemLimitCategory.dbc from build 18414")
            mode = table.number(row, 3)
            if mode not in (0, 1) or not table.number(row, 2):
                raise ValueError("invalid item limit category")
            result.update(name=table.text(row, 1), maximum=table.number(row, 2),
                          mode="equip" if mode else "have")
        elif kind == "item-set":
            if table.fields != 37:
                raise ValueError("expected the 37-column ItemSet.dbc from build 18414")
            items = [table.number(row, col) for col in range(2, 19)]
            bonuses = [{"spell_id": spell, "pieces": table.number(row, col + 8)}
                       for col in range(19, 27) if (spell := table.number(row, col))]
            bonuses.sort(key=lambda bonus: bonus["pieces"])
            result.update(name=table.text(row, 1), item_ids=[entry for entry in items if entry],
                          bonuses=bonuses, required_skill_id=table.number(row, 35) or None,
                          required_skill_rank=table.number(row, 36))
        elif kind == "battleground":
            if table.fields != 30:
                raise ValueError("expected the 30-column BattlemasterList.dbc from build 18414")
            maps = [table.signed_number(row, col) for col in range(1, 17)]
            result.update(name=table.text(row, 19), category={3: "battleground", 4: "arena"}.get(table.number(row, 17)),
                          map_ids=[m for m in maps if m >= 0], max_group_size=table.number(row, 20),
                          min_level=table.number(row, 22), max_level=table.number(row, 23))
        elif kind == "faction":
            if table.fields != 28:
                raise ValueError("expected the 28-column Faction.dbc from build 18414")
            result.update(name=table.text(row, 23), reputation_index=table.signed_number(row, 1))
        elif kind == "skill":
            result.update(category=table.number(row, 1), name=table.text(row, 2))
        elif kind == "area":
            result.update(name=table.text(row, 13), map=table.number(row, 1),
                          parent_area_id=table.number(row, 2), exploration_bit=table.number(row, 3),
                          area_level=table.signed_number(row, 12))
        elif kind == "map":
            if table.fields != 19:
                raise ValueError("expected the 19-column Map.dbc from build 18414")
            result.update(name=table.text(row, 5), instance_type=table.number(row, 2))
        elif kind == "dungeon-encounter":
            if table.fields != 9:
                raise ValueError("expected the nine-column DungeonEncounter.dbc from build 18414")
            result.update(map_id=table.number(row, 1), difficulty_id=table.signed_number(row, 2),
                          index=table.number(row, 4), name=table.text(row, 5))
        elif kind == "lfg-dungeon":
            if table.fields != 29:
                raise ValueError("expected the 29-column LfgDungeons.dbc from build 18414")
            result.update(name=table.text(row, 1), map_id=table.signed_number(row, 7),
                          difficulty_id=table.number(row, 8), category=table.number(row, 25))
        elif kind == "difficulty":
            if table.fields != 12:
                raise ValueError("expected the 12-column Difficulty.dbc from build 18414")
            result.update(name=table.text(row, 11))
        elif kind == "vignette":
            if table.fields != 6:
                raise ValueError("expected the six-column Vignette.db2 from build 18414")
            result.update(name=table.text(row, 1), quest_feedback_effect_id=table.number(row, 2),
                          flags=table.number(row, 3))
        elif kind == "title":
            if table.fields != 6:
                raise ValueError("expected the six-column CharTitles.dbc from build 18414")
            result.update(male=table.text(row, 2), female=table.text(row, 3), index=table.number(row, 4))
        elif kind == "achievement":
            if table.fields != 15:
                raise ValueError("expected the 15-column Achievement.dbc from build 18414")
            result.update(name=table.text(row, 4), description=table.text(row, 5),
                          category_id=table.number(row, 6), points=table.number(row, 7),
                          criteria_tree_id=table.number(row, 14))
        elif kind == "currency":
            if table.fields != 12:
                raise ValueError("expected the 12-column CurrencyTypes.dbc from build 18414")
            flags = table.number(row, 9)
            result.update(name=table.text(row, 2), category_id=table.number(row, 1), precision=100 if flags & 0x08 else 1,
                          total_cap_raw=table.number(row, 7), week_cap_raw=table.number(row, 8))
        elif kind == "item-extended-cost":
            if table.fields != 31:
                raise ValueError("expected the 31-column ItemExtendedCost.db2 from build 18414")
            flags = table.number(row, 28)
            result.update(
                items=[{"id": table.number(row, 4 + i), "count": table.number(row, 9 + i)}
                       for i in range(5) if table.number(row, 4 + i)],
                currencies=[{"id": table.number(row, 16 + i), "raw_amount": table.number(row, 21 + i),
                             "season_earned": bool(flags & (0x02 << i))}
                            for i in range(5) if table.number(row, 16 + i)],
                requirements={"arena_slot": table.number(row, 3), "arena_rating": table.number(row, 14),
                              "faction_id": table.number(row, 26), "faction_rank": table.number(row, 27),
                              "guild": bool(flags & 0x01), "guild_level": table.number(row, 29),
                              "achievement_id": table.number(row, 30)},
            )
        elif kind == "taxi-node":
            result.update(name=table.text(row, 5), map=table.number(row, 1),
                          position=[table.float(row, column) for column in (2, 3, 4)])
        else:
            if table.fields != 9:
                raise ValueError("expected the nine-column BattlePetSpecies.db2 from build 18414")
            result.update(creature_entry=table.number(row, 1), summon_spell=table.number(row, 3),
                          family=table.number(row, 4), flags=table.number(row, 6),
                          description=table.text(row, 7),
                          flavor=table.text(row, 8))
            if result["summon_spell"]:
                try:
                    spell = self.lookup("spell", result["summon_spell"])
                except FileNotFoundError:
                    spell = None
                if spell:
                    result["summon_spell_name"] = spell["name"]
        return result


def run_data(args):
    parser = argparse.ArgumentParser(prog="python -m wowcli data", description="Inspect extracted client tables")
    commands = parser.add_subparsers(dest="operation", required=True)
    lookup = commands.add_parser("lookup", help="look up a static record by ID")
    lookup.add_argument("kind", choices=TABLES)
    lookup.add_argument("id", type=int)
    lookup.add_argument("--data", type=Path, help="data directory containing dbc/")
    lookup.add_argument("--locale", help="prefer an available locale subdirectory")
    journal = commands.add_parser("encounter-journal", help="browse native dungeon and raid reference data")
    journal.add_argument("--data", type=Path, help="data directory containing dbc/")
    journal.add_argument("--locale", help="prefer an available locale subdirectory")
    journal.add_argument("query", nargs="*", metavar="QUERY")
    journal.epilog = ("Queries: instances [name=TEXT], map MAP_ID, instance INSTANCE_ID, "
                      "boss ENCOUNTER_ID, loot ENCOUNTER_ID. Use difficulty=ID on any detail, "
                      "or role=tank|healer|damage on a boss.")
    exporters = {"bonus-rolls": (bonus_roll_data.read_dump, "bonus-roll template"),
                 "instance-encounters": (encounter_data.read_dump, "instance encounter credit"),
                 "scenario-pois": (scenario_data.read_dump, "scenario marker"),
                 "travel-portals": (portal_data.read_dump, "portal and gossip destination"),
                 "travel-transports": (transport_data.read_dump, "scheduled transport route")}
    for name, (_, label) in exporters.items():
        command = commands.add_parser(name, help=f"export {label} data from an offline 18414 world SQL dump or ZIP")
        command.add_argument("world_sql", type=Path)
        command.add_argument("--output", type=Path, help="write the exported JSON to this file")
    options = parser.parse_args(args)
    try:
        if options.operation in exporters:
            exported = exporters[options.operation][0](options.world_sql)
            payload = json.dumps(exported, ensure_ascii=True) + "\n"
            if options.output is not None:
                options.output.write_text(payload, encoding="utf-8")
            else:
                print(payload, end="")
            return 0
        catalog = ClientCatalog(options.data, options.locale)
        if options.operation == "encounter-journal":
            from wowcli.gameplay.encounter_journal import query

            result = query(catalog, options.query)
            print(json.dumps(result, ensure_ascii=True))
            return 0 if result["status"] == "observed" else 1
        result = catalog.lookup(options.kind, options.id)
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f"{exc}\n")
    if result is None:
        parser.exit(1, f"{options.kind} {options.id} not found\n")
    print(json.dumps(result, ensure_ascii=True))
    return 0
