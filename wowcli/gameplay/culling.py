"""Server-reported grain crate progress in the Culling of Stratholme."""

from wowcli.session import emit_data


MAP_ID = 595
SHOW_CRATES, CRATES_REVEALED = 3479, 3480
CRATE_FIELDS = {SHOW_CRATES, CRATES_REVEALED}
TOTAL_CRATES = 5


class CrateProgress:
    def __init__(self):
        self.reset()

    def reset(self):
        self.revealed = None
        self.displayed = None

    def snapshot(self, map_id):
        if map_id != MAP_ID:
            return {"status": "outside_instance", "map_id": map_id}
        status = "awaiting_state" if self.revealed is None else (
            "complete" if self.revealed == TOTAL_CRATES else "in_progress"
        )
        return {"status": status, "map_id": map_id, "revealed": self.revealed,
                "required": TOTAL_CRATES, "displayed": self.displayed}

    def observe(self, world, fields):
        previous = self.revealed, self.displayed
        count = fields.get(CRATES_REVEALED)
        if count is not None and 0 <= count <= TOTAL_CRATES:
            self.revealed = count
        display = fields.get(SHOW_CRATES)
        if display in (0, 1):
            self.displayed = bool(display)
        if previous != (self.revealed, self.displayed):
            emit_data(world, "culling_crates", self.snapshot(world.map_id))

    def execute(self, world, args):
        if args:
            raise ValueError("usage: culling-crates")
        emit_data(world, "culling_crates", self.snapshot(world.map_id))
