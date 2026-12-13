"""Ordinary player duels. Tournament jousting has its own NPC protocol."""

import json
import math
import time

from wowcli.gameplay.spell_results import SPELL_FAILED_NAMES
from wowcli.session import emit_data


REQUESTED = 0x0022
COMPLETE = 0x1C0A
COUNTDOWN = 0x129F
WINNER = 0x10E1
IN_BOUNDS = 0x163A
OUT_OF_BOUNDS = 0x001A
PACKETS = {REQUESTED, COMPLETE, COUNTDOWN, WINNER, IN_BOUNDS, OUT_OF_BOUNDS}
_DUEL_SPELLS = (7266, 62875)


def _request(reader):
    # Spell::EffectDuel interleaves the arbiter (a) and initiator (i).
    mask = "a5 i4 i2 i7 a0 i5 a4 a6 i1 i3 i6 a7 a3 a2 a1 i0"
    order = "a5 a3 i7 i4 a7 i3 i6 i0 a4 i2 i1 a0 a2 a6 a1 i5"
    present = {key for key in mask.split() if reader.read_bit()}
    guids = {"i": 0, "a": 0}
    for key in order.split():
        if key in present:
            guids[key[0]] |= (reader.read_u8() ^ 1) << (int(key[1]) * 8)
    if not all(guids.values()):
        raise ValueError("missing duel participant or arbiter")
    return guids["i"], guids["a"]


def _winner(reader):
    # Player::DuelComplete runs on the loser and broadcasts to spectators too.
    fled = bool(reader.read_bit())
    lengths = (reader.read_bits(6), reader.read_bits(6))
    names = []
    for size in lengths:
        reader.read_u32()  # realm ID
        raw = reader.read_string(size)
        if not size or len(raw) != size:
            raise ValueError("invalid duel name")
        names.append(raw.decode("utf-8"))
    return {"winner": names[0], "loser": names[1], "fled_or_surrendered": fled}


def _target(world, arg):
    guid = world.resolve_target(arg)
    if guid is None:
        # Resolve visible player names only. A GUID skips all name queries.
        visible = [obj.guid for obj in world.play.objs.values()
                   if obj.kind == "player" and obj.guid != world.char_guid]
        world.social.resolve_names(world, visible)
        guid = next((g for g in visible if world.social.names.get(g, "").casefold() == arg.casefold()), None)
    player = world.play.objs.get(guid)
    if player is not None and player.kind == "player":
        return guid
    return None


class Duel:
    def __init__(self, arbiter_field, team_field):
        self.arbiter_field = arbiter_field
        self.team_field = team_field
        self.last_initiator = None
        self.proposed = None
        self.failure = None
        self.initiator = self.opponent = self.arbiter = None
        self.deadline = self.countdown_at = None
        self.out_of_bounds = False
        self.last = None

    def _team(self, world):
        player = world.play.objs.get(world.char_guid)
        if not self.arbiter or player is None:
            return None
        fields = player.fields
        flag = fields.get(self.arbiter_field, 0) | fields.get(self.arbiter_field + 1, 0) << 32
        if flag != self.arbiter:
            return None
        return fields.get(self.team_field) or None

    def snapshot(self, world):
        team = self._team(world)
        if not self.initiator:
            return {"status": "idle", "last_result": self.last}
        outgoing = self.initiator == world.char_guid
        if team:
            status = "active"
        elif self.deadline is not None:
            status = "countdown"
        else:
            status = "outgoing" if outgoing else "incoming"
        remaining = (max(0, math.ceil((self.deadline - time.monotonic()) * 1000))
                     if status == "countdown" else None)
        return {"status": status, "initiator_guid": str(self.initiator),
                "opponent_guid": str(self.opponent) if self.opponent else None,
                "opponent_name": world.social.names.get(self.opponent),
                "arbiter_guid": str(self.arbiter), "team": team, "countdown_ms": remaining,
                "out_of_bounds": self.out_of_bounds, "last_result": self.last}

    def _stop_attacks(self, world):
        # DUEL_SURRENDER can finish a duel without CombatStop on this realm.
        # The personal completion packet precedes the spectator winner broadcast.
        sent = []
        if not self.opponent or self.countdown_at is None:
            return sent
        play = world.play
        swing = play.melee.latest.get(world.char_guid)
        if swing and swing.active and swing.target == self.opponent:
            world.attack_stop()
            sent.append("melee")
        shot = play.auto_repeat.latest.get(world.char_guid)
        if (shot and shot[0] >= self.countdown_at and shot[1]["status"] == "fired"
                and shot[1]["target_guid"] == str(self.opponent)):
            world.cancel_auto_repeat()
            play.auto_shot.discard(self.opponent)
            sent.append("auto_repeat")
        return sent

    def receive(self, world, op, reader):
        if op == REQUESTED:
            self.initiator, self.arbiter = _request(reader)
            self.last_initiator = self.initiator
            self.opponent = self.proposed if self.initiator == world.char_guid else self.initiator
            self.proposed = self.last = self.deadline = self.countdown_at = None
            self.out_of_bounds = False
            world.events.append(("duel_requested", self.initiator))
            world.emit("duel_requested", frm=self.initiator)
        elif op == COUNTDOWN:
            duration = reader.read_u32()
            if not self.initiator:
                return
            self.countdown_at = time.monotonic()
            self.deadline = self.countdown_at + duration / 1000
            world.events.append(("duel_countdown", None))
            world.emit("duel_countdown", duration_ms=duration)
        elif op in (IN_BOUNDS, OUT_OF_BOUNDS):
            if not self.initiator:
                return
            self.out_of_bounds = op == OUT_OF_BOUNDS
        elif op == COMPLETE:
            completed = bool(reader.read_bit())
            self.last = {"status": "completed" if completed else "interrupted",
                         "opponent_guid": str(self.opponent) if self.opponent else None}
            if completed:
                self.last["stop_requests"] = self._stop_attacks(world)
            self.initiator = self.arbiter = self.opponent = self.proposed = None
            self.deadline = self.countdown_at = None
            self.out_of_bounds = False
            world.events.append(("duel_complete", None))
            world.emit("duel_complete", completed=int(completed))
        elif op == WINNER:
            result = _winner(reader)
            world.events.append(("duel_winner", None))
            world.emit("duel_winner", fled=int(result["fled_or_surrendered"]),
                       opponent=json.dumps(result["winner"]), self_name=json.dumps(result["loser"]))
            if not self.last or self.last["status"] != "completed":
                return
            if world.char_name not in (result["winner"], result["loser"]):
                return
            self.last.update(result, status="won" if world.char_name == result["winner"] else "lost")
        emit_data(world, "duel_update", self.snapshot(world))

    def cast_failed(self, spell, reason):
        if self.proposed is not None and spell in _DUEL_SPELLS:
            self.failure = {"spell_id": spell, "reason_code": reason,
                            "reason": SPELL_FAILED_NAMES.get(reason, "UNKNOWN").lower()}
            self.proposed = None

    def challenge(self, world, target):
        if self.initiator:
            return {"status": "busy", "request_sent": False}
        guid = _target(world, target)
        if not guid or guid == world.char_guid:
            return {"status": "not_visible" if not guid else "self", "request_sent": False}
        if self.initiator:  # A request may have arrived during name lookup.
            return {"status": "busy", "request_sent": False}
        self.failure = None
        world.duel(guid & 0xFFFFFFFFFFFF)
        world.play._wait(lambda: self.initiator or self.failure, 3)
        sent = {"request_sent": True, "target_guid": str(guid)}
        if self.failure:
            return dict(sent, status="rejected", **self.failure)
        confirmed = self.initiator == world.char_guid and self.opponent == guid
        return dict(sent, status="requested" if confirmed else "unconfirmed")

    def answer(self, world, action):
        current = self.snapshot(world)["status"]
        allowed = {"accept": ("incoming",), "decline": ("incoming",),
                   "cancel": ("outgoing",), "forfeit": ("active",)}
        if current not in allowed[action]:
            return {"status": "no_invitation" if action in ("accept", "decline") else "not_available",
                    "request_sent": False}
        accept = action == "accept"
        flag = self.arbiter
        world.duel_response((self.opponent or self.initiator) & 0xFFFFFFFFFFFF, accepted=accept)
        world.play._wait(lambda: self.arbiter != flag or (accept and self.deadline is not None), 3)
        status = "unconfirmed"
        if self.arbiter == flag and accept and self.deadline is not None:
            status = "accepted"
        elif self.arbiter is None and self.last:
            if self.last["status"] == "completed":
                world.play._wait(lambda: self.last and self.last["status"] != "completed", 1)
            if self.last:
                status = self.last["status"]
        return {"status": status, "request_sent": True}

    def execute(self, world, verb, args):
        if verb == "duel":
            if len(args) != 1:
                raise ValueError("usage: duel NAME_OR_GUID")
            result = self.challenge(world, args[0])
        elif verb == "duel-state":
            if args:
                raise ValueError("usage: duel-state")
            emit_data(world, "duel_state", self.snapshot(world))
            return
        else:
            if args and (verb != "duel-accept" or len(args) != 1 or args[0].lower() != "decline"):
                raise ValueError("usage: duel-accept [decline] | duel-cancel | duel-forfeit")
            action = "decline" if args else verb.removeprefix("duel-")
            result = self.answer(world, action)
            result["action"] = action
        emit_data(world, "duel_result", dict(result, command=verb, duel=self.snapshot(world)))
