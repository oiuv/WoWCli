"""Observe and control the native Karazhan chess event."""

import math
import time

from wowcli.gameplay import chess_packets
from wowcli.session import emit_data


MAP_ID = 532
DEFAULT_TIMEOUT = 45
_TILES = {17208, 17305}
_ROLES = ("pawn", "knight", "bishop", "rook", "queen", "king")
_PIECES = {
    **{entry: ("alliance", role) for entry, role in zip((17211, 21664, 21682, 21160, 21683, 21684), _ROLES)},
    **{entry: ("horde", role) for entry, role in zip((17469, 21748, 21747, 21726, 21750, 21752), _ROLES)},
}
_MOVE_SPELLS = {37144, 37146, 37148, 37151, 37152, 37153}
_FACING_SPELL = 30284
_RELEASE = 0x07000003
_INTERACT_RANGE = 3.5
_ON_SQUARE = 1.45
# Alliance's rook corner and the file and rank offsets from the 18414 square spawns.
_CORNER = (-11108.1, -1873.0, 220.75)
_FILES = "ABCDEFGH"
_GRID = {
    f"{file}{rank + 1}": (_CORNER[0] + column * 3.49 + rank * 4.35,
                           _CORNER[1] - column * 4.40 + rank * 3.46, _CORNER[2])
    for column, file in enumerate(_FILES) for rank in range(8)
}
_USAGE = ("usage: chess status|release | control|move|face SQUARE | cast SLOT [target=SQUARE] "
          "[timeout=SECONDS]")


def _square(position, cells):
    if position is None or not cells:
        return None
    label = min(cells, key=lambda item: math.dist(position, cells[item]))
    return label if math.dist(position, cells[label]) <= _ON_SQUARE else None


class Board:
    def __init__(self, play):
        self.cells = {}
        self.pieces = {}
        for obj in play.objs.values():
            if obj.kind == "unit" and obj.entry in _TILES:
                label = _square(obj.position(), _GRID)
                if label is not None:
                    self.cells[label] = obj.position()
        self.units = [obj for obj in play.objs.values()
                      if obj.kind == "unit" and obj.entry in _PIECES and obj.alive()]
        for obj in self.units:
            label = _square(obj.position(), self.cells)
            if label is not None:
                self.pieces[label] = obj

    def snapshot(self):
        rows = []
        for label, obj in sorted(self.pieces.items()):
            team, piece = _PIECES[obj.entry]
            rows.append({"square": label, "guid": str(obj.guid), "entry": obj.entry, "team": team,
                         "piece": piece, "health": obj.health, "max_health": obj.max_health})
        return {"squares_observed": len(self.cells), "pieces": rows}


def _controlled(play):
    obj = play.objs.get(play.controlled_guid())
    return obj if obj is not None and obj.entry in _PIECES and obj.kind == "unit" else None


def _actions(play, piece):
    bar = play.control_bar
    if bar is None or bar.owner != piece.guid:
        return {}
    return {slot: spell for slot, (spell, kind) in enumerate(bar.buttons, 1)
            if spell and kind in (0x01, 0x81, 0xC1)}


def _control(world, label, deadline):
    play = world.play
    if _controlled(play) is not None:
        return {"status": "already_controlling"}
    if play.controlled_guid() or play.vehicle or play.flight.airborne or play.on_taxi() or play.is_dead():
        return {"status": "character_unavailable"}
    piece = Board(play).pieces.get(label)
    if piece is None:
        return {"status": "piece_unavailable"}

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def position():
        obj = Board(play).pieces.get(label)
        return obj.position() if obj is not None and obj.guid == piece.guid else None

    def unavailable():
        return world.map_id != MAP_ID or play.is_dead() or play.controlled_guid()

    point = piece.position()
    if world.pos is None or point is None:
        return {"status": "position_unavailable"}
    if math.dist(world.pos, point) > _INTERACT_RANGE:
        reached = play.walk_to(position, _INTERACT_RANGE, "chess", ["control", label],
                               timeout=remaining(), abort_fn=unavailable, fail="return", require_path=True)
        if reached != "ok":
            return {"status": "piece_unreachable" if remaining() else "timed_out"}
    point = position()
    if unavailable() or point is None or not remaining() or math.dist(world.pos, point) > 4:
        return {"status": "piece_unavailable"}
    world.gossip = None
    play.face(point)
    world.gossip_hello(piece.guid)
    play._wait(lambda: unavailable() or (world.gossip and world.gossip["guid"] == piece.guid), min(6, remaining()))
    menu = world.gossip
    if unavailable() or not menu or menu["guid"] != piece.guid:
        return {"status": "control_menu_unconfirmed"}
    if not any(o["id"] == 0 and not o["coded"] and not o["money"] for o in menu["options"]):
        return {"status": "control_option_unavailable"}
    if not remaining():
        return {"status": "timed_out"}
    world.gossip_select(0, piece.guid, menu["menu"])
    play._wait(lambda: play.controlled_guid() == piece.guid and bool(_actions(play, piece)),
               min(8, remaining()))
    if play.controlled_guid() != piece.guid:
        return {"status": "control_unconfirmed"}
    return {"status": "controlling", "piece_guid": str(piece.guid),
            "actions": [{"slot": slot, "spell_id": spell} for slot, spell in _actions(play, piece).items()]}


def _cast(world, piece, spell, deadline, writer, byte_seq, *, target=None, destination=None):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return {"status": "timed_out"}
    with world.casts.expect(spell=spell, caster_guid=piece.guid) as sequence:
        payload = chess_packets.pet_cast(writer, byte_seq, piece.guid, spell, sequence,
                                         target=target, destination=destination)
        world.send_packet(chess_packets.PET_CAST_SPELL, payload)
        world.play._wait(lambda: world.casts.result is not None or world.play.controlled_guid() != piece.guid,
                         min(8, remaining))
        return world.casts.result or {"status": "cast_unconfirmed", "spell_id": spell}


def _operate(world, action, options, deadline, writer, byte_seq):
    play = world.play
    piece = _controlled(play)
    if piece is None:
        return {"status": "not_controlling"}
    if action == "release":
        play.pet_action(piece.guid, _RELEASE)
        play._wait(lambda: play.controlled_guid() != piece.guid, max(0.0, deadline - time.monotonic()))
        return {"status": "released" if play.controlled_guid() != piece.guid else "release_unconfirmed",
                "piece_guid": str(piece.guid)}

    actions = _actions(play, piece)
    if not actions:
        return {"status": "action_bar_unavailable"}
    board = Board(play)
    label = None
    if action == "cast":
        spell = actions.get(int(options[0]))
        if spell in _MOVE_SPELLS or spell == _FACING_SPELL:
            return {"status": "use_move_or_face", "spell_id": spell}
        if len(options) == 2:
            label = options[1][7:].upper()
    else:
        supported = _MOVE_SPELLS if action == "move" else {_FACING_SPELL}
        spell = next((value for value in actions.values() if value in supported), None)
        label = options[0].upper()
    if spell is None:
        return {"status": "action_unavailable"}
    destination = board.cells.get(label) if label is not None else None
    if label is not None and destination is None:
        return {"status": "square_unavailable", "square": label}
    occupant = board.pieces.get(label)
    if action == "move" and occupant is not None:
        return {"status": "already_at_square" if occupant.guid == piece.guid else "square_occupied",
                "square": label}
    target = occupant.guid if action == "cast" and occupant is not None else None
    confirmed = _cast(world, piece, spell, deadline, writer, byte_seq, target=target, destination=destination)
    result = {"status": confirmed["status"], "spell_id": spell, "piece_guid": str(piece.guid),
              "square": label, "cast": confirmed}
    if action == "move" and confirmed["status"] == "executed":
        def arrived():
            point = piece.position()
            return point is not None and math.dist(point, destination) <= _ON_SQUARE
        play._wait(lambda: arrived() or play.controlled_guid() != piece.guid,
                   min(10, max(0.0, deadline - time.monotonic())))
        result.update(status="moved" if arrived() else "movement_unconfirmed", position=piece.position())
    return result


def execute(world, args, writer, byte_seq):
    parts = list(args)
    timeout = DEFAULT_TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    if not parts:
        raise ValueError(_USAGE)
    action, *options = parts
    if action in ("status", "release"):
        valid = not options
    elif action in ("control", "move", "face"):
        valid = len(options) == 1 and options[0].upper() in _GRID
    elif action == "cast":
        valid = (len(options) in (1, 2) and options[0].isascii() and options[0].isdecimal()
                 and 1 <= int(options[0]) <= 10
                 and (len(options) == 1 or options[1].startswith("target=") and options[1][7:].upper() in _GRID))
    else:
        valid = False
    if not valid:
        raise ValueError(_USAGE)

    deadline = time.monotonic() + timeout
    if world.map_id != MAP_ID:
        result = {"status": "outside_karazhan"}
    elif action == "status":
        board = Board(world.play)
        piece = _controlled(world.play)
        result = dict(board.snapshot(), status="inside", controlled_guid=str(piece.guid) if piece else None,
                      actions=[{"slot": slot, "spell_id": spell}
                               for slot, spell in (_actions(world.play, piece).items() if piece else ())])
    elif action == "control":
        result = dict(_control(world, options[0].upper(), deadline), square=options[0].upper())
    else:
        result = _operate(world, action, options, deadline, writer, byte_seq)
    emit_data(world, "chess_result", dict(result, action=action, map_id=world.map_id))
