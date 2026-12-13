"""Current character's rated PvP record and weekly conquest, build 18414."""

import math
import struct

from wowcli.session import emit_data


SEASON = 0x069B
REQUEST_OPTIONS, OPTIONS = 0x0A22, 0x080A
REQUEST_FORMULA, FORMULA = 0x0365, 0x0EAB
REQUEST_RATINGS, RATINGS = 0x0826, 0x0EBA
REQUEST_REWARDS, REWARDS = 0x0375, 0x08AA
BRACKETS = ("arena_2v2", "arena_3v3", "arena_5v5", "rated_battleground")


def decode_ratings(body):
    # HandleRequestRatedBgStats always sends all four RatedPvpSlot rows.
    if len(body) != len(BRACKETS) * 32:
        raise ValueError("invalid rated PvP record size")
    result = {}
    for bracket, values in zip(BRACKETS, struct.iter_unpack("<8I", body)):
        _, season_wins, games, rating, week_wins, week_best, week_games, best = values
        result[bracket] = {"rating": rating,
                           "week": {"wins": week_wins, "games": week_games, "best_rating": week_best},
                           "season": {"wins": season_wins, "games": games, "best_rating": best}}
    return result


def decode_rewards(body):
    # Player::SendPvpRewards uses whole points and repeats the arena counters.
    cap, arena, rated, _, rated_win, arena_cap, arena_win, rated_cap, total, _ = struct.unpack("<10I", body)
    # Player::ModifyCurrencyMetaConquest applies the pool limit and the shared limit.
    remaining = max(0, cap - total)
    available = {"arena_or_random_bg": min(remaining, max(0, arena_cap - arena)),
                 "rated_battleground": min(remaining, max(0, rated_cap - rated))}
    return {"earned": total, "cap": cap, "remaining": remaining, "remaining_by_source": available,
            "arena_or_random_bg": {"earned": arena, "cap": arena_cap},
            "rated_battleground": {"earned": rated, "cap": rated_cap},
            "win_reward": {"arena": arena_win, "rated_battleground": rated_win}}


def decode_options(body):
    # HandleRequestPvpOptions sends five unnamed bits, most significant first.
    flags, = struct.unpack("<B", body)
    return [bool(flags & (0x80 >> index)) for index in range(5)]


def decode_formula(body):
    minimum, exponent, numerator, maximum, base = struct.unpack("<IffIf", body)
    if minimum > maximum or not all(math.isfinite(value) for value in (exponent, numerator, base)):
        raise ValueError("invalid conquest formula constants")
    return {"minimum_per_week": minimum, "maximum_per_week": maximum,
            "exponential_coefficient": exponent, "numerator": numerator, "base_coefficient": base}


DECODERS = {RATINGS: decode_ratings, REWARDS: decode_rewards, OPTIONS: decode_options, FORMULA: decode_formula}
REPLIES = set(DECODERS) | {SEASON}
RECORD = ((REQUEST_RATINGS, RATINGS), (REQUEST_REWARDS, REWARDS))
RULES = ((REQUEST_OPTIONS, OPTIONS), (REQUEST_FORMULA, FORMULA))


class PvpRecord:
    def __init__(self):
        self.season = None
        self.replies = {}

    def receive(self, opcode, body):
        if opcode == SEASON:
            previous, current = struct.unpack("<II", body)
            self.season = {"previous": previous, "current": current}
        else:
            self.replies[opcode] = DECODERS[opcode](body)

    def execute(self, world, args):
        if args and args != ["rules"]:
            raise ValueError("usage: pvp-record [rules]")
        requests = RECORD + RULES if args else RECORD
        self.replies.clear()
        for request, _ in requests:
            world.send_packet(request, b"")

        def complete():
            return all(reply in self.replies for _, reply in requests)

        world.play._wait(complete, 4.0)
        received = any(reply in self.replies for _, reply in requests)
        status = "received" if complete() else "partial" if received else "unconfirmed"
        result = {"status": status, "season": self.season, "brackets": self.replies.get(RATINGS),
                  "weekly_conquest": self.replies.get(REWARDS)}
        if args:
            result["rules"] = {"option_bits": self.replies.get(OPTIONS),
                               "conquest_formula": self.replies.get(FORMULA)}
        emit_data(world, "pvp_record", result)
