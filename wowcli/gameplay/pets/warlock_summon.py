"""Dismiss the warlock's own summoned demon through the normal control order."""

import math

from wowcli.gameplay.pets import orders
from wowcli.session import emit_data


CLASS = 9
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: warlock-dismiss [timeout=SECONDS]"


def _dismiss(world, timeout, summon_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"request_sent": False}
    if world.char_class != CLASS:
        return dict(result, status="wrong_class")
    if me is None or map_id is None or play.pending_worldport is not None or play.vehicle or play.is_dead():
        return dict(result, status="unavailable")
    guid = me.u64(summon_field)
    if not guid:
        return dict(result, status="no_summon")
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "unit" or play.controlled_guid() != guid:
        return dict(result, status="summon_unconfirmed", summon_guid=str(guid))

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    def dismissed():
        return (not same_session() or (me.u64(summon_field) != guid
                and (play.control_bar is None or play.control_bar.owner != guid)))

    play.pet_action(guid, orders.ABANDON)
    confirmed = play._wait(dismissed, timeout, step=0.05)
    if not same_session():
        return dict(result, status="session_changed", request_sent=True, summon_guid=str(guid))
    return dict(result, status="dismissed" if confirmed else "dismissal_unconfirmed",
                request_sent=True, summon_guid=str(guid))


def execute(world, args, positional, options, summon_field):
    if positional or len(args) != len(options) or options.keys() - {"timeout"}:
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    emit_data(world, "warlock_dismiss", _dismiss(world, timeout, summon_field))
