"""Transport spawns and dock schedules for 5.4.8."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
import json
import math

from wowcli.world_dump import iter_insert_rows, read_world_dump


@dataclass(frozen=True)
class AirshipDeck:
    npc: int
    landing: tuple[float, float, float]
    turns: tuple[tuple[float, float, float], ...] = ()


@dataclass(frozen=True)
class Airship:
    path: int
    model: int
    faction: str | None
    map_id: int
    cruise_z: float
    decks: tuple[AirshipDeck, ...]

    def deck_at(self, offset):
        return min(self.decks, key=lambda deck: abs(deck.landing[2] - offset[2]))


# Each landing has open sky above it in the 18414 collision models.
AIRSHIPS = {
    192241: Airship(1095, 8253, "horde", 571, 950., (AirshipDeck(30824, (33., 0., 30.79)),)),
    192242: Airship(1094, 8254, "alliance", 571, 950., (AirshipDeck(30344, (13., 0., 20.79)),)),
    204018: Airship(2222, 8254, None, 646, 565., (
        AirshipDeck(42684, (44., 6., 40.08)),
        # The cabin ramp and both side walkways connect to the open landing.
        AirshipDeck(43082, (13., 0., 20.79), ((35., 0., 23.6), (5., 12., 20.8), (5., -12., 20.8))),
    )),
}


# (entry, taxi path, display) -> map. These ships have no boarding windows.
PATROL_MAPS = {
    (207227, 2600, 3031): 0,     # Krazzworks attack zeppelin
    (203730, 2216, 10308): 0,    # Horde submarine at the Abyssal Maw
}


FILENAME = "travel-transports.json"
SPEAR_OF_DUROTAR = 203626
DUROTAR_PIER = (-2., 1.1, -17.674)
DUROTAR_DECK = (-2., -1., -17.819)
STOLEN_ZEPPELIN = 186371
WESTGUARD_PIER = (-6, 1.5, -17.403)
SISTER_MERCY = 187038
MERCY_ISLAND = 10
MERCY_PIER = (1.0, -24.3, 1.788)
CAPTAIN_ELLIS = 24910
HORDE_SUBMARINE = 203621
# Pairs of boarding and exit positions in the docked vessel's local frame.
HORDE_SUBMARINE_STOPS = {
    2: ((0, -26, 10.73), (-8.10, 34.5, 1.80)),
    23: ((1.30, 30, 2.69), (1.30, 30, 2.69)),
}
DEEPRUN_MAP = 369
DEEPRUN_CARS = {218204, 218205}  # The middle car on each track.
UNDERCITY_GATES = {20649: (20651, 20650), 20652: (20654, 20653), 20655: (20657, 20656)}
ORGRIMMAR_ELEVATORS = {206608, 206609, 206610}
THUNDER_BLUFF_ELEVATORS = {4170, 4171, 47296, 47297}
LOCAL_TRANSPORT_MAPS = (
    dict.fromkeys(DEEPRUN_CARS, DEEPRUN_MAP)
    | dict.fromkeys(UNDERCITY_GATES, 0)
    | dict.fromkeys(ORGRIMMAR_ELEVATORS | THUNDER_BLUFF_ELEVATORS, 1)
)
LOCAL_TRANSPORT_MODELS = (
    dict.fromkeys(DEEPRUN_CARS, 3831)
    | dict.fromkeys(UNDERCITY_GATES, 455)
    | dict.fromkeys(ORGRIMMAR_ELEVATORS, 9542)
    | dict.fromkeys(THUNDER_BLUFF_ELEVATORS, 360)
)
# The original transport row can still carry the pre-Cataclysm route label.
ROUTE_NAMES = {
    (SPEAR_OF_DUROTAR, 2265): "The Spear of Durotar",
    (HORDE_SUBMARINE, 2209): "Stygian Bounty and Tenebrous Cavern",
    (176310, 967): "Stormwind Harbor and Rut'theran Village",
    (206329, 2480): "Dragonmaw Port and Krazzworks",
    (206328, 2477): "Dragonmaw Port and Krazzworks",
}
ROUTE_STATIONS = {
    (SPEAR_OF_DUROTAR, 2265): {15: "Southern Rocketway Terminus", 119: "Twilight Highlands (return trigger)"},
    (STOLEN_ZEPPELIN, 727): {1: "Westguard Keep (departure)", 24: "Westguard Keep (return)"},
    (SISTER_MERCY, 778): {MERCY_ISLAND: "Stairway to Mercy"},
    (HORDE_SUBMARINE, 2209): {2: "Stygian Bounty", 23: "Tenebrous Cavern"},
    (203620, 2208): {2: "Vashj'ir waters", 17: "Leviathan Cave"},
    (206329, 2480): {2: "Dragonmaw Port", 13: "Krazzworks"},
    (206328, 2477): {2: "Krazzworks", 8: "Dragonmaw Port"},
}


@dataclass(frozen=True)
class PathNode:
    index: int
    map_id: int
    position: tuple[float, float, float]
    flags: int
    delay: int


@dataclass(frozen=True)
class Dock:
    node: PathNode
    arrival_ms: int
    departure_ms: int
    orientation: float
    station: str | None = None

    @property
    def dwell_ms(self):
        return self.departure_ms - self.arrival_ms

    def remaining_ms(self, progress, period):
        return max(0, self.dwell_ms - (progress - self.arrival_ms) % period)


@dataclass(frozen=True)
class Route:
    spawn_id: int
    entry: int
    name: str
    ship_name: str
    display_id: int
    period_ms: int
    docks: tuple[Dock, ...]
    local: bool = False
    track: 'TransportTrack | None' = field(default=None, compare=False, repr=False)
    patrol_map: int | None = None

    def on_map(self, map_id):
        return self.patrol_map == map_id or any(dock.node.map_id == map_id for dock in self.docks)


def world_point(dock, local):
    x, y, z = local
    ax, ay, az = dock.node.position
    cos, sin = math.cos(dock.orientation), math.sin(dock.orientation)
    return ax + x * cos - y * sin, ay + x * sin + y * cos, az + z


def _export(lines):
    templates, spawns = {}, []
    local_templates, local_spawns = {}, []
    for table, row in iter_insert_rows(lines, {b"gameobject_template", b"transports", b"gameobject"}):
        if table == b"gameobject_template":
            if len(row) < 50:
                raise ValueError("expected positional 18414 gameobject_template rows")
            if row[1] == "15":
                templates[int(row[0])] = (row[3], int(row[2]), *map(int, row[14:17]), int(row[22]))
            elif row[1] == "11" and int(row[0]) in LOCAL_TRANSPORT_MAPS and row[14] == "0" and row[15] == "0":
                local_templates[int(row[0])] = (row[3], int(row[2]))
        elif table == b"transports":
            if len(row) < 3:
                raise ValueError("expected positional 18414 transports rows")
            spawns.append((int(row[0]), int(row[1]), row[2]))
        elif len(row) >= 13 and LOCAL_TRANSPORT_MAPS.get(int(row[1])) == int(row[2]):
            local_spawns.append((int(row[0]), int(row[1]), tuple(map(float, row[9:12])), float(row[12])))

    routes = []
    for spawn, entry, name in spawns:
        if entry not in templates:
            continue
        ship_name, display_id, path, speed, acceleration, stoppable = templates[entry]
        if path and speed > 0 and acceleration > 0 and not stoppable:
            routes.append({"spawn_id": spawn, "entry": entry, "name": name or ship_name,
                           "ship_name": ship_name, "display_id": display_id, "path_id": path,
                           "speed": speed, "acceleration": acceleration})
    result = {"routes": routes}
    if local_spawns:
        result["local_routes"] = [
            {"spawn_id": spawn, "entry": entry, "ship_name": local_templates[entry][0],
             "display_id": local_templates[entry][1], "origin": origin, "orientation": facing}
            for spawn, entry, origin, facing in local_spawns if entry in local_templates
        ]
    return result


def read_dump(path):
    return read_world_dump(path, _export)


def _spline_point(points, t):
    return tuple(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t
                       + (3 * b - a - 3 * c + d) * t * t * t) for a, b, c, d in zip(*points))


def _segment_length(points):
    start = points[1]
    total = 0.0
    for t in (1/3, 2/3, 1.0):
        point = _spline_point(points, t)
        total += math.dist(start, point)
        start = point
    return total


def _frames(nodes):
    # The extra endpoints of each continent's spline control the first and last tangent.
    frames, chunk = [], []
    for i, node in enumerate(nodes):
        chunk.append(node)
        if i + 1 < len(nodes) and not node.flags & 1 and node.map_id == nodes[i + 1].map_id:
            continue
        points = [item.position for item in chunk]
        for j in range(1, len(chunk) - 1):
            last = j == len(chunk) - 2
            before, after = (points[j-2], points[j]) if last and j > 1 else (points[j-1], points[j+1])
            orientation = (math.atan2(after[1] - before[1], after[0] - before[0]) + math.pi) % math.tau
            distance = _segment_length(points[j-2:j+2]) if j > 1 else 0.0
            frames.append((chunk[j], last, orientation, distance))
        chunk = []
    return frames


def _time_to_stop(from_stop, until_stop, speed, acceleration):
    acceleration_time = speed / acceleration
    acceleration_dist = speed * acceleration_time / 2
    distance = from_stop + until_stop
    if distance < 2 * acceleration_dist:
        if from_stop < until_stop:
            return 2 * math.sqrt(distance / acceleration) - math.sqrt(2 * from_stop / acceleration)
        return math.sqrt(2 * until_stop / acceleration)
    if from_stop < acceleration_dist:
        return distance / speed + acceleration_time - math.sqrt(2 * from_stop / acceleration)
    if until_stop < acceleration_dist:
        return math.sqrt(2 * until_stop / acceleration)
    return until_stop / speed + acceleration_time / 2


def _timing(frames, speed, acceleration):
    count = len(frames)
    if not frames:
        return ()
    # TransportMgr uses frame zero as the speed reference on an uninterrupted loop.
    stops = [i for i, (node, _, _, _) in enumerate(frames) if node.flags == 2] or [0]
    stop_indices = set(stops)
    acceleration_dist = speed * speed / (2 * acceleration)
    after_stop, before_stop = [0.0] * count, [0.0] * count
    distance = 0.0
    for step in range(count):
        i = (stops[-1] + step) % count
        _, ends_spline, _, incoming = frames[i]
        distance = 0.0 if i in stop_indices else distance + incoming
        after_stop[i] = distance
        if ends_spline:
            distance = acceleration_dist
    distance = 0.0
    for step in range(count - 1, -1, -1):
        i = (stops[0] + step) % count
        distance += frames[(i + 1) % count][3]
        if frames[i][1]:
            distance = acceleration_dist
        before_stop[i] = distance
        if i in stop_indices:
            distance = 0.0

    times = [_time_to_stop(a, b, speed, acceleration) for a, b in zip(after_stop, before_stop)]
    time_from = [0.0] * count
    segment_time = 0.0
    for step in range(count):
        i = (stops[-1] + step) % count
        if i in stop_indices:
            segment_time = times[i]
        elif frames[i - 1][1]:
            segment_time = times[i] + speed / acceleration
        time_from[i] = segment_time - times[i]

    elapsed = 0.0
    timing = []
    for i, (node, _, _, _) in enumerate(frames):
        if i and not frames[i-1][1]:
            elapsed += times[i-1] - (0.0 if i in stop_indices else times[i])
        arrival = int(elapsed * 1000)
        if node.flags == 2:
            elapsed += node.delay
        timing.append((arrival, int(elapsed * 1000), after_stop[i], before_stop[i], time_from[i], times[i]))
    return timing


def _schedule(nodes, speed, acceleration, *, station_names=None):
    station_names = station_names or {}
    frames = _frames(nodes)
    timing = _timing(frames, speed, acceleration)
    if not timing:
        return 0, ()
    docks = tuple(Dock(node, arrival, departure, facing, station_names.get(node.index))
                  for (node, _, facing, _), (arrival, departure, *_) in zip(frames, timing)
                  if arrival < departure)
    return timing[-1][1], docks


@dataclass(frozen=True)
class TransportTrack:
    frames: tuple
    timing: tuple
    spans: tuple
    speed: float
    acceleration: float

    @property
    def period_ms(self):
        return self.timing[-1][1]

    def map_at(self, progress_ms):
        phase = progress_ms % self.period_ms
        index = bisect_right(self.timing, (phase, math.inf)) - 1
        if self.frames[index][1]:
            index = (index + 1) % len(self.frames)
        return self.frames[index][0].map_id

    def pose(self, progress_ms):
        """The 18414 transport's world origin and yaw at a path progress sample."""
        phase = progress_ms % self.period_ms
        i = bisect_right(self.timing, (phase, math.inf)) - 1
        node, _, facing, _ = self.frames[i]
        _, departure, from_stop, until_stop, time_from, time_to = self.timing[i]
        if phase <= departure or self.spans[i] is None:
            return node.position, facing

        elapsed = (phase - departure) / 1000
        since, until = time_from + elapsed, time_to - elapsed
        seconds_to_speed = self.speed / self.acceleration
        distance_to_speed = self.speed * seconds_to_speed / 2

        def distance(seconds):
            if seconds <= seconds_to_speed:
                return self.acceleration * seconds**2 / 2
            return distance_to_speed + self.speed * (seconds - seconds_to_speed)

        travelled = (distance(since) - from_stop if since < until else until_stop - distance(until))
        length = self.frames[i + 1][3]
        if not length:
            return node.position, facing
        t = max(0.0, min(1.0, travelled / length))
        points = self.spans[i]
        dx, dy, _ = (_spline_tangent(axis, t) for axis in zip(*points))
        return _spline_point(points, t), (math.atan2(dy, dx) + math.pi) % math.tau


def _spline_tangent(axis, t):
    a, b, c, d = axis
    return 0.5 * (c - a + 2 * (2 * a - 5 * b + 4 * c - d) * t
                  + 3 * (3 * b - a - 3 * c + d) * t * t)


def build_track(nodes, speed, acceleration):
    frames = _frames(nodes)
    timing = _timing(frames, speed, acceleration)
    if not timing or not timing[-1][1]:
        return None
    index = {node.index: i for i, node in enumerate(nodes)}
    spans = tuple(None if ends else tuple(item.position for item in nodes[index[node.index] - 1:index[node.index] + 3])
                  for node, ends, _, _ in frames)
    return TransportTrack(tuple(frames), tuple(timing), spans, speed, acceleration)


def _rest_windows(sequence, period):
    stops = []
    for (arrival, offset), (departure, next_offset) in zip(sequence, sequence[1:]):
        if math.dist(next_offset, offset) > 0.0001:
            continue
        if stops and stops[-1][1] == arrival:
            first_arrival, _, first_offset = stops[-1]
            stops[-1] = (first_arrival, departure, first_offset)
        else:
            stops.append((arrival, departure, offset))
    if len(stops) > 1:
        first, last = stops[0], stops[-1]
        if first[0] == 0 and last[1] == period and math.dist(first[2], last[2]) <= 0.0001:
            stops[-1] = (last[0], period + first[1], last[2])
            stops.pop(0)
    return stops


def _tram_docks(row, sequence):
    origin_x, origin_y, origin_z = row["origin"]
    docks = []
    for (arrival, offset), (departure, next_offset) in zip(sequence, sequence[1:]):
        if next_offset != offset or departure - arrival < 8000:
            continue
        x, y, z = offset
        # The realm rotates the Subway animation by 180 degrees about Z.
        position = (origin_x - x, origin_y - y, origin_z + z)
        index = int(position[1] > 1000)
        node = PathNode(index, DEEPRUN_MAP, position, 0, (departure - arrival) // 1000)
        station = ("Ironforge", "Stormwind")[index]
        docks.append(Dock(node, arrival, departure, row["orientation"], station))
    return docks


def _undercity_docks(row, stops, animations, period):
    x, y, z = row["origin"]
    docks = []
    floors = sorted((rest for rest in stops if rest[1] - rest[0] >= 2000), key=lambda rest: rest[2][2])
    if len(floors) != 2:
        return docks
    for index, ((arrival, departure, offset), gate) in enumerate(zip(floors, UNDERCITY_GATES[row["entry"]])):
        door = sorted(animations[gate].items())
        if not door or door[-1][0] != period:
            return []
        open_height = max(pos[2] for _, pos in door)
        overlaps = [
            (max(arrival, start + shift), min(departure, end + shift))
            for start, end, pos in _rest_windows(door, period) if abs(pos[2] - open_height) < 0.0001
            for shift in (-period, 0, period)
        ]
        if not overlaps:
            return []
        start, end = max(overlaps, key=lambda window: window[1] - window[0])
        if end - start < 2000:
            return []
        node = PathNode(index, 0, (x, y, z + offset[2]), 0, (end - start) // 1000)
        station = ("Undercity", "Ruins of Lordaeron")[index]
        docks.append(Dock(node, start, end, row["orientation"], station))
    return docks


def _orgrimmar_docks(row, stops):
    # The lower landing is at the spawn height. One platform pauses just
    # below it before snapping up to the landing at the start of the cycle.
    lower = next((stop for stop in stops if abs(stop[2][2]) < 0.01), None)
    upper = max(stops, key=lambda stop: stop[2][2], default=None)
    if lower is None or upper is None or upper[2][2] <= 0:
        return []
    return _elevator_docks(row, (lower, upper), ("Lower Orgrimmar", "Upper Orgrimmar"))


def _elevator_docks(row, floors, stations):
    if len(floors) != 2:
        return []
    docks = []
    x, y, z = row["origin"]
    map_id = LOCAL_TRANSPORT_MAPS[row["entry"]]
    for index, ((arrival, departure, offset), station) in enumerate(zip(floors, stations)):
        if departure - arrival < 2000:
            return []
        node = PathNode(index, map_id, (x, y, z + offset[2]), 0, (departure - arrival) // 1000)
        docks.append(Dock(node, arrival, departure, row["orientation"], station))
    return docks


def _local_routes(rows, table):
    if table.fields != 7:
        raise ValueError("expected the 7-column TransportAnimation.dbc from build 18414")
    entries = {row["entry"] for row in rows} & LOCAL_TRANSPORT_MAPS.keys()
    doors = {gate for entry in entries if entry in UNDERCITY_GATES for gate in UNDERCITY_GATES[entry]}
    offsets = defaultdict(dict)
    for record in table.records.values():
        entry = table.number(record, 1)
        if entry in entries or entry in doors:
            time = table.number(record, 2)
            offsets[entry][time] = tuple(table.float(record, column) for column in (3, 4, 5))
    counts = {entry: sum(row["entry"] == entry for row in rows) for entry in entries}
    for row in rows:
        entry = row["entry"]
        if counts.get(entry) != 1 or row["display_id"] != LOCAL_TRANSPORT_MODELS[entry]:
            continue
        sequence = sorted(offsets[entry].items())
        if not sequence:
            continue
        period = sequence[-1][0]
        if entry in DEEPRUN_CARS:
            name = "Deeprun Tram"
            docks = _tram_docks(row, sequence)
        elif entry in UNDERCITY_GATES:
            name = "Undercity Elevator"
            docks = _undercity_docks(row, _rest_windows(sequence, period), offsets, period)
        elif entry in ORGRIMMAR_ELEVATORS:
            name = "Orgrimmar Elevator"
            docks = _orgrimmar_docks(row, _rest_windows(sequence, period))
        else:
            name = "Thunder Bluff Elevator"
            # The lift can start at either floor. Dock indices follow height.
            floors = sorted(_rest_windows(sequence, period), key=lambda floor: floor[2][2])
            docks = _elevator_docks(row, floors, ("Mulgore", "Thunder Bluff"))
        if len(docks) == 2 and {dock.node.index for dock in docks} == {0, 1}:
            yield Route(row["spawn_id"], entry, name, row["ship_name"], row["display_id"],
                        period, tuple(sorted(docks, key=lambda dock: dock.node.index)), local=True)


def path_nodes(table, path_ids):
    if table.fields != 11:
        raise ValueError("expected the 11-column TaxiPathNode.dbc from build 18414")
    paths = defaultdict(list)
    for record in table.records.values():
        path_id = table.number(record, 1)
        if path_id in path_ids:
            index, map_id = (table.number(record, column) for column in (2, 3))
            position = tuple(table.float(record, column) for column in (4, 5, 6))
            flags, delay = (table.number(record, column) for column in (7, 8))
            paths[path_id].append(PathNode(index, map_id, position, flags, delay))
    return {path_id: tuple(sorted(nodes, key=lambda node: node.index)) for path_id, nodes in paths.items()}


def load_routes(path, table, animation=None):
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data["routes"]
    paths = path_nodes(table, {row["path_id"] for row in rows})
    routes = []
    for row in rows:
        nodes = paths.get(row["path_id"], ())
        key = row["entry"], row["path_id"]
        period, docks = _schedule(nodes, row["speed"], row["acceleration"], station_names=ROUTE_STATIONS.get(key))
        ship = AIRSHIPS.get(row["entry"])
        if ship and (row["path_id"] != ship.path or row["display_id"] != ship.model
                     or any(node.map_id != ship.map_id for node in nodes)):
            continue
        patrol = ship.map_id if ship and not docks else PATROL_MAPS.get((*key, row["display_id"]))
        if patrol is not None:
            if docks or not period or any(node.map_id != patrol for node in nodes):
                continue
            track = build_track(nodes, row["speed"], row["acceleration"])
            routes.append(Route(row["spawn_id"], row["entry"], row["name"], row["ship_name"],
                                row["display_id"], period, (), track=track, patrol_map=patrol))
        elif period and len(docks) > 1:
            name = ROUTE_NAMES.get(key, row["name"])
            track = None
            tracked = key in {(SISTER_MERCY, 778), (STOLEN_ZEPPELIN, 727)}
            spear = (key == (SPEAR_OF_DUROTAR, 2265) and row["display_id"] == 7546
                     and {node.map_id for node in nodes} == {0, 1})
            if spear or ship or (tracked and all(node.map_id == 571 for node in nodes)):
                track = build_track(nodes, row["speed"], row["acceleration"])
            routes.append(Route(row["spawn_id"], row["entry"], name, row["ship_name"],
                                row["display_id"], period, docks, track=track))
    if animation is not None:
        routes.extend(_local_routes(data.get("local_routes", ()), animation))
    return tuple(routes)
