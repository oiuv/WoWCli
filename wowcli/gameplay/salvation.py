"""Observe a creature's targeting and threat during Hand of Salvation."""

import time

from wowcli.gameplay import targeting


def resolve_creature(world, token, target_field):
    if token.casefold() == "@target":
        guid = world.play.me().u64(target_field)
    elif token.casefold() == "@focus":
        guid = world.unit_focus_guid
    else:
        guid = targeting.resolve(world, token)
    unit = world.play.objs.get(guid)
    if unit is not None and unit.kind == "unit" and unit.alive() and unit.attackable():
        return unit
    return None


def _threat(table, recipient):
    if table is None:
        return None
    return {"amount": table.values.get(recipient),
            "age_ms": max(0, int((time.monotonic() - table.changed) * 1000))}


class Observation:
    def __init__(self, play, unit, recipient, target_field):
        self.play = play
        self.unit = unit
        self.recipient = recipient
        self.target_field = target_field
        self.before_victim = unit.u64(target_field)
        self.before_table = play.threat.tables.get(unit.guid)
        self.before_threat = _threat(self.before_table, recipient)
        self.after_victim = None
        self.victim_source = None
        self.after_threat = None
        self.status = "unconfirmed"

    def before(self):
        return {"creature_guid": str(self.unit.guid), "creature_entry": self.unit.entry,
                "victim_before_guid": str(self.before_victim) if self.before_victim else None,
                "threat_before": self.before_threat}

    def collect(self):
        if self.play.objs.get(self.unit.guid) is not self.unit:
            self.status = "creature_left_view"
            return True
        if not self.unit.alive():
            self.status = "creature_died"
            return True
        self.after_victim = self.unit.u64(self.target_field)
        self.victim_source = "unit_target" if self.after_victim else None
        latest = self.play.threat.tables.get(self.unit.guid)
        if latest is not self.before_table:
            self.after_threat = _threat(latest, self.recipient)
            before_threat_victim = self.before_table.victim if self.before_table is not None else 0
            if latest is not None and latest.victim and latest.victim != before_threat_victim:
                self.after_victim = latest.victim
                self.victim_source = "threat_update"
        if self.before_victim == self.recipient and self.after_victim and self.after_victim != self.recipient:
            self.status = "victim_changed"
            return True
        first = self.before_threat and self.before_threat["amount"]
        last = self.after_threat and self.after_threat["amount"]
        if first is not None and last is not None and last < first:
            self.status = "threat_reduced"
            return self.before_victim != self.recipient
        return False

    def result(self):
        return {**self.before(), "status": self.status,
                "victim_during_guid": str(self.after_victim) if self.after_victim else None,
                "victim_source": self.victim_source, "threat_during": self.after_threat}
