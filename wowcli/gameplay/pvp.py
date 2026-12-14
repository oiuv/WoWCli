"""Current battleground, arena and outdoor battlefield observations."""

import time

from wowcli.gameplay import (
    pvp_alterac, pvp_bases, pvp_conquest, pvp_deepwind, pvp_eye, pvp_flags, pvp_halaa, pvp_hellfire,
    pvp_markers,
    pvp_mines, pvp_objects, pvp_roster, pvp_scoreboard, pvp_sight, pvp_silithus, pvp_strand, pvp_strand_siege, pvp_temple,
    pvp_terokkar, pvp_tol_barad,
    pvp_wintergrasp, pvp_zangarmarsh,
)
from wowcli.gameplay import pvp_sewers, world_states
from wowcli.session import emit_data


INIT_STATES, UPDATE_STATE = 0x1560, 0x121B
PLAY_SOUND = 0x102A
BATTLEFIELD_EXIT = 0x0343
CARRIER_POSITIONS = pvp_markers.CARRIER_POSITIONS
ROSTER_REPLIES = pvp_roster.REPLIES
ARENA_MAPS = {559, 562, 572, 617, 618, 980, 1134}
BATTLEGROUND_MAPS = set(pvp_scoreboard.CUSTOM_STATS)
ARENA_FIELDS = {0xE10: "horde_alive", 0xE11: "alliance_alive"}
RING_OF_VALOR_FIELDS = {0xE10: "alliance_alive", 0xE11: "horde_alive"}
TEAM_FLAG_MAPS = {489, 726}  # Warsong Gulch and Twin Peaks
FLAG_CARRIER_MAPS = TEAM_FLAG_MAPS | {pvp_eye.MAP_ID}
TEAM_FLAG_OWNERS = {field: owner for owner, field in pvp_flags.TEAM_FLAG_FIELDS.items()}
TEAM_FLAG_FIELDS = {field: f"{owner}_flag_position" for field, owner in TEAM_FLAG_OWNERS.items()}
FLAG_OWNER_BY_CARRIER = {"alliance": "horde", "horde": "alliance"}
# In live updates, these slots identify the carrier's team, opposite the flag's owner.
TEAM_FLAG_CARRIER_FIELDS = {2338: 1545, 2339: 1546}
TEAM_FLAG_SCORE_FIELDS = {
    1581: "alliance_captures", 1582: "horde_captures", 1601: "capture_limit",
    4247: "match_timer_visible", 4248: "match_minutes_remaining",
}
TEAM_FLAG_RESPAWN_SOUND = 8232
OBJECTIVE_ICON_FIELDS = {
    map_id: {(field, 1): point for field, point in fields.items()}
    for map_id, fields in {**pvp_bases.POINT_FIELDS, pvp_eye.MAP_ID: pvp_eye.POINT_FIELDS}.items()
}
OBJECTIVE_ICON_FIELDS.update({
    pvp_deepwind.MAP_ID: pvp_deepwind.POINT_FIELDS,
    pvp_conquest.MAP_ID: pvp_conquest.ICON_FIELDS,
    pvp_strand.MAP_ID: pvp_strand.ICON_FIELDS,
    pvp_alterac.MAP_ID: pvp_alterac.ICON_FIELDS,
})


OUTDOOR_BATTLEFIELDS = {
    (battlefield.MAP_ID, battlefield.ZONE_ID): battlefield
    for battlefield in (pvp_halaa, pvp_hellfire, pvp_silithus, pvp_terokkar, pvp_tol_barad,
                        pvp_wintergrasp, pvp_zangarmarsh)
}
OUTDOOR_MAPS = {map_id for map_id, _ in OUTDOOR_BATTLEFIELDS}


def _mode(map_id):
    if map_id in ARENA_MAPS:
        return "arena"
    if map_id in BATTLEGROUND_MAPS:
        return "battleground"
    if map_id in OUTDOOR_MAPS:
        return "outdoor_battlefield"
    return None


def _fields(map_id):
    if map_id == 618:
        return RING_OF_VALOR_FIELDS
    if map_id in pvp_bases.POINT_FIELDS:
        return pvp_bases.TEAM_FIELDS
    if map_id in TEAM_FLAG_MAPS:
        return TEAM_FLAG_SCORE_FIELDS
    if map_id == pvp_eye.MAP_ID:
        return pvp_eye.WORLD_FIELDS
    if map_id == pvp_temple.MAP_ID:
        return pvp_temple.WORLD_FIELDS
    if map_id == pvp_mines.MAP_ID:
        return pvp_mines.WORLD_FIELDS
    if map_id == pvp_deepwind.MAP_ID:
        return pvp_deepwind.WORLD_FIELDS
    if map_id == pvp_conquest.MAP_ID:
        return pvp_conquest.WORLD_FIELDS
    if map_id == pvp_strand.MAP_ID:
        return pvp_strand.WORLD_FIELDS
    if map_id == pvp_alterac.MAP_ID:
        return pvp_alterac.WORLD_FIELDS
    return ARENA_FIELDS if map_id in ARENA_MAPS else {}


def decode_initial_states(reader, current_map):
    if _mode(current_map) is None:
        return None
    return world_states.decode_initial(reader, current_map)


class PvpMatch:
    def __init__(self):
        self.last_result = None
        self.reset()

    def reset(self):
        self.roster = pvp_roster.MatchRoster()
        self.world_states = {}
        self.flag_positions = {}
        self.flag_carriers = []
        self.netherstorm_flag = None
        self.eye_capture_point = None
        self.orb_carriers = []
        self.deepwind_carried = {}
        self.deepwind_carriers = []
        self.objective_icons = {}
        self.scoreboard = None
        self.outdoor_zone = None
        self.outdoor_state_pending = {}
        self.sewers_waterfall = None
        self.start_countdown = None

    def receive_roster(self, world, opcode, reader):
        self.roster.receive(world, _mode(world.map_id), opcode, reader)

    def observe_start_countdown(self, world, timer):
        if _mode(world.map_id) not in ("battleground", "arena") or (self.scoreboard and self.scoreboard["finished"]):
            return
        duration, remaining = timer["duration_ms"], timer["remaining_ms"]
        if duration <= 0 or remaining > duration:
            return
        self.start_countdown = (world.map_id, duration, time.monotonic() + remaining / 1000)
        observation = dict(timer, map_id=world.map_id)
        world.events.append(("pvp_start_countdown", observation))
        emit_data(world, "pvp_start_countdown", observation)

    def estimated_start_countdown(self, map_id):
        if self.start_countdown is None:
            return None
        observed_map, duration, deadline = self.start_countdown
        remaining = round((deadline - time.monotonic()) * 1000)
        if observed_map == map_id and remaining > 0:
            return {"duration_ms": duration, "remaining_ms": remaining}
        return None

    def observe_arena_objects(self, world, bytes_field):
        if world.map_id != pvp_sewers.MAP_ID:
            return
        current = pvp_sewers.describe(world, bytes_field)
        if current != self.sewers_waterfall:
            self.sewers_waterfall = current
            emit_data(world, "pvp_arena_hazard", dict(current, map_id=world.map_id, hazard="waterfall"))

    def _objectives(self, map_id):
        if map_id in OUTDOOR_MAPS:
            battlefield = OUTDOOR_BATTLEFIELDS.get((map_id, self.outdoor_zone))
            return battlefield.describe(self.world_states) if battlefield else {}
        objectives = {name: self.world_states[field] for field, name in _fields(map_id).items()
                      if field in self.world_states}
        if map_id in TEAM_FLAG_MAPS:
            objectives.update({TEAM_FLAG_FIELDS[field]: value for field, value in self.flag_positions.items()})
        if map_id in OBJECTIVE_ICON_FIELDS:
            objectives.update(self.objective_icons)
        if map_id == pvp_eye.MAP_ID and self.netherstorm_flag is not None:
            objectives[pvp_eye.FLAG_OBJECTIVE] = self.netherstorm_flag
        if map_id == pvp_temple.MAP_ID:
            objectives.update({
                orb: pvp_temple.ORB_STATUS[self.world_states[field]]
                for field, orb in pvp_temple.ORB_FIELDS.items()
                if self.world_states.get(field) in pvp_temple.ORB_STATUS
            })
        if map_id == pvp_deepwind.MAP_ID:
            objectives.update({cart + "_carried": carried for cart, carried in self.deepwind_carried.items()})
        if map_id == pvp_strand.MAP_ID:
            pvp_strand.describe_round(objectives)
        return objectives

    def receive_initial(self, world, reader):
        self.apply_initial(world, decode_initial_states(reader, world.map_id))

    def apply_initial(self, world, initial):
        if initial is not None and _mode(world.map_id) is not None:
            zone_id, states = initial
            if world.map_id in OUTDOOR_MAPS:
                if self.outdoor_zone != zone_id:
                    self.world_states.clear()
                    self.outdoor_state_pending.clear()
                    self.outdoor_zone = zone_id
                battlefield = OUTDOOR_BATTLEFIELDS.get((world.map_id, zone_id))
                # Some battlefields send a full snapshot before the generic zone packet.
                if not battlefield or battlefield.INITIAL_FIELD not in states:
                    return
                self.world_states = states
                self.outdoor_state_pending.clear()
                objectives = battlefield.describe(states)
                if objectives:
                    emit_data(world, "pvp_objectives", {
                        "map_id": world.map_id, "zone_id": zone_id, "objectives": objectives,
                    })
                return
            if world.map_id == pvp_temple.MAP_ID:
                for field, orb in pvp_temple.ORB_FIELDS.items():
                    if field in states and self.world_states.get(field) != states[field]:
                        self._forget_orb_carrier(world, orb)
            # Arena counters can arrive just before the initial world state list.
            self.world_states.update(states)
            if world.map_id in TEAM_FLAG_MAPS:
                self.flag_positions.update({field: states[field] for field in TEAM_FLAG_FIELDS if field in states})
            if world.map_id == pvp_eye.MAP_ID:
                # The initial packet gives the center flag icon. Its carrier slots are defaults.
                self.netherstorm_flag = pvp_eye.flag_status(
                    self.netherstorm_flag, pvp_eye.CENTRAL_FLAG, states.get(pvp_eye.CENTRAL_FLAG)
                )
                if self.netherstorm_flag in pvp_eye.FLAG_WITHOUT_CARRIER:
                    self._set_flag_carriers(world, [])
            if world.map_id == pvp_deepwind.MAP_ID:
                for field, cart in pvp_deepwind.INITIAL_CART_FIELDS.items():
                    if states.get(field) in (1, 2):
                        self._set_deepwind_cart_carried(world, cart, states[field] == 2)
            self.objective_icons.update(
                (name, state) for (field, enabled), (name, state) in OBJECTIVE_ICON_FIELDS.get(world.map_id, {}).items()
                if states.get(field) == enabled
            )
            emit_data(world, "pvp_objectives", {
                "map_id": world.map_id, "objectives": self._objectives(world.map_id),
            })

    def observe_world_state(self, world, field, value):
        if world.map_id in OUTDOOR_MAPS:
            battlefield = OUTDOOR_BATTLEFIELDS.get((world.map_id, self.outdoor_zone))
            if (not battlefield or field not in battlefield.OBSERVED_FIELDS
                    or battlefield.INITIAL_FIELD not in self.world_states):
                return
            previous = self._objectives(world.map_id)
            commit_field = None
            if battlefield is pvp_terokkar and field in pvp_terokkar.LOCK_TIME_FIELDS:
                # The realm sends the minute digits followed by the hour.
                commit_field = pvp_terokkar.LOCK_HOURS
            elif battlefield is pvp_silithus:
                # The goal arrives after both counters. Zero means the player left.
                commit_field = pvp_silithus.INITIAL_FIELD
            if commit_field is None:
                self.world_states[field] = value
            else:
                self.outdoor_state_pending[field] = value
                if field != commit_field:
                    return
                self.world_states.update(self.outdoor_state_pending)
                self.outdoor_state_pending.clear()
            current = self._objectives(world.map_id)
            if not current:
                return
            for name in dict.fromkeys((*previous, *current)):
                if previous.get(name) != current.get(name):
                    emit_data(world, "pvp_objective", {
                        "map_id": world.map_id, "zone_id": self.outdoor_zone,
                        "field_id": pvp_silithus.OBJECTIVE_FIELDS[name] if battlefield is pvp_silithus else field,
                        "objective": name, "value": current.get(name),
                    })
            return
        if _mode(world.map_id) is None:
            return
        previous = self.world_states.get(field)
        self.world_states[field] = value
        name = _fields(world.map_id).get(field)
        if world.map_id == pvp_strand.MAP_ID and field == pvp_strand.TIMER_VISIBLE_FIELD and value == 1:
            self.start_countdown = None
        if world.map_id == pvp_eye.MAP_ID:
            if field == pvp_eye.CAPTURE_BAR_PROGRESS:
                self.eye_capture_point = pvp_eye.point_at(world.pos)
            elif field == pvp_eye.CAPTURE_BAR_VISIBLE and value == 0:
                self.eye_capture_point = None
        if world.map_id == pvp_temple.MAP_ID:
            orb = pvp_temple.ORB_FIELDS.get(field)
            if orb is not None:
                if previous != value:
                    self._forget_orb_carrier(world, orb)
                name = orb
                previous = pvp_temple.ORB_STATUS.get(previous)
                value = pvp_temple.ORB_STATUS.get(value)
        if world.map_id in TEAM_FLAG_MAPS:
            flag_field = TEAM_FLAG_CARRIER_FIELDS.get(field, field)
            if flag_field in TEAM_FLAG_FIELDS:
                # The owner slot can retain a pickup value after the carrier slot clears.
                if field in TEAM_FLAG_CARRIER_FIELDS:
                    value = {1: 0, 2: 1}.get(value)
                    if value is None:
                        return
                previous = self.flag_positions.get(flag_field)
                self.flag_positions[flag_field] = value
                name = TEAM_FLAG_FIELDS[flag_field]
                if value != 1:
                    owner = TEAM_FLAG_OWNERS[flag_field]
                    self._set_flag_carriers(world, [row for row in self.flag_carriers if row["flag_owner"] != owner])
        if world.map_id == pvp_eye.MAP_ID:
            flag = pvp_eye.flag_status(self.netherstorm_flag, field, value)
            self._observe_netherstorm_flag(world, flag, field_id=field)
        if world.map_id == pvp_deepwind.MAP_ID:
            cart = pvp_deepwind.LIVE_CART_FIELDS.get(field)
            if cart is not None and value in (1, 2):
                previous = self.deepwind_carried.get(cart)
                value = value == 2
                self._set_deepwind_cart_carried(world, cart, value)
                name = cart + "_carried"
        # Only enabled icons change the named state.
        icon = OBJECTIVE_ICON_FIELDS.get(world.map_id, {}).get((field, value))
        if icon is not None:
            name, value = icon
            previous = self.objective_icons.get(name)
            self.objective_icons[name] = value
        if name and previous != value:
            emit_data(world, "pvp_objective", {
                "map_id": world.map_id, "field_id": field, "objective": name, "value": value,
            })

    def _observe_netherstorm_flag(self, world, flag, field_id, **details):
        if flag == self.netherstorm_flag:
            return
        self.netherstorm_flag = flag
        if flag in pvp_eye.FLAG_WITHOUT_CARRIER:
            self._set_flag_carriers(world, [])
        emit_data(world, "pvp_objective", {
            "map_id": world.map_id, "field_id": field_id, "objective": pvp_eye.FLAG_OBJECTIVE,
            "value": flag, **details,
        })

    def _observe_team_flag_respawn(self, world):
        # Timed returns share one sound for both flags.
        if len(self.flag_positions) != len(TEAM_FLAG_FIELDS):
            return
        dropped = [field for field, value in self.flag_positions.items() if value == -1]
        if len(dropped) == 1:
            field = dropped[0]
            self.flag_positions[field] = 0
            emit_data(world, "pvp_objective", {
                "map_id": world.map_id, "field_id": None, "sound_id": TEAM_FLAG_RESPAWN_SOUND,
                "objective": TEAM_FLAG_FIELDS[field], "value": 0,
            })

    def receive_sound(self, world, reader):
        # These battleground sounds have an empty source GUID.
        if world.map_id not in TEAM_FLAG_MAPS and world.map_id not in (pvp_eye.MAP_ID, pvp_mines.MAP_ID):
            return
        if reader.remaining() != 5 or reader.read_u8() != 0:
            return
        sound_id = reader.read_u32()
        if world.map_id in TEAM_FLAG_MAPS:
            if sound_id == TEAM_FLAG_RESPAWN_SOUND:
                self._observe_team_flag_respawn(world)
            return
        if world.map_id == pvp_mines.MAP_ID:
            team = pvp_mines.DELIVERY_SOUNDS.get(sound_id)
            if team is not None:
                emit_data(world, "pvp_mine_cart_delivery", {"map_id": world.map_id, "team": team})
            return
        team = pvp_eye.FLAG_CAPTURE_SOUNDS.get(sound_id)
        if team is not None:
            self._observe_netherstorm_flag(world, "respawning", field_id=None,
                                           sound_id=sound_id, team=team)

    def _set_flag_carriers(self, world, carriers):
        if carriers != self.flag_carriers:
            self.flag_carriers = carriers
            emit_data(world, "pvp_flag_carriers", {"map_id": world.map_id, "carriers": carriers})

    def _set_orb_carriers(self, world, carriers):
        if carriers != self.orb_carriers:
            self.orb_carriers = carriers
            emit_data(world, "pvp_orb_carriers", {"map_id": world.map_id, "carriers": carriers})

    def _forget_orb_carrier(self, world, orb):
        self._set_orb_carriers(world, [row for row in self.orb_carriers if row["orb"] not in (orb, None)])

    def _set_deepwind_carriers(self, world, carriers):
        if carriers != self.deepwind_carriers:
            self.deepwind_carriers = carriers
            emit_data(world, "pvp_cart_carriers", {"map_id": world.map_id, "carriers": carriers})

    def _set_deepwind_cart_carried(self, world, cart, carried):
        self.deepwind_carried[cart] = carried
        if not carried:
            self._set_deepwind_carriers(world, [row for row in self.deepwind_carriers if row["cart"] != cart])

    def receive_carrier_positions(self, world, reader):
        if world.map_id in FLAG_CARRIER_MAPS:
            if self.scoreboard and self.scoreboard["finished"]:
                return
            carriers = pvp_markers.decode_carriers(reader, max_carriers=2)
            if world.map_id == pvp_eye.MAP_ID:
                if self.netherstorm_flag in pvp_eye.FLAG_WITHOUT_CARRIER:
                    return
                carriers = pvp_eye.flag_carriers(carriers)
                if carriers and self.netherstorm_flag in (None, "away_from_center") and carriers[0]["team"]:
                    self._observe_netherstorm_flag(world, f"{carriers[0]['team']}_carried", field_id=None)
            else:
                carriers = [
                    dict(carrier, flag_owner=FLAG_OWNER_BY_CARRIER.get(carrier["team"])) for carrier in carriers
                ]
            self._set_flag_carriers(world, carriers)
        elif world.map_id == pvp_temple.MAP_ID:
            carriers = pvp_markers.decode_carriers(reader, max_carriers=len(pvp_temple.ORB_FIELDS))
            self._set_orb_carriers(world, pvp_temple.associate_orbs(carriers, self.world_states))
        elif world.map_id == pvp_deepwind.MAP_ID:
            carriers = pvp_markers.decode_carriers(reader, max_carriers=len(pvp_deepwind.CART_BY_THIEF))
            self._set_deepwind_carriers(world, pvp_deepwind.label_carriers(carriers, self.deepwind_carried))

    def receive_scoreboard(self, world, reader):
        mode = _mode(world.map_id)
        if mode not in ("arena", "battleground"):
            return
        score = pvp_scoreboard.decode(reader, world.map_id)
        first_finish = score["finished"] and not (self.scoreboard and self.scoreboard["finished"])
        self.scoreboard = dict(score, map_id=world.map_id, mode=mode)
        emit_data(world, "pvp_scoreboard", self.scoreboard)
        if score["finished"]:
            self.start_countdown = None
            self.last_result = dict(self.scoreboard, objectives=self._objectives(world.map_id))
        if first_finish:
            if world.map_id in FLAG_CARRIER_MAPS:
                self._set_flag_carriers(world, [])
            world.events.append(("pvp_completed", score["winner"]))
            emit_data(world, "pvp_completion", self.last_result)

    def snapshot(self, world):
        mode = _mode(world.map_id)
        battlefield = OUTDOOR_BATTLEFIELDS.get((world.map_id, self.outdoor_zone))
        status = "outside"
        objectives = self._objectives(world.map_id)
        if battlefield:
            status = "inside" if objectives else "awaiting_world_states"
            deadline = objectives.get("battle_ends_at") or objectives.get("next_battle_at")
            if deadline:
                objectives["seconds_remaining"] = max(0, deadline - int(time.time()))
        elif mode == "outdoor_battlefield":
            mode = None
        elif mode is not None:
            status = "completed" if self.scoreboard and self.scoreboard["finished"] else "inside"
        result = {
            "status": status, "map_id": world.map_id, "mode": mode,
            "objectives": objectives, "world_states": self.world_states,
            "scoreboard": self.scoreboard, "last_result": self.last_result,
            "start_countdown": self.estimated_start_countdown(world.map_id),
        }
        if mode in ("arena", "battleground"):
            result["team_changes"] = list(self.roster.changes)
        if mode == "arena":
            result["arena_opponents"] = self.roster.opponents
        if world.map_id in OUTDOOR_MAPS:
            result["zone_id"] = self.outdoor_zone
            if battlefield:
                result["battlefield"] = battlefield.SLUG
            if battlefield is pvp_silithus and objectives:
                result["personal_silithyst"] = pvp_silithus.personal_silithyst(world.play.combat, world.char_guid)
            if battlefield is pvp_zangarmarsh and objectives:
                result["personal_standard"] = pvp_zangarmarsh.personal_standard(world.play.combat, world.char_guid)
        elif world.map_id in pvp_sight.POINTS:
            result["shadow_sight"] = pvp_sight.describe(world, result["start_countdown"])
            if world.map_id == pvp_sewers.MAP_ID:
                result["arena_hazards"] = {"waterfall": self.sewers_waterfall}
        elif world.map_id in pvp_bases.BANNER_POSITIONS:
            result["capture_banners"] = pvp_bases.visible_banners(world, objectives)
            result["capture_points"] = pvp_bases.known_points(world, objectives, result["capture_banners"])
        elif world.map_id == pvp_alterac.MAP_ID:
            result["capture_banners"] = pvp_alterac.visible_banners(world, objectives)
            result["alterac_mines"] = pvp_alterac.mines_snapshot(world, objectives)
            result["alterac_commanders"] = pvp_alterac.commanders_snapshot(world)
        elif world.map_id == pvp_conquest.MAP_ID:
            result["visible_gates"] = pvp_objects.visible_gates(world, pvp_conquest.GATE_NAMES, objectives)
            result["capture_banners"] = pvp_conquest.visible_banners(world, objectives)
            result["seaforium_piles"] = pvp_conquest.visible_piles(world)
            result["gunship_portals"] = pvp_conquest.visible_portals(world)
        elif world.map_id == pvp_strand.MAP_ID:
            result["visible_gates"] = pvp_objects.visible_gates(world, pvp_strand.GATE_NAMES, objectives)
            result["capture_banners"] = pvp_strand.visible_banners(world, objectives)
            result["titan_relic"] = pvp_strand.visible_relic(world, objectives)
            result["siege_vehicles"] = pvp_strand_siege.visible(world, objectives)
            result["seaforium_piles"] = pvp_objects.visible_objects(world, {pvp_strand.SEAFORIUM_PILE_ENTRY})
        elif world.map_id in FLAG_CARRIER_MAPS:
            result["flag_carriers"] = self.flag_carriers
            result["flag_objects"] = pvp_flags.visible_flags(world)
            if world.map_id == pvp_eye.MAP_ID:
                result["capture_points"] = pvp_eye.describe_points(world, objectives, self)
        elif world.map_id == pvp_temple.MAP_ID:
            result["orb_carriers"] = self.orb_carriers
            result["orb_objects"] = pvp_temple.visible_orbs(world, self.world_states)
        elif world.map_id == pvp_mines.MAP_ID:
            result["mine_carts"] = pvp_mines.visible_carts(world.play)
            result["mine_switches"] = pvp_mines.visible_switches(world)
        elif world.map_id == pvp_deepwind.MAP_ID:
            result["cart_carriers"] = self.deepwind_carriers
            result["cart_objects"] = pvp_deepwind.visible_carts(world.play)
            result["capture_points"] = pvp_deepwind.visible_mines(world, objectives)
        return result

    def refresh_scoreboard(self, world, timeout=5):
        previous = self.scoreboard
        world.send_packet(pvp_scoreboard.REQUEST, b"")
        return world.play._wait(lambda: self.scoreboard is not previous, timeout)

    def leave_battlefield(self, world, args):
        if args not in ([], ["confirm=1"]):
            raise ValueError("usage: battlefield-leave [confirm=1]")
        play = world.play
        origin, zone = world.map_id, self.outdoor_zone
        field = OUTDOOR_BATTLEFIELDS.get((origin, zone))
        result = {"map_id": origin, "zone_id": zone, "request_sent": False}
        if field not in (pvp_wintergrasp, pvp_tol_barad):
            result.update(status="outside")
        elif field.INITIAL_FIELD not in self.world_states:
            result.update(status="awaiting_world_states", battlefield=field.SLUG)
        elif play.pending_worldport is not None or play.vehicle or world.on_transport or play.on_taxi():
            result.update(status="in_transit", battlefield=field.SLUG)
        elif not args:
            result.update(status="preview", battlefield=field.SLUG, command="battlefield-leave confirm=1")
        else:
            before = play.teleport_arrival

            def arrived():
                move = play.teleport_arrival
                return (move is not None and move is not before and move["kind"] == "same_map"
                        and world.map_id == origin == move["map_id"] and play.pending_worldport is None
                        and self.outdoor_zone not in (None, 0, zone))

            world.send_packet(BATTLEFIELD_EXIT, b"")
            confirmed = play._wait(arrived, 8.0)
            result.update(status="left" if confirmed else "unconfirmed", battlefield=field.SLUG,
                          request_sent=True, current_zone_id=self.outdoor_zone, position=world.pos)
        emit_data(world, "battlefield_leave", result)

    def execute(self, world, args):
        if args not in ([], ["refresh"]):
            raise ValueError("usage: pvp-status [refresh]")
        snapshot = self.snapshot(world)
        if args:
            outcome = snapshot["status"]
            if snapshot["mode"] == "battleground":
                received = self.refresh_scoreboard(world)
                snapshot = self.snapshot(world)
                outcome = "updated" if received else "unconfirmed"
            elif snapshot["mode"] == "arena" and snapshot["status"] != "completed":
                outcome = "awaiting_settlement"
            elif snapshot["mode"] == "outdoor_battlefield":
                outcome = "passive"
            snapshot["refresh"] = outcome
        emit_data(world, "pvp_status", snapshot)
