"""Decode the 18414 PvP scoreboard shared by battlegrounds and arenas."""

from wowcli.packet import PacketGuid


REPLY = 0x1E8F
REQUEST = 0x14C2
TEAMS = ("horde", "alliance")
WINNERS = {0: "horde", 1: "alliance", 2: "draw"}
FLAGS = ("flag_captures", "flag_returns")
BASES = ("bases_assaulted", "bases_defended")
CUSTOM_STATS = {
    30: ("graveyards_assaulted", "graveyards_defended", "towers_assaulted", "towers_defended", "mines_captured"),
    489: FLAGS,
    529: BASES,
    566: ("flag_captures",),
    607: ("demolishers_destroyed", "gates_destroyed"),
    628: BASES,
    726: FLAGS,
    727: ("mine_cart_captures",),
    761: BASES,
    998: ("orb_handles", "orb_score"),
    1105: ("carts_captured", "carts_returned", "mines_assaulted", "mines_defended"),
}


def _player_mask(reader):
    guid = PacketGuid()
    guid.masks(reader, (6,))
    team = TEAMS[reader.read_bit()]
    rating_change = bool(reader.read_bit())
    guid.masks(reader, (0,))
    if reader.read_bit():
        raise ValueError("unsupported PvP player MMR change")
    guid.masks(reader, (7,))
    if reader.read_bit():
        raise ValueError("unsupported PvP player pre-match MMR")
    guid.masks(reader, (3,))
    if reader.read_bit():
        raise ValueError("unsupported PvP player pre-match rating")
    guid.masks(reader, (4, 1))
    custom_count = reader.read_bits(22)
    in_world = bool(reader.read_bit())
    battleground = bool(reader.read_bit())
    guid.masks(reader, (5, 2))
    return guid, team, rating_change, custom_count, in_world, battleground


def _player_score(reader, map_id, mask):
    guid, team, rating_change, custom_count, in_world, battleground = mask
    score = {"team": team, "in_world": in_world, "healing_done": reader.read_u32()}
    guid.seqs(reader, (4, 5, 2))
    if battleground:
        score.update(deaths=reader.read_u32(), honorable_kills=reader.read_u32(), bonus_honor=reader.read_u32())

    guid.seqs(reader, (3,))
    score.update(damage_done=reader.read_u32(), killing_blows=reader.read_u32())
    if rating_change:
        score["rating_change"] = reader.read_i32()
    guid.seqs(reader, (1, 6, 7, 0))
    score.update(guid=str(guid.value()), specialization_id=reader.read_i32())
    if custom_count * 4 > reader.remaining():
        raise ValueError("PvP objective stats exceed packet size")

    values = [reader.read_u32() for _ in range(custom_count)]
    names = CUSTOM_STATS.get(map_id, ())
    score["objectives"] = dict(zip(names, values)) if custom_count == len(names) else {}
    score["objective_values"] = values
    return score


def decode(reader, map_id):
    team_counts = {"alliance": reader.read_u8(), "horde": reader.read_u8()}
    finished = bool(reader.read_bit())
    if reader.read_bit():
        raise ValueError("unsupported PvP scoreboard header")
    rated_arena = bool(reader.read_bit())
    count = reader.read_bits(19)
    # Each score has a 37-bit mask and at least four uint32 fields.
    if count * 20 > reader.remaining():
        raise ValueError("PvP score count exceeds packet size")
    masks = [_player_mask(reader) for _ in range(count)]
    players = [_player_score(reader, map_id, mask) for mask in masks]
    ratings = None
    if rated_arena:
        alliance_new, horde_new, alliance_mmr, horde_old, alliance_old, horde_mmr = (
            reader.read_u32() for _ in range(6)
        )
        ratings = {
            "alliance": {"old": alliance_old, "new": alliance_new, "mmr": alliance_mmr},
            "horde": {"old": horde_old, "new": horde_new, "mmr": horde_mmr},
        }
    winner_code = reader.read_u8() if finished else None
    if reader.remaining():
        raise ValueError("unexpected PvP scoreboard trailer")
    return {
        "team_counts": team_counts, "finished": finished, "rated_arena": rated_arena,
        "players": players, "ratings": ratings, "winner": WINNERS.get(winner_code), "winner_code": winner_code,
    }


def refresh_player(world, timeout, *, allow_finished=False):
    if not world.pvp_match.refresh_scoreboard(world, timeout):
        return None
    score = world.pvp_match.scoreboard
    if score["finished"] and not allow_finished:
        return None
    return next((row for row in score["players"] if row["guid"] == str(world.char_guid)), None)
