"""Current character's rated PvP record and weekly conquest, build 18414."""

import struct

from wowcli.session import emit_data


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
    return {"earned": total, "cap": cap, "remaining": max(0, cap - total),
            "arena_or_random_bg": {"earned": arena, "cap": arena_cap},
            "rated_battleground": {"earned": rated, "cap": rated_cap},
            "win_reward": {"arena": arena_win, "rated_battleground": rated_win}}


DECODERS = {RATINGS: decode_ratings, REWARDS: decode_rewards}


class PvpRecord:
    def __init__(self):
        self.replies = {}

    def receive(self, opcode, body):
        self.replies[opcode] = DECODERS[opcode](body)

    def execute(self, world, args):
        if args:
            raise ValueError("usage: pvp-record")
        self.replies.clear()
        world.send_packet(REQUEST_RATINGS, b"")
        world.send_packet(REQUEST_REWARDS, b"")
        world.play._wait(lambda: len(self.replies) == len(DECODERS), 4.0)
        status = "received" if len(self.replies) == len(DECODERS) else "partial" if self.replies else "unconfirmed"
        emit_data(world, "pvp_record", {"status": status, "brackets": self.replies.get(RATINGS),
                                       "weekly_conquest": self.replies.get(REWARDS)})
