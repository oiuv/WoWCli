"""Faction standing observed in the 18414 world session."""

import struct
from bisect import bisect_right
from typing import NamedTuple

from wowcli.session import emit_data


INITIALIZE, STANDING, VISIBLE = 0x0AAA, 0x10AA, 0x1E8E
REQUEST_REACTIONS, REACTIONS = 0x06F5, 0x068F
REPLIES = {INITIALIZE, STANDING, VISIBLE, REACTIONS}
SET_WATCHED = 0x06C9
SET_LFG_BONUS = 0x0247
SET_AT_WAR, SET_AT_PEACE, SET_INACTIVE = 0x027B, 0x064B, 0x0778
PEACE_FORCED = 0x10
NO_WATCH = 0xFFFFFFFF
SLOT_COUNT = 256
VISIBLE_FLAG, HIDDEN_FLAGS = 1, 0x04 | 0x08
RANK_NAMES = ("Hated", "Hostile", "Unfriendly", "Neutral", "Friendly", "Honored", "Revered", "Exalted")
RANK_BOUNDS = (-42000, -6000, -3000, 0, 3000, 9000, 21000, 42000, 43000)


class Standing(NamedTuple):
    flags: int | None = None
    offset: int | None = None
    bonus: bool | None = None


def decode_initial(reader):
    if reader.remaining() != SLOT_COUNT * 5 + SLOT_COUNT // 8:
        raise ValueError("unexpected initial faction packet length")
    values = [(reader.read_u8(), reader.read_i32()) for _ in range(SLOT_COUNT)]
    return {index: Standing(flags, offset, bool(reader.read_bit()))
            for index, (flags, offset) in enumerate(values)}


def _check_index(index):
    if not 0 <= index < SLOT_COUNT:
        raise ValueError(f"reputation index must be between 0 and {SLOT_COUNT - 1}")
    return index


def decode_standing(reader):
    show_increase = bool(reader.read_bit())
    count = reader.read_bits(21)
    if count > SLOT_COUNT or reader.remaining() != count * 8 + 8:
        raise ValueError("unexpected faction standing packet length")
    rows = {}
    for _ in range(count):
        offset = reader.read_i32()
        rows[_check_index(reader.read_u32())] = offset
    reader.read_f32()  # Recruit-a-Friend fields
    reader.read_f32()
    return show_increase, rows


def decode_reactions(reader):
    count = reader.read_bits(6)
    if reader.remaining() != count * 8:
        raise ValueError("unexpected forced reactions packet length")
    changes = {}
    for _ in range(count):
        faction, rank = reader.read_u32(), reader.read_u32()
        if not faction or faction in changes or rank >= len(RANK_NAMES):
            raise ValueError("invalid forced faction reaction")
        changes[faction] = rank
    return changes


def rank_progress(standing):
    index = min(len(RANK_NAMES) - 1, max(0, bisect_right(RANK_BOUNDS, standing) - 1))
    lower, upper = RANK_BOUNDS[index:index + 2]
    return {"rank": RANK_NAMES[index],
            "rank_progress": {"current": max(0, min(upper - lower - 1, standing - lower)), "total": upper - lower}}


def _is_visible(flags):
    return bool(flags is not None and flags & VISIBLE_FLAG and not flags & HIDDEN_FLAGS)


class Reputation:
    def __init__(self):
        self.received = False
        self.standings = {}
        self.pending_flags = {}
        self.reactions = {}

    @staticmethod
    def _catalog(world):
        try:
            return world.client_catalog.reputation_factions(world.char_race, world.char_class)
        except (OSError, ValueError, struct.error):
            return {}

    def _describe(self, index, catalog):
        state = self.standings[index]
        faction = catalog.get(index, {})
        base = faction.get("base_standing")
        standing = base + state.offset if base is not None and state.offset is not None else None
        row = {"index": index, "faction_id": faction.get("faction_id"), "name": faction.get("name"),
               "flags": state.flags, "visible": _is_visible(state.flags),
               "at_war": bool(state.flags & 0x02) if state.flags is not None else None,
               "inactive": bool(state.flags & 0x20) if state.flags is not None else None,
               "bonus_reputation": state.bonus, "base_standing": base,
               "standing_offset": state.offset, "standing": standing}
        if row["faction_id"] in self.reactions:
            row["forced_rank"] = RANK_NAMES[self.reactions[row["faction_id"]]]
        if index in self.pending_flags:
            row["pending_flags"] = dict(self.pending_flags[index])
        row.update(rank_progress(standing) if standing is not None else {"rank": None, "rank_progress": None})
        return row

    def receive(self, world, opcode, reader):
        if opcode == INITIALIZE:
            self.standings = decode_initial(reader)
            self.pending_flags.clear()
            self.received = True
        elif opcode == REACTIONS:
            previous = self.reactions
            self.reactions = decode_reactions(reader)
            if self.reactions != previous:
                emit_data(world, "reputation_reactions_changed", {"factions": self._reaction_rows(world)})
        elif opcode == VISIBLE:
            if reader.remaining() != 4:
                raise ValueError("unexpected faction visibility packet length")
            index = _check_index(reader.read_u32())
            previous = self.standings.get(index, Standing())
            self.standings[index] = previous._replace(flags=(previous.flags or 0) | VISIBLE_FLAG)
            emit_data(world, "reputation_visibility", self._describe(index, self._catalog(world)))
        else:
            show_increase, changes = decode_standing(reader)
            catalog = self._catalog(world)
            observed = []
            for index, offset in changes.items():
                before = self.standings.get(index, Standing())
                if before.offset == offset:
                    continue
                self.standings[index] = before._replace(offset=offset)
                observed.append(dict(self._describe(index, catalog),
                                     change=offset - before.offset if before.offset is not None else None))
            if observed:
                emit_data(world, "reputation_changed", {"show_increase": show_increase, "factions": observed})

    def _reaction_rows(self, world):
        # Forced reactions also target factions without reputation slots.
        rows = []
        for faction, rank in sorted(self.reactions.items()):
            try:
                info = world.client_catalog.lookup("faction", faction)
            except (OSError, ValueError, struct.error):
                info = None
            rows.append({"faction_id": faction, "name": (info or {}).get("name"),
                         "rank_id": rank, "forced_rank": RANK_NAMES[rank]})
        return rows

    def query_reactions(self, world, args):
        if args:
            raise ValueError("usage: reputation-reactions")
        previous = self.reactions
        world.send_packet(REQUEST_REACTIONS, b"")
        # The realm replaces the entire list, even for another empty reply.
        if not world.play._wait(lambda: self.reactions is not previous, 4.0):
            return {"status": "unconfirmed", "factions": None}
        return {"status": "received", "factions": self._reaction_rows(world)}

    def for_faction(self, world, faction_id):
        catalog = self._catalog(world)
        for index, faction in catalog.items():
            if faction["faction_id"] == faction_id and index in self.standings:
                return self._describe(index, catalog)
        return None

    def _select(self, world, args):
        if not args or not self.received:
            raise ValueError("choose a faction after reputation data has arrived")
        if args == ["all=1"]:
            raise ValueError("choose a single faction")
        rows = self.query(world, args)["factions"]
        if len(rows) != 1 or not rows[0]["visible"]:
            raise ValueError("choose one visible faction from reputation by ID, name or index=N")
        return rows[0]

    def change_flag(self, world, args):
        if len(args) < 3 or args[-2] not in ("war", "inactive") or args[-1] not in ("on", "off"):
            raise ValueError("usage: reputation-flag NAME_OR_ID|index=N war|inactive on|off")
        row = self._select(world, args[:-2])
        index = row["index"]
        key = "at_war" if args[-2] == "war" else "inactive"
        wanted = args[-1] == "on"
        result = {"index": index, "faction_id": row["faction_id"], "name": row["name"],
                  "flag": key, "observed": row[key], "requested": wanted}
        if key == "at_war" and wanted and row["flags"] & PEACE_FORCED:
            return dict(result, status="peace_forced")
        pending = self.pending_flags.get(index, {})
        if key in pending and pending[key] == wanted:
            return dict(result, status="pending")
        if key not in pending and row[key] == wanted:
            return dict(result, status="unchanged")
        if key == "at_war":
            world.send_packet(SET_AT_WAR if wanted else SET_AT_PEACE, struct.pack("<B", index))
        else:
            world.send_packet(SET_INACTIVE, struct.pack("<IB", index, wanted))
        # The realm sends these flags at login. Standing updates contain
        # offsets only, so keep requests separate from observed flags.
        self.pending_flags.setdefault(index, {})[key] = wanted
        return dict(result, status="requested")

    @staticmethod
    def _selection(world, field, opcode, target, clear_value):
        def current():
            player = world.play.me()
            return player.u32(field) if player is not None else None

        before = current()
        if before is None:
            raise ValueError("wait for the character")
        if target is None:
            return "ok", before
        if before == target:
            return "unchanged", before
        world.send_packet(opcode, struct.pack("<I", target))
        if world.play._wait(lambda: current() == target, 5.0):
            return ("cleared" if target == clear_value else "changed"), target
        return "unconfirmed", current()

    def watch(self, world, field, args):
        target = None
        if args:
            target = NO_WATCH if args == ["off"] else self._select(world, args)["index"]
        status, index = self._selection(world, field, SET_WATCHED, target, NO_WATCH)
        if index == NO_WATCH:
            index = None
        faction = self._describe(index, self._catalog(world)) if index in self.standings else None
        return {"status": status, "index": index, "faction": faction,
                "requested_index": target if target != NO_WATCH else None}

    def lfg_bonus(self, world, field, args):
        catalog = self._catalog(world)
        choices = [self._describe(index, catalog) for index, state in sorted(self.standings.items())
                   if _is_visible(state.flags) and catalog.get(index, {}).get("lfg_bonus")]
        target = None
        if args == ["off"]:
            target = 0
        elif args:
            target = self._select(world, args)["faction_id"]
            if not target or not any(row["faction_id"] == target for row in choices):
                raise ValueError("choose a visible faction listed by lfg-bonus")
        status, selected = self._selection(world, field, SET_LFG_BONUS, target, 0)
        return {"status": status, "faction_id": selected or None, "requested_faction_id": target or None,
                "faction": self.for_faction(world, selected) if selected else None,
                "faction_data_available": bool(catalog), "choices": choices}

    def query(self, world, args):
        catalog = self._catalog(world)
        query = " ".join(args).strip().strip('"').casefold()
        if query.startswith("index="):
            index = _check_index(int(query.split("=", 1)[1]))
            selected = [index] if index in self.standings else []
        elif query == "all=1":
            selected = [index for index, state in self.standings.items()
                        if index in catalog or state.offset or state.flags or state.bonus]
        elif query.isdecimal():
            faction_id = int(query)
            selected = [index for index, row in catalog.items()
                        if row["faction_id"] == faction_id and index in self.standings]
        elif query:
            selected = [index for index, row in catalog.items()
                        if query in row["name"].casefold() and index in self.standings]
        else:
            selected = [index for index, state in self.standings.items() if _is_visible(state.flags)]
        return {"received": self.received, "faction_data_available": bool(catalog),
                "factions": [self._describe(index, catalog) for index in sorted(selected)]}
