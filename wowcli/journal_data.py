"""Read the native Encounter Journal from build 18414 client tables."""

from collections import defaultdict
from functools import cached_property
import re
import struct


TABLES = {
    "journal-tier": ("JournalTier.dbc", 2),
    "journal-tier-instance": ("JournalTierXInstance.dbc", 2),
    "journal-instance": ("JournalInstance.dbc", 8),
    "journal-encounter": ("JournalEncounter.dbc", 12),
    "journal-section": ("JournalEncounterSection.dbc", 14),
    "journal-item": ("JournalEncounterItem.dbc", 6),
    "journal-encounter-difficulty": ("JournalEncounterXDifficulty.dbc", 3),
    "journal-section-difficulty": ("JournalSectionXDifficulty.dbc", 3),
    "journal-item-difficulty": ("JournalItemXDifficulty.dbc", 3),
}
ICONS = (
    "tank", "damage", "healer", "heroic", "deadly", "important", "interruptible",
    "magic", "curse", "poison", "disease", "enrage",
)
ROLE_BITS = {"tank": 1, "damage": 2, "healer": 4}
ALL_DIFFICULTIES = 0xFFFFFFFF
SOURCE = "client_dbc"


def journal_text(text):
    text = re.sub(r"\|H[^|]*\|h(.*?)\|h", r"\1", text, flags=re.DOTALL)
    text = re.sub(r"\|[TA][^|]*\|[ta]|\|c[0-9a-fA-F]{8}|\|r", "", text)
    return text.replace("|n", "\n").replace("$B", "\n").strip()


class EncounterJournal:
    def __init__(self, catalog):
        self.catalog = catalog

    def _table(self, kind):
        table, _ = self.catalog._table(kind)
        filename, fields = TABLES[kind]
        if table.fields != fields:
            raise ValueError(f"expected the {fields}-column {filename} from build 18414")
        return table

    @cached_property
    def _tiers_by_instance(self):
        tiers = self._table("journal-tier")
        links = self._table("journal-tier-instance")
        result = defaultdict(list)
        # JournalTierXInstance is a two-column relation with repeated tier IDs.
        for row in range(links.records_begin, links.strings_begin, links.record_size):
            tier, instance = links.number(row, 0), links.number(row, 1)
            if tier in tiers.records:
                result[instance].append({"tier_id": tier, "name": tiers.text(tiers.records[tier], 1)})
        return result

    @cached_property
    def instances(self):
        table = self._table("journal-instance")
        return {key: {"instance_id": key, "map_id": table.signed_number(row, 1),
                      "name": table.text(row, 6),
                      "tiers": self._tiers_by_instance.get(key, [])}
                for key, row in table.records.items()}

    @cached_property
    def _encounters_by_instance(self):
        result = defaultdict(list)
        table = self._table("journal-encounter")
        for key, row in table.records.items():
            result[table.number(row, 6)].append(key)
        for keys in result.values():
            keys.sort(key=lambda key: table.number(table.records[key], 7))
        return result

    def _difficulty_links(self, kind):
        table = self._table(f"{kind}-difficulty")
        result = defaultdict(set)
        for row in table.records.values():
            result[table.number(row, 1)].add(table.number(row, 2))
        return result

    @cached_property
    def _encounter_difficulties(self):
        return self._difficulty_links("journal-encounter")

    @cached_property
    def _section_difficulties(self):
        return self._difficulty_links("journal-section")

    @cached_property
    def _item_difficulties(self):
        return self._difficulty_links("journal-item")

    @cached_property
    def _loot_by_encounter(self):
        result = defaultdict(list)
        table = self._table("journal-item")
        for key, row in table.records.items():
            result[table.number(row, 1)].append(key)
        return result

    @staticmethod
    def _difficulty(links, entry, mask):
        explicit = links.get(entry)
        if explicit is not None:
            return sorted(explicit)
        return None if mask == ALL_DIFFICULTIES else []

    @staticmethod
    def _entry_matches(advertised, requested):
        if requested is None:
            return advertised != []
        return advertised is None or requested in advertised

    def instances_for_map(self, map_id):
        return [instance for instance in self.instances.values() if instance["map_id"] == map_id]

    def supports_difficulty(self, map_id, selected):
        return selected is None or selected in self.catalog.map_difficulties.get(map_id, ())

    def _boss_matches(self, boss, selected):
        map_id = self.instances[boss["instance_id"]]["map_id"]
        return self.supports_difficulty(map_id, selected) and self._entry_matches(boss["difficulty_ids"], selected)

    def _boss(self, key, row, table):
        return {"encounter_id": key, "instance_id": table.number(row, 6), "name": table.text(row, 9),
                "order_index": table.number(row, 7),
                "difficulty_ids": self._difficulty(self._encounter_difficulties, key, table.number(row, 8))}

    def instance(self, key, selected):
        table = self._table("journal-instance")
        row = table.records[key]
        instance = self.instances[key]
        bosses = self._table("journal-encounter")
        entries = [self._boss(entry, bosses.records[entry], bosses)
                   for entry in self._encounters_by_instance.get(key, [])]
        ids = sorted(self.catalog.map_difficulties.get(instance["map_id"], set()))
        difficulties = [{"difficulty_id": i, "name": (self.catalog.lookup("difficulty", i) or {}).get("name")}
                        for i in ids]
        return dict(instance, description=journal_text(table.text(row, 7)), difficulties=difficulties,
                    encounters=[entry for entry in entries if self._entry_matches(entry["difficulty_ids"], selected)])

    def _sections(self, encounter, first_section, selected, role):
        table = self._table("journal-section")
        seen = set()

        def walk(section, parent, depth):
            while section and section not in seen:
                row = table.records.get(section)
                if row is None or table.number(row, 1) != encounter:
                    break
                seen.add(section)
                difficulties = self._difficulty(self._section_difficulties, section, table.number(row, 11))
                if self._entry_matches(difficulties, selected):
                    bits = table.number(row, 8)
                    children = list(walk(table.number(row, 3), section, depth + 1))
                    if not role or not bits & 7 or bits & ROLE_BITS[role] or children:
                        yield {"section_id": section, "parent_id": parent, "depth": depth,
                               "title": table.text(row, 9), "description": journal_text(table.text(row, 10)),
                               "icons": [name for i, name in enumerate(ICONS) if bits & (1 << i)],
                               "difficulty_ids": difficulties}
                        yield from children
                section = table.number(row, 2)

        return list(walk(first_section, None, 0))

    def boss(self, key, selected, role):
        table = self._table("journal-encounter")
        row = table.records[key]
        boss = self._boss(key, row, table)
        if not self._boss_matches(boss, selected):
            return None
        return dict(boss, description=journal_text(table.text(row, 10)),
                    sections=self._sections(key, table.number(row, 5), selected, role))

    def _item_info(self, entry):
        try:
            item = self.catalog.lookup("item", entry) or {}
        except (OSError, ValueError, struct.error):
            item = {}
        return {field: item.get(field) for field in ("name", "item_level", "quality", "required_level")}

    def loot(self, key, selected):
        bosses = self._table("journal-encounter")
        boss = self._boss(key, bosses.records[key], bosses)
        if not self._boss_matches(boss, selected):
            return None
        table = self._table("journal-item")
        items = []
        for item_key in self._loot_by_encounter.get(key, []):
            row = table.records[item_key]
            difficulties = self._difficulty(self._item_difficulties, item_key, table.number(row, 3))
            if not self._entry_matches(difficulties, selected):
                continue
            entry = table.number(row, 2)
            items.append(dict(self._item_info(entry), item_id=entry, difficulty_ids=difficulties,
                              faction_mask=table.number(row, 4)))
        return dict(boss, items=items)
