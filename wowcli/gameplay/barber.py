"""Use the native 18414 barbershop and confirm appearance and fee updates."""

import math
import struct

from wowcli.gameplay import targeting
from wowcli.session import emit_data


ALTER_APPEARANCE = 0x07F0
OPEN, RESULT = 0x1222, 0x0C3F
REPLIES = {OPEN, RESULT}
COMMANDS = {"barber-options", "barber-sit", "barber-style"}
_CHAIR, _REACH = 32, 5
_SEATED = {4, 5, 6}
_STYLES = ("hair", "facial", "skin")
_WHERE = "move within five yards of a visible barber chair"
_STYLE_USAGE = "usage: barber-style hair=STYLE_ID|color=INDEX|facial=STYLE_ID|skin=STYLE_ID [confirm=1] [wait=SECONDS]"
_RESULT_NAMES = {0: "success", 1: "insufficient_money", 2: "not_seated"}
_FLOAT = struct.Struct("<f")


def _price(base, present, desired):
    multipliers = []
    if present["hair"] != desired["hair"]:
        multipliers.append(1.0)
    elif present["color"] != desired["color"]:
        multipliers.append(0.5)
    for key in ("facial", "skin"):
        if present[key] != desired[key]:
            multipliers.append(0.75)
    total = 0.0
    for multiplier in multipliers:
        amount, = _FLOAT.unpack(_FLOAT.pack(base * multiplier))
        total, = _FLOAT.unpack(_FLOAT.pack(total + amount))
    return int(total)


def _current(player, appearance_field, facial_field):
    appearance = player.u32(appearance_field)
    return {"hair": (appearance >> 16) & 0xFF, "color": appearance >> 24,
            "facial": player.u32(facial_field) & 0xFF, "skin": appearance & 0xFF}


def _chairs(world):
    candidates = []
    if world.pos is not None:
        for obj in world.play.objs.values():
            if obj.kind != "go" or obj.go_type != _CHAIR:
                continue
            location = obj.position()
            if location is not None:
                distance = math.dist(location, world.pos)
                if distance <= _REACH:
                    candidates.append((distance, obj.guid))
    return sorted(candidates)


def _wait_arg(options):
    timeout = float(options.get("wait", "3"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("wait must be finite and positive")
    return timeout


def _style_id(rows, key, value, requested):
    if key in requested:
        selected = next((row for row in rows[key] if row["id"] == requested[key]), None)
        if selected is None:
            raise ValueError(f"choose a {key} style ID listed by barber-options for this character")
        return selected["id"], selected["value"]
    if key == "skin":
        return 0, value
    current = next((row for row in rows[key] if row["value"] == value), None)
    if current is None:
        raise ValueError(f"the current {key} has no matching style ID. Choose one from barber-options")
    return current["id"], value


class BarberShop:
    def __init__(self):
        self.opens = 0
        self.result = None

    def receive(self, op, body):
        if op == OPEN:
            if body:
                raise ValueError("invalid barbershop opening packet")
            self.opens += 1
        else:
            self.result, = struct.unpack("<I", body)

    def _sit(self, world, tokens, options):
        if len(tokens) > 1 or options.keys() - {"wait"}:
            raise ValueError("usage: barber-sit [CHAIR_GUID] [wait=SECONDS]")
        timeout = _wait_arg(options)
        guid = targeting.resolve(world, tokens[0]) if tokens else None
        choices = [key for _, key in _chairs(world) if not tokens or key == guid]
        if not choices:
            raise ValueError(_WHERE)
        before = self.opens
        world.gameobject_use(choices[0])
        ready = world.play._wait(
            lambda: self.opens > before and world.play.posture.current(world) in _SEATED, timeout,
        )
        emit_data(world, "barber_sit", {"chair_guid": str(choices[0]), "status": "ready" if ready else "unconfirmed"})

    def execute(self, world, fields, verb, args, tokens, options):
        if len(args) != len(tokens) + len(options):
            raise ValueError("supply each option once")
        if verb == "barber-sit":
            self._sit(world, tokens, options)
            return

        appearance_field, facial_field, unit_bytes, level_field = fields
        player = world.play.me()
        if player is None:
            raise ValueError("wait for character state")
        race_gender = player.u32(unit_bytes)
        race, gender = race_gender & 0xFF, race_gender >> 24
        present = _current(player, appearance_field, facial_field)
        try:
            choices, colors = world.client_catalog.barber_options(race, gender)
        except (OSError, ValueError, struct.error) as exc:
            raise ValueError(f"unable to load build 18414 barber options: {exc}") from exc
        try:
            base = world.client_catalog.barber_cost(player.u32(level_field))
        except (OSError, ValueError, struct.error):
            base = None
        if base is not None and (not math.isfinite(base) or base < 0):
            base = None
        wallet = world.play.money_copper()
        if verb == "barber-options":
            if args:
                raise ValueError("usage: barber-options")
            emit_data(world, "barber_options", {
                "race": race, "gender": gender, "current": present, "styles": choices, "base_price_copper": base,
                "money_copper": wallet, "chairs": [{"guid": str(guid), "distance": round(distance, 2)}
                                                   for distance, guid in _chairs(world)],
            })
            return

        keys = {*_STYLES, "color"}
        requested = {key: options[key] for key in keys if key in options}
        if (tokens or not requested or options.keys() - keys - {"confirm", "wait"}
                or options.get("confirm", "0") not in ("0", "1") or not all(x.isdecimal() for x in requested.values())):
            raise ValueError(_STYLE_USAGE)
        selections = {key: int(value) for key, value in requested.items()}
        timeout = _wait_arg(options)
        ids, desired = {}, dict(present)
        for key in _STYLES:
            ids[key], desired[key] = _style_id(choices, key, present[key], selections)
        desired["color"] = selections.get("color", present["color"])
        hair_changes = (desired["hair"], desired["color"]) != (present["hair"], present["color"])
        if hair_changes and desired["color"] not in colors.get(desired["hair"], ()):
            raise ValueError("choose a hair color index listed for the requested haircut in barber-options")

        price = _price(base, present, desired) if base is not None else None
        view = {"requested": desired, "current": present, "style_ids": ids, "price_copper": price,
                "money_copper": wallet, "observed_fee_copper": None, "server_result": None, "sent": False}
        if desired == present:
            view.update(status="unchanged", price_copper=0)
        elif options.get("confirm") != "1":
            view.update(status="quote")
        elif price is None:
            raise ValueError("barber price table is unavailable")
        elif wallet < price:
            view.update(status="insufficient_money")
        elif not _chairs(world) or world.play.posture.current(world) not in _SEATED:
            raise ValueError("sit in a barber chair with barber-sit first")
        else:
            self.result = None
            world.send_packet(ALTER_APPEARANCE, struct.pack("<4I", ids["skin"], desired["color"], ids["hair"], ids["facial"]))

            def observed():
                current_player = world.play.me()
                if self.result is None:
                    return False
                if self.result:
                    return True
                after = world.play.money_copper()
                return (current_player is not None and after is not None
                        and _current(current_player, appearance_field, facial_field) == desired and wallet - after == price)

            confirmed = world.play._wait(observed, timeout)
            current_player = world.play.me()
            after = world.play.money_copper()
            status = "unconfirmed"
            if confirmed:
                status = "confirmed" if self.result == 0 else "rejected"
            view.update(
                status=status, current=_current(current_player, appearance_field, facial_field) if current_player else None,
                money_copper=after, observed_fee_copper=wallet - after if after is not None else None,
                server_result={"code": self.result, "reason": _RESULT_NAMES.get(self.result, "unknown")}
                if self.result is not None else None, sent=True,
            )
        emit_data(world, "barber_style", view)
