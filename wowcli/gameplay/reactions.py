"""Describe PvE faction reactions from visible unit fields and client tables."""

import struct
from typing import NamedTuple

from wowcli.gameplay.reputation import RANK_NAMES


PLAYER_GUID_TYPE = 0x070
HATES_EVERYTHING = 1145
CONTESTED_GUARD = 0x1000
CONTESTED_PLAYER = 0x100
PVP_ATTACKABLE = 0x08
IGNORE_REPUTATION = 0x04
REACTIONS = ("friendly", "neutral", "unfriendly", "hostile", "unknown")
ATTACK_FLAGS = (
    (0x00000002, "non_attackable"),
    (0x00000080, "not_attackable_1"),
    (0x00000100, "immune_to_players"),
    (0x00010000, "non_attackable_2"),
    (0x00100000, "taxi_flight"),
    (0x02000000, "not_selectable"),
)
DATA_ERRORS = (OSError, ValueError, struct.error)


class Fields(NamedTuple):
    faction: int
    unit_flags: int
    unit_flags2: int
    player_flags: int
    charmed_by: int
    summoned_by: int


def _row(reaction, source, rank=None):
    return {"reaction": reaction, "source": source, "rank": rank}


def _rank_row(rank, source):
    if rank is None:
        return _row("unknown", source)
    index = RANK_NAMES.index(rank)
    reaction = "hostile" if index < 2 else "friendly" if index > 3 else rank.lower()
    return _row(reaction, source, rank)


class Reactions:
    """Read reactions relative to the logged-in player for this snapshot."""

    def __init__(self, world, fields):
        self.world, self.fields = world, fields
        self.player = world.play.objs.get(world.char_guid)
        self.catalog = getattr(world, "client_catalog", None)
        self.reputation = getattr(world, "reputation", None)
        self.reputations = {}

    def _template(self, unit):
        if self.catalog is None or unit is None:
            return None
        try:
            return self.catalog.faction_template(unit.fields.get(self.fields.faction))
        except DATA_ERRORS:
            return None

    def _reputation(self, faction_id):
        if faction_id not in self.reputations:
            try:
                faction = self.catalog.lookup("faction", faction_id)
            except DATA_ERRORS:
                self.reputations[faction_id] = True, None
            else:
                has_reputation = bool(faction and faction["reputation_index"] >= 0)
                state = self.reputation.for_faction(self.world, faction_id) if has_reputation and self.reputation else None
                self.reputations[faction_id] = has_reputation, state
        return self.reputations[faction_id]

    def describe(self, unit):
        fields = self.fields
        flags = unit.fields.get(fields.unit_flags)
        blockers = [name for bit, name in ATTACK_FLAGS if flags & bit] if flags is not None else None
        info = {"faction_template": unit.fields.get(fields.faction), "faction_id": None,
                "attack_restrictions": blockers}

        def pair(toward, outgoing):
            return dict(info, toward_you=toward, from_you=outgoing)

        def both(reaction, source, rank=None):
            row = _row(reaction, source, rank)
            return pair(row, row)

        if self.player is None:
            return both("unknown", "player_unavailable")
        if unit.guid == self.world.char_guid:
            return both("friendly", "self")
        owner = (unit.u64(fields.charmed_by) or unit.u64(fields.summoned_by)) if unit.kind == "unit" else None
        if owner == self.world.char_guid:
            return both("friendly", "owned")
        if unit.kind == "player" or (owner and owner >> 52 == PLAYER_GUID_TYPE):
            return both("unknown", "player_rules")

        other, player = self._template(unit), self._template(self.player)
        if other is not None:
            info["faction_id"] = other.faction_id
        if other is None or player is None:
            return both("unknown", "missing_template")
        if HATES_EVERYTHING in (player.faction_id, other.faction_id):
            return both("hostile", "faction_template")

        forced = self.reputation.reactions.get(other.faction_id) if self.reputation else None
        if forced is not None:
            rank = RANK_NAMES[forced]
            result = _rank_row(rank, "forced_reaction")
            return pair(result, result)

        toward = _row(other.reaction_to(player), "faction_template")
        outgoing = _row(player.reaction_to(other), "faction_template")
        player_flags = self.player.u32(fields.unit_flags)
        shared_pvp_rules = bool(player_flags & (flags or 0) & PVP_ATTACKABLE)
        contested = bool(other.flags & CONTESTED_GUARD and self.player.u32(fields.player_flags) & CONTESTED_PLAYER)
        if contested:
            toward = _row("hostile", "contested_guard")

        if other.faction_id and not self.player.u32(fields.unit_flags2) & IGNORE_REPUTATION:
            relevant, state = self._reputation(other.faction_id)
            if relevant:
                state = state or {}
                rank, at_war = state.get("rank"), state.get("at_war")
                if not contested:
                    if rank is not None and RANK_NAMES.index(rank) > 3:
                        rank = "Neutral" if at_war else rank if at_war is False else None
                    toward = _rank_row(rank, "reputation")
                if shared_pvp_rules:
                    disposition = ("hostile" if at_war else "friendly") if at_war is not None else "unknown"
                    outgoing = _row("hostile", "contested_guard") if contested else _row(disposition, "at_war")
        return pair(toward, outgoing)
