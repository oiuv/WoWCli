"""Dispatch the build 18414 countdown shared by PvP and challenge mode."""

from wowcli.gameplay import proving_grounds


OPCODE = 0x0E3F
PVP, CHALLENGE = 0, 1


def receive(world, reader):
    duration, remaining, kind = (reader.read_u32() for _ in range(3))
    if reader.remaining():
        raise ValueError("unexpected start timer trailer")
    timer = {"duration_ms": duration * 1000, "remaining_ms": remaining * 1000}
    if kind == PVP:
        world.pvp_match.observe_start_countdown(world, timer)
    elif kind == CHALLENGE:
        if world.map_id == proving_grounds.MAP_ID:
            world.proving_grounds.observe_preparation(world, timer)
        else:
            world.challenge_mode.observe_timer(world, dict(timer, phase="countdown"))
